import asyncio
import json
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from topple_core.schema import Graph
from topple_core.stability import compute_stability
from sqlalchemy import update

from topple_pipeline import api as api_mod
from topple_pipeline import http
from topple_pipeline.api import create_app
from topple_pipeline.claude import _today
from topple_pipeline.config import Settings
from topple_pipeline.store import DEMO_ID, Store, papers

from fakes import World
from pdfs import build_pdf
from test_runner import three_refs

MOCK = Path(__file__).resolve().parents[2] / "fixtures" / "towers" / "mock_tower.json"
ORIGIN = "http://localhost:3000"
TEXT = "Sparse Attention\n\nSome body text of the paper."
SPEND_FULL = "Daily checking budget reached — try again tomorrow, or explore the demo paper"
EXACTLY_ONE = "Send exactly one of: a PDF file, pasted text, or a DOI"


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(http, "RETRY_DELAY", 0)


def mock_graph() -> Graph:
    g = Graph.model_validate(json.loads(MOCK.read_text())["graph"])
    g.stability = {nid: r.score for nid, r in compute_stability(g).items()}
    return g


def old_time(**delta):
    return datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(**delta)


class Rig:
    def __init__(self, tmp_path, world=None, api_key="sk-test", **extra):
        self.world = world or World(three_refs())
        self.settings = Settings(
            database_url="sqlite:///:memory:", anthropic_api_key=api_key, upload_dir=str(tmp_path / "up"),
            allowed_origins=[ORIGIN], daily_spend_cap_usd=10.0, **extra)
        self.store = Store(self.settings.database_url)
        self.app = create_app(self.settings, self.store, self.world.client(), pdf_client=self.world.client())
        self.http = None

    def client(self):
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://t")

    def seed(self, status="done", paper_id=None, graph=True) -> str:
        pid = self.store.create_paper("text", "pasted", None, "claude-sonnet-5-5", paper_id=paper_id)
        if graph:
            g = mock_graph()
            self.store.save_graph(pid, g)
        if status == "failed":
            self.store.fail(pid, "extract", "The paper had no readable text")
        else:
            self.store.set_status(pid, status)
        return pid


@pytest.fixture
async def rig(tmp_path):
    r = Rig(tmp_path)
    async with r.app.router.lifespan_context(r.app):
        r.http = r.client()
        yield r
        await r.http.aclose()


def post_text(rig, text=TEXT, ip=None):
    return rig.http.post("/papers", json={"text": text}, headers={"X-Forwarded-For": ip} if ip else {})


def sse_events(body: str) -> list[dict]:
    out = []
    for block in body.split("\n\n"):
        for line in block.splitlines():
            if line.startswith("data: "):
                out.append(json.loads(line[6:]))
    return out


async def wait_for(pred, timeout=5.0):
    end = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < end:
        if pred():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("condition not reached")


async def open_stream(app, path):
    """Drive the ASGI app directly so the stream can stay open and the client can disconnect."""
    q: asyncio.Queue = asyncio.Queue()
    q.put_nowait({"type": "http.request", "body": b"", "more_body": False})
    msgs: list[dict] = []

    async def receive():
        return await q.get()

    async def send(m):
        msgs.append(m)

    scope = {"type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"}, "http_version": "1.1",
             "method": "GET", "path": path, "raw_path": path.encode(), "query_string": b"", "root_path": "",
             "headers": [(b"host", b"t")], "client": ("9.9.9.9", 1), "server": ("t", 80), "scheme": "http"}
    task = asyncio.create_task(app(scope, receive, send))

    def body() -> str:
        return b"".join(m.get("body", b"") for m in msgs if m["type"] == "http.response.body").decode()

    return task, body, lambda: q.put_nowait({"type": "http.disconnect"})


class FakeRunner:
    """Replaces Runner: records concurrency and waits for the test to release it."""
    in_flight = 0
    max_in_flight = 0
    gate: asyncio.Event | None = None
    delay = 0.0
    calls: list = []

    def __init__(self, store, bus, client, claude, settings=None):
        self.store, self.bus = store, bus

    async def run(self, paper_id, source, source_kind, grade_model):
        cls = FakeRunner
        cls.calls.append((paper_id, source))
        cls.in_flight += 1
        cls.max_in_flight = max(cls.max_in_flight, cls.in_flight)
        try:
            self.store.set_status(paper_id, "running")
            self.bus.publish(paper_id, {"type": "stage", "stage": "parse", "status": "start"})
            if cls.gate is not None:
                await cls.gate.wait()
            await asyncio.sleep(cls.delay)
            g = mock_graph()
            self.store.save_graph(paper_id, g)
            self.store.set_status(paper_id, "done")
            self.bus.publish(paper_id, {"type": "graph",
                                        "graph": g.model_dump(by_alias=True, mode="json", exclude_none=True)})
        finally:
            cls.in_flight -= 1


@pytest.fixture
def fake_runner(monkeypatch):
    FakeRunner.in_flight, FakeRunner.max_in_flight = 0, 0
    FakeRunner.gate, FakeRunner.delay, FakeRunner.calls = None, 0.0, []
    monkeypatch.setattr(api_mod, "Runner", FakeRunner)
    return FakeRunner


# ---------------------------------------------------------------- basics

async def test_healthz(rig):
    r = await rig.http.get("/healthz")
    assert r.status_code == 200 and r.json() == {"ok": True}


async def test_text_upload_end_to_end_streams_graph(rig):
    r = await post_text(rig)
    assert r.status_code == 200
    pid = r.json()["id"]
    assert pid.startswith("p_")
    ev = await rig.http.get(f"/papers/{pid}/events")
    assert ev.status_code == 200
    assert ev.headers["content-type"].startswith("text/event-stream")
    assert ev.headers["cache-control"] == "no-cache"
    assert ev.headers["x-accel-buffering"] == "no"
    events = sse_events(ev.text)
    assert events[-1]["type"] == "graph" and [e["type"] for e in events].count("graph") == 1
    assert events[0] == {"type": "stage", "stage": "parse", "status": "start"}
    g = await rig.http.get(f"/papers/{pid}/graph")
    assert g.status_code == 200 and g.json() == events[-1]["graph"]
    row = rig.store.get_paper(pid)
    assert row.source_kind == "text" and TEXT not in row.source_ref
    assert row.grade_model == rig.settings.grade_model_public


async def test_every_event_is_one_line(rig):
    pid = (await post_text(rig)).json()["id"]
    body = (await rig.http.get(f"/papers/{pid}/events")).text
    for block in body.strip().split("\n\n"):
        assert block.count("\n") == 0 and block.startswith("data: ")


async def test_pdf_upload_end_to_end_and_stored_file(rig):
    pdf = build_pdf()
    r = await rig.http.post("/papers", files={"file": ("../../evil name.pdf", pdf, "application/pdf")})
    assert r.status_code == 200
    pid = r.json()["id"]
    row = rig.store.get_paper(pid)
    assert row.source_kind == "pdf"
    path = Path(row.source_ref)
    assert path == Path(rig.settings.upload_dir) / f"{pid}.pdf" and path.read_bytes() == pdf
    events = sse_events((await rig.http.get(f"/papers/{pid}/events")).text)
    assert events[-1]["type"] in ("graph", "error")


async def test_bad_doi_is_400(rig):
    r = await rig.http.post("/papers", json={"doi": "not a doi"})
    assert r.status_code == 400 and r.json()["detail"] == "That doesn't look like a DOI"
    assert (await rig.http.post("/papers", json={"doi": "10.1/" + "x" * 400})).status_code == 400


# ---------------------------------------------------------------- DOI input

PUB = "93.184.216.34"
INPUT_DOI = "10.1234/abc"
NO_OA = "No open-access PDF found for this DOI — upload the PDF instead"


def doi_world(work="default", status=200, pdf=None):
    """The shared fake world plus OpenAlex for the submitted DOI and a public PDF host."""
    world = World(three_refs())
    orig = world.handle
    pdf = pdf if pdf is not None else build_pdf()
    world.doi_calls = []

    async def handle(request):
        if request.url.host == "api.openalex.org" and "doi:10.1234" in request.url.raw_path.decode():
            world.doi_calls.append(request.url)
            if status == 404:
                return httpx.Response(404, json={"error": "Not Found"})
            if status != 200:
                return httpx.Response(status)
            body = {"best_oa_location": {"pdf_url": f"http://{PUB}/paper.pdf"}} if work == "default" else work
            return httpx.Response(200, json=body)
        if request.url.host == PUB:
            return httpx.Response(200, stream=httpx.ByteStream(pdf), headers={"content-type": "application/pdf"})
        return await orig(request)

    world.handle = handle
    return world


@pytest.fixture
async def doi_rig(tmp_path):
    r = Rig(tmp_path, world=doi_world())
    async with r.app.router.lifespan_context(r.app):
        r.http = r.client()
        yield r
        await r.http.aclose()


def post_doi(rig, doi="https://doi.org/10.1234/ABC.", ip=None):
    return rig.http.post("/papers", json={"doi": doi}, headers={"X-Forwarded-For": ip} if ip else {})


async def test_doi_run_fetches_pdf_and_streams_graph_with_doi(doi_rig):
    r = await post_doi(doi_rig)
    assert r.status_code == 200
    pid = r.json()["id"]
    row = doi_rig.store.get_paper(pid)
    assert row.source_kind == "doi" and row.source_ref == "10.1234/ABC"
    events = sse_events((await doi_rig.http.get(f"/papers/{pid}/events")).text)
    assert events[-1]["type"] == "graph"
    assert events[-1]["graph"]["paper"]["doi"] == "10.1234/ABC"
    assert [e["type"] for e in events].count("graph") == 1
    assert (Path(doi_rig.settings.upload_dir) / f"{pid}.pdf").read_bytes().startswith(b"%PDF-")
    assert doi_rig.store.get_paper(pid).status == "done"


@pytest.mark.parametrize("work,message", [
    ({"best_oa_location": None, "oa_locations": []}, NO_OA),
    ({"best_oa_location": {"pdf_url": "http://169.254.169.254/x.pdf"}},
     "The open-access PDF could not be fetched — upload the PDF instead"),
])
async def test_doi_without_usable_pdf_fails_at_parse(tmp_path, work, message):
    r = Rig(tmp_path, world=doi_world(work))
    async with r.app.router.lifespan_context(r.app):
        r.http = r.client()
        pid = (await post_doi(r)).json()["id"]
        for _ in range(200):  # let the run finish so the stream is served from the store, not raced live
            if r.store.get_paper(pid).status == "failed":
                break
            await asyncio.sleep(0.02)
        events = sse_events((await r.http.get(f"/papers/{pid}/events")).text)
        assert events == [{"type": "error", "stage": "parse", "message": message}]
        replay = [e async for e in r.app.state.bus.subscribe(pid)]  # what a live subscriber saw
        assert replay == [{"type": "stage", "stage": "parse", "status": "start"},
                          {"type": "error", "stage": "parse", "message": message}]
        row = r.store.get_paper(pid)
        assert row.status == "failed" and row.error_stage == "parse" and row.error_message == message
        await r.http.aclose()


async def test_doi_registry_outage_is_not_a_not_found(tmp_path):
    r = Rig(tmp_path, world=doi_world(status=503))
    async with r.app.router.lifespan_context(r.app):
        r.http = r.client()
        pid = (await post_doi(r)).json()["id"]
        events = sse_events((await r.http.get(f"/papers/{pid}/events")).text)
        assert events[-1] == {"type": "error", "stage": "parse", "message": "Couldn't reach the registry — try again"}
        await r.http.aclose()


async def test_doi_unknown_to_registry_is_not_found(tmp_path):
    r = Rig(tmp_path, world=doi_world(status=404))
    async with r.app.router.lifespan_context(r.app):
        r.http = r.client()
        pid = (await post_doi(r)).json()["id"]
        assert r.store.get_paper(pid) is not None
        await wait_for(lambda: r.store.get_paper(pid).status == "failed")
        assert r.store.get_paper(pid).error_message == "This DOI wasn't found"
        await r.http.aclose()


async def test_doi_failure_still_publishes_when_store_fail_raises(tmp_path, monkeypatch):
    r = Rig(tmp_path, world=doi_world({}))  # no OA PDF
    async with r.app.router.lifespan_context(r.app):
        r.http = r.client()

        def boom(*a):
            raise RuntimeError("db down")

        monkeypatch.setattr(r.store, "fail", boom)
        pid = (await post_doi(r)).json()["id"]
        events = sse_events((await r.http.get(f"/papers/{pid}/events")).text)
        assert events[-1] == {"type": "error", "stage": "parse", "message": NO_OA}
        await r.http.aclose()


async def test_doi_subscriber_sees_exactly_one_parse_start(doi_rig):
    pid = (await post_doi(doi_rig)).json()["id"]
    await wait_for(lambda: doi_rig.store.get_paper(pid).status == "done")
    replay = [e async for e in doi_rig.app.state.bus.subscribe(pid)]
    assert replay.count({"type": "stage", "stage": "parse", "status": "start"}) == 1
    assert replay[0] == {"type": "stage", "stage": "parse", "status": "start"}


async def test_doi_fetch_crash_fails_the_paper_at_parse(doi_rig, monkeypatch):
    async def boom(*a, **k):
        raise RuntimeError("something odd with https://secret.example/?k=1")

    monkeypatch.setattr(api_mod, "fetch_open_pdf", boom)
    pid = (await post_doi(doi_rig)).json()["id"]
    events = sse_events((await doi_rig.http.get(f"/papers/{pid}/events")).text)
    msg = "The open-access PDF could not be fetched — upload the PDF instead"
    assert events[-1] == {"type": "error", "stage": "parse", "message": msg}
    row = doi_rig.store.get_paper(pid)
    assert row.status == "failed" and row.error_stage == "parse" and "secret" not in row.error_message


async def test_doi_pdf_save_failure_does_not_stop_the_run(tmp_path):
    (tmp_path / "up").write_text("a file where the upload directory should be")
    r = Rig(tmp_path, world=doi_world())
    async with r.app.router.lifespan_context(r.app):
        r.http = r.client()
        pid = (await post_doi(r)).json()["id"]
        events = sse_events((await r.http.get(f"/papers/{pid}/events")).text)
        assert events[-1]["type"] == "graph"
        await r.http.aclose()


async def test_unexpected_crash_in_any_run_fails_the_paper_and_tells_viewers(rig, monkeypatch):
    class Crashing:
        def __init__(self, *a, **k):
            pass

        async def run(self, *a):
            raise RuntimeError("boom")

    monkeypatch.setattr(api_mod, "Runner", Crashing)
    r2 = Rig(Path(rig.settings.upload_dir).parent / "other")
    async with r2.app.router.lifespan_context(r2.app):
        r2.http = r2.client()
        pid = (await post_text(r2)).json()["id"]
        events = sse_events((await r2.http.get(f"/papers/{pid}/events")).text)
        generic = "Something went wrong while checking this paper"
        assert events[-1] == {"type": "error", "message": generic}
        row = r2.store.get_paper(pid)
        assert row.status == "failed" and row.error_message == generic and row.error_stage is None
        await r2.http.aclose()


async def test_crash_after_the_paper_finished_does_not_flip_it_or_send_an_error(rig, monkeypatch):
    class LateCrash:
        def __init__(self, store, bus, *a, **k):
            self.store, self.bus = store, bus

        async def run(self, paper_id, *a):
            self.store.save_graph(paper_id, mock_graph())
            self.store.set_status(paper_id, "done")
            self.bus.publish(paper_id, {"type": "graph", "graph": mock_graph().model_dump(
                by_alias=True, mode="json", exclude_none=True)})
            raise RuntimeError("late boom")

    monkeypatch.setattr(api_mod, "Runner", LateCrash)
    r2 = Rig(Path(rig.settings.upload_dir).parent / "late")
    async with r2.app.router.lifespan_context(r2.app):
        r2.http = r2.client()
        pid = (await post_text(r2)).json()["id"]
        await wait_for(lambda: not r2.app.state.tasks)
        row = r2.store.get_paper(pid)
        assert row.status == "done" and row.error_message is None
        replay = [e async for e in r2.app.state.bus.subscribe(pid)]
        assert [e["type"] for e in replay] == ["graph"]
        await r2.http.aclose()


async def test_doi_submission_runs_inside_the_run_slot(fake_runner, doi_rig):
    fake_runner.gate = asyncio.Event()
    for i in range(3):
        assert (await post_text(doi_rig, ip=f"4.4.4.{i}")).status_code == 200
    await wait_for(lambda: fake_runner.in_flight == 3)
    pid = (await post_doi(doi_rig, ip="4.4.4.9")).json()["id"]
    await asyncio.sleep(0.05)
    assert doi_rig.world.doi_calls == [] and doi_rig.store.get_paper(pid).status == "queued"
    fake_runner.gate.set()
    await wait_for(lambda: doi_rig.store.get_paper(pid).status == "done")
    assert len(doi_rig.world.doi_calls) == 1
    assert dict(fake_runner.calls)[pid].startswith(b"%PDF-")


async def test_doi_spend_cap_rechecked_before_fetching(fake_runner, doi_rig):
    fake_runner.gate = asyncio.Event()
    for i in range(3):
        await post_text(doi_rig, ip=f"5.5.5.{i}")
    await wait_for(lambda: fake_runner.in_flight == 3)
    pid = (await post_doi(doi_rig, ip="5.5.5.9")).json()["id"]
    doi_rig.store.add_spend(_today(), 100.0)
    fake_runner.gate.set()
    await wait_for(lambda: doi_rig.store.get_paper(pid).status == "failed")
    assert doi_rig.store.get_paper(pid).error_message == SPEND_FULL
    assert doi_rig.world.doi_calls == []


async def test_doi_submissions_obey_spend_busy_and_rate_limits(fake_runner, doi_rig, monkeypatch):
    for i in range(3):
        assert (await post_doi(doi_rig, ip="6.6.6.6")).status_code == 200
    assert (await post_doi(doi_rig, ip="6.6.6.6")).status_code == 429
    monkeypatch.setattr(api_mod, "MAX_PENDING_RUNS", 0)
    assert (await post_doi(doi_rig, ip="7.7.7.7")).json()["detail"] == "We're busy right now — try again in a few minutes"
    doi_rig.store.add_spend(_today(), 100.0)
    assert (await post_doi(doi_rig, ip="8.8.8.8")).json()["detail"] == SPEND_FULL


async def test_doi_without_api_key_is_503(tmp_path):
    r = Rig(tmp_path, api_key=None)
    async with r.app.router.lifespan_context(r.app):
        r.http = r.client()
        assert (await post_doi(r)).status_code == 503
        await r.http.aclose()


# ---------------------------------------------------------------- Task 9 review fold-ins

async def test_load_requires_a_full_id_match(rig, monkeypatch):
    pid = rig.seed("done")
    monkeypatch.setattr(rig.store, "get_paper", lambda i: rig.store.__class__.get_paper(rig.store, pid))
    assert (await rig.http.get(f"/papers/{pid}/graph")).status_code == 200
    assert (await rig.http.get(f"/papers/{pid}garbage/graph")).status_code == 404
    assert (await rig.http.get("/papers/demoX/graph")).status_code == 404


async def test_client_ip_reads_every_forwarded_for_line(fake_runner, rig):
    def hdr(*lines):
        return [("X-Forwarded-For", ln) for ln in lines]

    for i in range(3):
        r = await rig.http.post("/papers", json={"text": TEXT}, headers=hdr(f"1.2.3.{i}, 5.5.5.5", "8.8.8.8"))
        assert r.status_code == 200
    r = await rig.http.post("/papers", json={"text": TEXT}, headers=hdr("9.9.9.9", "8.8.8.8"))
    assert r.status_code == 429  # the right-most entry across both lines is what counts
    r = await rig.http.post("/papers", json={"text": TEXT}, headers=hdr("9.9.9.9", "8.8.4.4"))
    assert r.status_code == 200


async def test_give_up_publishes_even_when_store_fail_raises(fake_runner, rig, monkeypatch):
    monkeypatch.setattr(api_mod, "PING_INTERVAL", 0.05)
    fake_runner.gate = asyncio.Event()
    ids = [(await post_text(rig, ip=f"3.3.3.{i}")).json()["id"] for i in range(4)]
    await wait_for(lambda: fake_runner.in_flight == 3)
    task, body, _ = await open_stream(rig.app, f"/papers/{ids[3]}/events")
    await wait_for(lambda: ": ping" in body())
    rig.store.add_spend(_today(), 100.0)

    def boom(*a):
        raise RuntimeError("db down")

    monkeypatch.setattr(rig.store, "fail", boom)
    fake_runner.gate.set()
    await asyncio.wait_for(task, 3)
    assert sse_events(body()) == [{"type": "error", "message": SPEND_FULL}]
    await wait_for(lambda: all(rig.store.get_paper(i).status == "done" for i in ids[:3]))


# ---------------------------------------------------------------- upload validation

@pytest.mark.parametrize("body", [{}, {"text": TEXT, "doi": "10.1001/a"}, {"text": ""}, {"nope": 1}])
async def test_exactly_one_input_json(rig, body):
    r = await rig.http.post("/papers", json=body)
    assert r.status_code == 400 and r.json()["detail"] == EXACTLY_ONE


async def test_file_and_text_together_is_400(rig):
    r = await rig.http.post("/papers", files={"file": ("a.pdf", build_pdf(), "application/pdf")}, data={"text": TEXT})
    assert r.status_code == 400 and r.json()["detail"] == EXACTLY_ONE


async def test_malformed_json_wrong_type_and_non_object(rig):
    r = await rig.http.post("/papers", content=b"{nope", headers={"Content-Type": "application/json"})
    assert r.status_code == 400 and isinstance(r.json()["detail"], str)
    r = await rig.http.post("/papers", content=b"[1]", headers={"Content-Type": "application/json"})
    assert r.status_code == 400 and isinstance(r.json()["detail"], str)
    r = await rig.http.post("/papers", content=b"hello", headers={"Content-Type": "text/plain"})
    assert r.status_code == 415 and isinstance(r.json()["detail"], str)
    r = await rig.http.post("/papers", json={"text": 5})
    assert r.status_code == 400 and isinstance(r.json()["detail"], str)


async def test_pdf_content_type_without_magic_is_415(rig):
    r = await rig.http.post("/papers", files={"file": ("a.pdf", b"not a pdf at all", "application/pdf")})
    assert r.status_code == 415 and isinstance(r.json()["detail"], str)


async def test_non_pdf_content_type_is_415(rig):
    r = await rig.http.post("/papers", files={"file": ("a.pdf", build_pdf(), "image/png")})
    assert r.status_code == 415
    r = await rig.http.post("/papers", files={"file": ("a.pdf", build_pdf(), "text/plain")})
    assert r.status_code == 415


async def test_size_limit_is_exact(fake_runner, rig):
    limit = 20 * 1024 * 1024
    ok = b"%PDF-" + b"0" * (limit - 5)
    r = await rig.http.post("/papers", files={"file": ("a.pdf", ok + b"0", "application/pdf")})
    assert r.status_code == 413 and isinstance(r.json()["detail"], str)
    big = b"%PDF-" + b"0" * (21 * 1024 * 1024)
    r = await rig.http.post("/papers", files={"file": ("a.pdf", big, "application/pdf")})
    assert r.status_code == 413
    r = await rig.http.post("/papers", files={"file": ("a.pdf", ok, "application/pdf")})
    assert r.status_code == 200  # exactly 20 MB is accepted


async def test_text_and_json_body_limits(fake_runner, rig):
    r = await rig.http.post("/papers", json={"text": "x" * 200_001})
    assert r.status_code == 413
    r = await rig.http.post("/papers", json={"text": "x" * 200_000})
    assert r.status_code == 200
    r = await rig.http.post("/papers", json={"doi": "10." + "1" * 400})
    assert r.status_code == 400
    r = await rig.http.post("/papers", content=b'{"text": "' + b"x" * (1024 * 1024 + 10) + b'"}',
                            headers={"Content-Type": "application/json"})
    assert r.status_code == 413 and isinstance(r.json()["detail"], str)
    pid = rig.seed("done")
    r = await rig.http.post(f"/papers/{pid}/override", content=b" " * (1024 * 1024 + 10),
                            headers={"Content-Type": "application/json"})
    assert r.status_code == 413


# ---------------------------------------------------------------- gates and rate limit

async def test_spend_cap_503_exact_message(rig):
    rig.store.add_spend(_today(), 50.0)
    r = await post_text(rig)
    assert r.status_code == 503 and r.json()["detail"] == SPEND_FULL
    r = await rig.http.post("/papers", json={})  # the cap is checked before the body
    assert r.status_code == 503 and r.json()["detail"] == SPEND_FULL


async def test_no_api_key_503_before_spend_cap(tmp_path):
    r = Rig(tmp_path, api_key=None)
    r.store.add_spend(_today(), 50.0)
    async with r.app.router.lifespan_context(r.app), r.client() as c:
        resp = await c.post("/papers", json={"text": TEXT})
        assert resp.status_code == 503 and resp.json()["detail"] == "Checking isn't available right now"


async def test_fourth_upload_429_other_ip_ok(fake_runner, rig):
    for _ in range(3):
        assert (await post_text(rig, ip="9.9.9.1, 5.5.5.5")).status_code == 200
    r = await post_text(rig, ip="5.5.5.5")
    assert r.status_code == 429 and r.json()["detail"] == "You've checked 3 papers this hour — try again later"
    assert (await post_text(rig, ip="6.6.6.6")).status_code == 200
    # without the header the socket peer is used, and is a different client
    assert (await post_text(rig)).status_code == 200


async def test_old_papers_do_not_count(fake_runner, rig):
    for _ in range(3):
        await post_text(rig, ip="5.5.5.5")
    with rig.store.engine.begin() as c:
        c.execute(update(papers).where(papers.c.client_ip == "5.5.5.5").values(created_at=old_time(hours=2)))
    assert (await post_text(rig, ip="5.5.5.5")).status_code == 200


async def test_rejected_upload_leaves_no_file(fake_runner, rig):
    for _ in range(3):
        await post_text(rig, ip="7.7.7.7")
    r = await rig.http.post("/papers", files={"file": ("a.pdf", build_pdf(), "application/pdf")},
                            headers={"X-Forwarded-For": "7.7.7.7"})
    assert r.status_code == 429
    assert list(Path(rig.settings.upload_dir).glob("*")) == []


async def test_burst_of_five_creates_exactly_three(fake_runner, rig):
    rs = await asyncio.gather(*[post_text(rig, text=f"Title {i}\n\nbody body", ip="8.8.8.8") for i in range(5)])
    assert sorted(r.status_code for r in rs) == [200, 200, 200, 429, 429]


async def test_concurrency_cap_of_three_runs(fake_runner, rig):
    fake_runner.delay = 0.05
    ids = []
    for ip in ("1.1.1.1", "2.2.2.2"):
        for _ in range(3):
            ids.append((await post_text(rig, ip=ip)).json()["id"])
    await wait_for(lambda: all(rig.store.get_paper(i).status == "done" for i in ids))
    assert fake_runner.max_in_flight == 3


async def test_queued_paper_waits_then_runs(fake_runner, rig):
    fake_runner.gate = asyncio.Event()
    ids = [(await post_text(rig, ip="1.1.1.1")).json()["id"] for _ in range(3)]
    ids.append((await post_text(rig, ip="2.2.2.2")).json()["id"])
    await wait_for(lambda: fake_runner.in_flight == 3)
    await asyncio.sleep(0.05)
    assert rig.store.get_paper(ids[-1]).status == "queued"
    fake_runner.gate.set()
    await wait_for(lambda: rig.store.get_paper(ids[-1]).status == "done")


# ---------------------------------------------------------------- reading

async def test_graph_409_while_running_then_200(fake_runner, rig):
    fake_runner.gate = asyncio.Event()
    pid = (await post_text(rig)).json()["id"]
    await wait_for(lambda: rig.store.get_paper(pid).status == "running")
    r = await rig.http.get(f"/papers/{pid}/graph")
    assert r.status_code == 409 and r.json()["detail"] == "Still checking"
    fake_runner.gate.set()
    await wait_for(lambda: rig.store.get_paper(pid).status == "done")
    r = await rig.http.get(f"/papers/{pid}/graph")
    assert r.status_code == 200 and "nodes" in r.json() and "stability" in r.json()


async def test_graph_of_failed_paper_is_409_with_message(rig):
    pid = rig.seed("failed", graph=False)
    r = await rig.http.get(f"/papers/{pid}/graph")
    assert r.status_code == 409 and r.json()["detail"] == "The paper had no readable text"


async def test_late_subscriber_of_done_paper_gets_one_graph(rig):
    pid = rig.seed("done")
    events = sse_events((await rig.http.get(f"/papers/{pid}/events")).text)
    assert [e["type"] for e in events] == ["graph"]
    assert events[0]["graph"] == (await rig.http.get(f"/papers/{pid}/graph")).json()


async def test_failed_paper_gets_one_error_event_with_stage(rig):
    pid = rig.seed("failed", graph=False)
    events = sse_events((await rig.http.get(f"/papers/{pid}/events")).text)
    assert events == [{"type": "error", "stage": "extract", "message": "The paper had no readable text"}]


async def test_restart_failed_paper_error_has_no_stage(rig):
    pid = rig.seed("running", graph=False)
    rig.store.fail_unfinished("The check was interrupted by a restart")
    events = sse_events((await rig.http.get(f"/papers/{pid}/events")).text)
    assert events == [{"type": "error", "message": "The check was interrupted by a restart"}]


ROUTES = [
    ("GET", "/papers/{}/graph", None), ("GET", "/papers/{}/events", None),
    ("POST", "/papers/{}/pull", {"node": "ref2", "pulled": True}),
    ("POST", "/papers/{}/override", {"ops": []}), ("PUT", "/papers/{}/overrides", {"overrides": []}),
    ("GET", "/papers/{}/report?format=md", None),
]


@pytest.mark.parametrize("pid", ["p_doesnotexist", "../etc/passwd", "p_short", "x" * 400])
@pytest.mark.parametrize("method,path,body", ROUTES)
async def test_unknown_id_is_404(rig, method, path, body, pid):
    r = await rig.http.request(method, path.format(pid), json=body)
    assert r.status_code == 404 and isinstance(r.json()["detail"], str)


@pytest.mark.parametrize("method,path,body", ROUTES[2:5])
async def test_demo_is_read_only(rig, method, path, body):
    rig.seed("done", paper_id=DEMO_ID)
    r = await rig.http.request(method, path.format("demo"), json=body)
    assert r.status_code == 403 and r.json()["detail"] == "The demo paper is read-only"
    assert (await rig.http.get("/papers/demo/graph")).status_code == 200
    assert (await rig.http.get("/papers/demo/report?format=md")).status_code == 200


# ---------------------------------------------------------------- mutations

async def test_pull_toggle_round_trip_changes_stability(rig):
    pid = rig.seed("done")
    before = (await rig.http.get(f"/papers/{pid}/graph")).json()
    r = await rig.http.post(f"/papers/{pid}/pull", json={"node": "ref2", "pulled": True})
    assert r.status_code == 200
    pulled = r.json()
    assert pulled["pulled"] == ["ref2"]
    assert pulled["stability"]["con1"] < before["stability"]["con1"]
    again = (await rig.http.post(f"/papers/{pid}/pull", json={"node": "ref2", "pulled": True})).json()
    assert again["pulled"] == ["ref2"]
    assert (await rig.http.get(f"/papers/{pid}/graph")).json()["pulled"] == ["ref2"]
    back = (await rig.http.post(f"/papers/{pid}/pull", json={"node": "ref2", "pulled": False})).json()
    assert back["pulled"] == [] and back["stability"] == before["stability"]
    assert [n.get("health") for n in back["nodes"]] == [n.get("health") for n in before["nodes"]]


async def test_pull_unknown_node_and_bad_body_are_400(rig):
    pid = rig.seed("done")
    r = await rig.http.post(f"/papers/{pid}/pull", json={"node": "nope", "pulled": True})
    assert r.status_code == 400 and isinstance(r.json()["detail"], str)
    for bad in ({"node": "ref2"}, {"node": 5, "pulled": True}, []):
        r = await rig.http.post(f"/papers/{pid}/pull", json=bad)
        assert r.status_code == 400 and isinstance(r.json()["detail"], str)


PIN = {"op": "pin", "by": "user", "node": "ref2", "value": 0.0, "reason": "Looks wrong to me"}


async def test_override_append_and_put_undo(rig):
    pid = rig.seed("done")
    before = (await rig.http.get(f"/papers/{pid}/graph")).json()
    r = await rig.http.post(f"/papers/{pid}/override", json={"ops": [PIN]})
    assert r.status_code == 200
    g = r.json()
    assert g["overrides"] == [PIN] and g["stability"]["con1"] < before["stability"]["con1"]
    excl = {"op": "exclude", "by": "user", "node": "ref3"}
    g2 = (await rig.http.post(f"/papers/{pid}/override", json={"ops": [excl]})).json()
    assert g2["overrides"] == [PIN, excl]
    undone = await rig.http.put(f"/papers/{pid}/overrides", json={"overrides": [PIN]})
    assert undone.status_code == 200 and undone.json()["overrides"] == [PIN]
    cleared = (await rig.http.put(f"/papers/{pid}/overrides", json={"overrides": []})).json()
    assert cleared["overrides"] == [] and cleared["stability"] == before["stability"]
    assert (await rig.http.get(f"/papers/{pid}/graph")).json()["overrides"] == []


async def test_bad_override_is_400_with_core_message_and_not_saved(rig):
    pid = rig.seed("done")
    bad = {**PIN, "node": "ghost"}
    r = await rig.http.post(f"/papers/{pid}/override", json={"ops": [bad]})
    assert r.status_code == 400 and "ghost" in r.json()["detail"] and "does not exist" in r.json()["detail"]
    r = await rig.http.put(f"/papers/{pid}/overrides", json={"overrides": [PIN, bad]})
    assert r.status_code == 400 and "does not exist" in r.json()["detail"]
    nopin = {**PIN, "reason": "  "}
    r = await rig.http.post(f"/papers/{pid}/override", json={"ops": [nopin]})
    assert r.status_code == 400 and "reason" in r.json()["detail"]
    assert (await rig.http.get(f"/papers/{pid}/graph")).json()["overrides"] == []


async def test_malformed_op_is_400_readable(rig):
    pid = rig.seed("done")
    for body in ({"ops": [{"op": "explode", "by": "user"}]}, {"ops": "x"}, {"ops": [{"op": "pin", "by": "me"}]}, {}):
        r = await rig.http.post(f"/papers/{pid}/override", json=body)
        assert r.status_code == 400 and isinstance(r.json()["detail"], str) and len(r.json()["detail"]) < 400


@pytest.mark.parametrize("method,path,body", ROUTES[2:6])
@pytest.mark.parametrize("status", ["queued", "running"])
async def test_mutations_and_report_409_while_checking(rig, method, path, body, status):
    pid = rig.seed(status, graph=False)
    r = await rig.http.request(method, path.format(pid), json=body)
    assert r.status_code == 409 and r.json()["detail"] == "Still checking"


async def test_concurrent_mutations_do_not_lose_updates(rig):
    pid = rig.seed("done")
    rs = await asyncio.gather(
        rig.http.post(f"/papers/{pid}/pull", json={"node": "ref2", "pulled": True}),
        rig.http.post(f"/papers/{pid}/pull", json={"node": "ref3", "pulled": True}),
        rig.http.post(f"/papers/{pid}/override", json={"ops": [PIN]}))
    assert all(r.status_code == 200 for r in rs)
    g = (await rig.http.get(f"/papers/{pid}/graph")).json()
    assert sorted(g["pulled"]) == ["ref2", "ref3"] and g["overrides"] == [PIN]


# ---------------------------------------------------------------- report

async def test_report_md(rig):
    pid = rig.seed("done")
    r = await rig.http.get(f"/papers/{pid}/report?format=md")
    assert r.status_code == 200
    assert r.headers["content-type"] == "text/markdown; charset=utf-8"
    assert r.headers["content-disposition"] == f'attachment; filename="topple-report-{pid}.md"'
    assert "Scores test the paper's sources, not its own experiments. Graded with" in r.text


async def test_report_pdf_501_and_bad_format_400(rig):
    pid = rig.seed("done")
    r = await rig.http.get(f"/papers/{pid}/report?format=pdf")
    assert r.status_code == 501 and r.json()["detail"] == "PDF export isn't available yet"
    for q in ("?format=docx", "", "?format="):
        r = await rig.http.get(f"/papers/{pid}/report{q}")
        assert r.status_code == 400 and isinstance(r.json()["detail"], str)


# ---------------------------------------------------------------- errors / CORS

async def test_unknown_route_and_method_have_detail(rig):
    r = await rig.http.get("/nope")
    assert r.status_code == 404 and isinstance(r.json()["detail"], str)
    r = await rig.http.delete("/healthz")
    assert r.status_code == 405 and isinstance(r.json()["detail"], str)


async def test_unhandled_error_hides_details(tmp_path, monkeypatch):
    r = Rig(tmp_path)
    pid = r.seed("done")
    monkeypatch.setattr(api_mod, "render_markdown", lambda g: 1 / 0)
    transport = httpx.ASGITransport(app=r.app, raise_app_exceptions=False)
    async with r.app.router.lifespan_context(r.app), httpx.AsyncClient(transport=transport, base_url="http://t") as c:
        resp = await c.get(f"/papers/{pid}/report?format=md")
    assert resp.status_code == 500 and resp.json() == {"detail": "Something went wrong"}
    assert "ZeroDivision" not in resp.text


async def test_cors_allowed_origin_and_not_other(rig):
    h = {"Origin": ORIGIN, "Access-Control-Request-Method": "PUT", "Access-Control-Request-Headers": "content-type"}
    r = await rig.http.options("/papers/p_x/overrides", headers=h)
    assert r.status_code == 200 and r.headers["access-control-allow-origin"] == ORIGIN
    assert "PUT" in r.headers["access-control-allow-methods"]
    assert "access-control-allow-credentials" not in r.headers
    r = await rig.http.options("/papers/p_x/overrides", headers={**h, "Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in r.headers
    r = await rig.http.get("/healthz", headers={"Origin": ORIGIN})
    assert r.headers["access-control-allow-origin"] == ORIGIN
    r = await rig.http.post("/papers", json={"text": "x" * 200_001}, headers={"Origin": ORIGIN})
    assert r.status_code == 413 and r.headers["access-control-allow-origin"] == ORIGIN


# ---------------------------------------------------------------- streaming behaviour

async def test_ping_while_waiting_then_graph(fake_runner, rig, monkeypatch):
    monkeypatch.setattr(api_mod, "PING_INTERVAL", 0.05)
    fake_runner.gate = asyncio.Event()
    pid = (await post_text(rig)).json()["id"]
    await wait_for(lambda: rig.store.get_paper(pid).status == "running")
    task, body, _ = await open_stream(rig.app, f"/papers/{pid}/events")
    await wait_for(lambda: body().count(": ping\n\n") >= 2)
    assert 'data: {"type":"stage","stage":"parse","status":"start"}\n\n' in body()
    fake_runner.gate.set()
    await asyncio.wait_for(task, 5)
    assert sse_events(body())[-1]["type"] == "graph"


async def test_disconnect_stops_generator_and_frees_subscription(fake_runner, rig, monkeypatch):
    monkeypatch.setattr(api_mod, "PING_INTERVAL", 0.05)
    fake_runner.gate = asyncio.Event()
    pid = (await post_text(rig)).json()["id"]
    await wait_for(lambda: rig.store.get_paper(pid).status == "running")
    task, body, disconnect = await open_stream(rig.app, f"/papers/{pid}/events")
    await wait_for(lambda: ": ping" in body())
    assert rig.app.state.bus._subs.get(pid)
    disconnect()
    await asyncio.wait_for(task, 2)
    assert not rig.app.state.bus._subs.get(pid)
    fake_runner.gate.set()
    await wait_for(lambda: rig.store.get_paper(pid).status == "done")


async def test_stream_ends_with_store_state_if_bus_has_nothing(rig, monkeypatch):
    """A run that finished without the subscriber seeing it (log gone) must still end the stream."""
    monkeypatch.setattr(api_mod, "PING_INTERVAL", 0.05)
    pid = rig.seed("running", graph=False)
    task, body, _ = await open_stream(rig.app, f"/papers/{pid}/events")
    await wait_for(lambda: ": ping" in body())
    g = mock_graph()
    rig.store.save_graph(pid, g)
    rig.store.set_status(pid, "done")
    await asyncio.wait_for(task, 2)
    assert sse_events(body())[-1]["type"] == "graph"


def record_store_threads(monkeypatch, store, *names):
    """Which threads call these Store methods: the event loop's thread must not."""
    seen: list[tuple[str, bool]] = []
    for name in names:
        real = getattr(store, name)

        def spy(*a, _real=real, _name=name, **k):
            seen.append((_name, threading.current_thread() is threading.main_thread()))
            return _real(*a, **k)

        monkeypatch.setattr(store, name, spy)
    return seen


async def test_sse_store_reads_run_off_the_event_loop(rig, monkeypatch):
    monkeypatch.setattr(api_mod, "PING_INTERVAL", 0.05)
    pid = rig.seed("running", graph=False)
    seen = record_store_threads(monkeypatch, rig.store, "get_paper")
    task, body, _ = await open_stream(rig.app, f"/papers/{pid}/events")
    await wait_for(lambda: body().count(": ping") >= 2)
    rig.store.save_graph(pid, mock_graph())
    rig.store.set_status(pid, "done")
    await asyncio.wait_for(task, 2)
    stream_reads = [on_loop for name, on_loop in seen if name == "get_paper"]
    assert len(stream_reads) >= 3 and not any(stream_reads)


async def test_spend_cap_reads_run_off_the_event_loop(fake_runner, rig, monkeypatch):
    seen = record_store_threads(monkeypatch, rig.store, "spend_on")
    r = await post_text(rig)
    assert r.status_code == 200
    await wait_for(lambda: rig.store.get_paper(r.json()["id"]).status == "done")
    reads = [on_loop for name, on_loop in seen if name == "spend_on"]
    assert len(reads) >= 2 and not any(reads)  # at submission and again in the run slot


# ---------------------------------------------------------------- lifespan

async def test_startup_fails_leftovers_and_removes_expired(tmp_path):
    r = Rig(tmp_path)
    run, queued, done = r.seed("running", graph=False), r.seed("queued", graph=False), r.seed("done")
    old = r.seed("done")
    up = Path(r.settings.upload_dir)
    up.mkdir()
    (up / f"{old}.pdf").write_bytes(b"%PDF-")
    (up / f"{done}.pdf").write_bytes(b"%PDF-")
    demo = r.seed("done", paper_id=DEMO_ID)
    with r.store.engine.begin() as c:
        c.execute(update(papers).where(papers.c.id.in_([old, demo])).values(created_at=old_time(days=30)))
    async with r.app.router.lifespan_context(r.app):
        for pid in (run, queued):
            row = r.store.get_paper(pid)
            assert row.status == "failed" and row.error_message == "The check was interrupted by a restart"
        assert r.store.get_paper(done).status == "done"
        assert r.store.get_paper(old) is None and not (up / f"{old}.pdf").exists()
        assert (up / f"{done}.pdf").exists()
        assert r.store.get_paper(demo) is not None


async def test_cleanup_drops_registry_cache_rows_older_than_a_day_but_keeps_grades(tmp_path):
    from topple_pipeline.store import cache
    r = Rig(tmp_path)
    for kind in ("resolve", "notices", "grade"):
        r.store.cache_put(kind, "old", {"v": 1})
        r.store.cache_put(kind, "new", {"v": 2})
    with r.store.engine.begin() as c:
        c.execute(update(cache).where(cache.c.key == "old").values(created_at=old_time(hours=25)))
    async with r.app.router.lifespan_context(r.app):
        for kind in ("resolve", "notices"):
            assert r.store.cache_get(kind, "old") is None and r.store.cache_get(kind, "new") == {"v": 2}
        assert r.store.cache_get("grade", "old") == {"v": 1}  # grades do not expire


async def test_cleanup_repeats(tmp_path, monkeypatch):
    monkeypatch.setattr(api_mod, "CLEANUP_INTERVAL", 0.05)
    r = Rig(tmp_path)
    async with r.app.router.lifespan_context(r.app):
        pid = r.seed("done")
        with r.store.engine.begin() as c:
            c.execute(update(papers).where(papers.c.id == pid).values(created_at=old_time(days=30)))
        await wait_for(lambda: r.store.get_paper(pid) is None)


async def test_shutdown_cancels_running_tasks(tmp_path, fake_runner):
    r = Rig(tmp_path)
    fake_runner.gate = asyncio.Event()
    async with r.app.router.lifespan_context(r.app):
        async with r.client() as c:
            await c.post("/papers", json={"text": TEXT})
        await wait_for(lambda: fake_runner.in_flight == 1)
    assert fake_runner.in_flight == 0
    assert not r.app.state.tasks


# ================================================================ fix round 1

async def burst(rig, n):
    return await asyncio.gather(*[post_text(rig, text=f"Title {i}\n\nbody body", ip=f"10.0.{i // 200}.{i % 200}")
                                  for i in range(n)])


async def test_spend_cap_bounds_queued_runs_and_pending_queue(fake_runner, rig):
    rig.store.add_spend(_today(), 9.99)
    fake_runner.gate = asyncio.Event()
    rs = await burst(rig, 60)
    ok = [r for r in rs if r.status_code == 200]
    busy = [r for r in rs if r.status_code == 503]
    assert len(ok) == 20 and len(busy) == 40
    assert busy[0].json()["detail"] == "We're busy right now — try again in a few minutes"
    ids = [r.json()["id"] for r in ok]
    await wait_for(lambda: fake_runner.in_flight == 3)
    rig.store.add_spend(_today(), 100.0)  # the cap is now blown
    fake_runner.gate.set()
    await wait_for(lambda: all(rig.store.get_paper(i).status in ("done", "failed") for i in ids))
    rows = [rig.store.get_paper(i) for i in ids]
    assert len(fake_runner.calls) == 3  # the three already running finished, none of the queue started
    assert sum(r.status == "done" for r in rows) == 3
    failed = [r for r in rows if r.status == "failed"]
    assert len(failed) == 17
    assert all(r.error_message == SPEND_FULL and r.error_stage is None for r in failed)


async def test_queued_viewer_gets_budget_error_without_stage(fake_runner, rig, monkeypatch):
    monkeypatch.setattr(api_mod, "PING_INTERVAL", 0.05)
    fake_runner.gate = asyncio.Event()
    ids = [(await post_text(rig, ip=f"3.3.3.{i}")).json()["id"] for i in range(4)]
    await wait_for(lambda: fake_runner.in_flight == 3)
    task, body, _ = await open_stream(rig.app, f"/papers/{ids[3]}/events")
    await wait_for(lambda: ": ping" in body())
    rig.store.add_spend(_today(), 100.0)
    fake_runner.gate.set()
    await asyncio.wait_for(task, 3)
    assert sse_events(body()) == [{"type": "error", "message": SPEND_FULL}]
    row = rig.store.get_paper(ids[3])
    assert row.status == "failed" and row.error_message == SPEND_FULL and row.error_stage is None
    await wait_for(lambda: all(rig.store.get_paper(i).status == "done" for i in ids[:3]))


async def test_busy_limit_is_patchable(fake_runner, rig, monkeypatch):
    monkeypatch.setattr(api_mod, "MAX_PENDING_RUNS", 1)
    fake_runner.gate = asyncio.Event()
    assert (await post_text(rig, ip="1.0.0.1")).status_code == 200
    r = await post_text(rig, ip="1.0.0.2")
    assert r.status_code == 503 and "busy" in r.json()["detail"]
    fake_runner.gate.set()


async def test_made_up_ids_do_not_leak_locks(rig):
    for i in range(200):
        r = await rig.http.post(f"/papers/p_{i:012d}/pull", json={"node": "a", "pulled": True})
        assert r.status_code == 404
        await rig.http.put(f"/papers/nope{i}/overrides", json={"overrides": []})
    assert len(rig.app.state.paper_locks) == 0


async def test_paper_lock_is_collected_after_use(rig):
    import gc
    pid = rig.seed("done")
    assert (await rig.http.post(f"/papers/{pid}/pull", json={"node": "ref2", "pulled": True})).status_code == 200
    gc.collect()
    assert len(rig.app.state.paper_locks) == 0


async def test_queued_pdf_is_read_from_disk_when_it_runs(fake_runner, rig):
    fake_runner.gate = asyncio.Event()
    pdf = build_pdf()
    for i in range(3):
        await post_text(rig, ip=f"4.4.4.{i}")
    await wait_for(lambda: fake_runner.in_flight == 3)
    r = await rig.http.post("/papers", files={"file": ("a.pdf", pdf, "application/pdf")})
    pid = r.json()["id"]
    fake_runner.gate.set()
    await wait_for(lambda: rig.store.get_paper(pid).status == "done")
    assert dict(fake_runner.calls)[pid] == pdf


async def test_queued_pdf_with_missing_file_fails_cleanly(fake_runner, rig):
    fake_runner.gate = asyncio.Event()
    for i in range(3):
        await post_text(rig, ip=f"4.4.4.{i}")
    await wait_for(lambda: fake_runner.in_flight == 3)
    pid = (await rig.http.post("/papers", files={"file": ("a.pdf", build_pdf(), "application/pdf")})).json()["id"]
    Path(rig.store.get_paper(pid).source_ref).unlink()
    fake_runner.gate.set()
    await wait_for(lambda: rig.store.get_paper(pid).status == "failed")
    assert rig.store.get_paper(pid).error_message == "The upload could not be read"
    assert pid not in dict(fake_runner.calls)


async def test_client_ip_uses_entry_counted_from_the_right(fake_runner, rig):
    for i in range(3):
        assert (await post_text(rig, ip=f"1.2.3.{i}, 5.5.5.5")).status_code == 200  # spoofed first entry
    r = await post_text(rig, ip="1.2.3.99, 5.5.5.5")
    assert r.status_code == 429


async def test_client_ip_hops_zero_ignores_header(fake_runner, tmp_path):
    r = Rig(tmp_path, trusted_proxy_hops=0)
    async with r.app.router.lifespan_context(r.app):
        r.http = r.client()
        for i in range(3):
            assert (await post_text(r, ip=f"1.2.3.{i}")).status_code == 200
        assert (await post_text(r, ip="9.9.9.9")).status_code == 429  # all share the socket peer
        await r.http.aclose()


async def test_client_ip_garbage_falls_back_to_peer(fake_runner, rig):
    for i in range(3):
        assert (await post_text(rig, ip=f"garbage {i}")).status_code == 200
    assert (await post_text(rig, ip="<script>")).status_code == 429
    assert (await post_text(rig)).status_code == 429  # same peer key
    assert (await post_text(rig, ip="6.6.6.6")).status_code == 200


async def test_client_ip_too_few_entries_falls_back_to_peer(fake_runner, tmp_path):
    r = Rig(tmp_path, trusted_proxy_hops=2)
    async with r.app.router.lifespan_context(r.app):
        r.http = r.client()
        for i in range(3):
            assert (await post_text(r, ip="1.1.1.1")).status_code == 200
        assert (await post_text(r, ip="2.2.2.2")).status_code == 429
        await r.http.aclose()


async def test_unhandled_500_carries_cors_headers(tmp_path, monkeypatch):
    r = Rig(tmp_path)
    pid = r.seed("done")
    monkeypatch.setattr(api_mod, "render_markdown", lambda g: 1 / 0)
    transport = httpx.ASGITransport(app=r.app, raise_app_exceptions=False)
    async with r.app.router.lifespan_context(r.app), httpx.AsyncClient(transport=transport, base_url="http://t") as c:
        resp = await c.get(f"/papers/{pid}/report?format=md", headers={"Origin": ORIGIN})
    assert resp.status_code == 500 and resp.json() == {"detail": "Something went wrong"}
    assert resp.headers["access-control-allow-origin"] == ORIGIN


async def test_text_or_doi_sent_as_a_file_is_400(rig):
    for field in ("text", "doi"):
        r = await rig.http.post("/papers", files={field: ("x.txt", b"hello", "text/plain")})
        assert r.status_code == 400 and isinstance(r.json()["detail"], str)


async def test_oversized_chunked_json_is_413(rig):
    pid = rig.seed("done")

    def chunks():
        async def gen():
            for _ in range(2 * 1024):
                yield b" " * 1024
        return gen()

    for method, path in (("PUT", f"/papers/{pid}/overrides"), ("POST", f"/papers/{pid}/override"),
                         ("POST", f"/papers/{pid}/pull")):
        r = await rig.http.request(method, path, content=chunks(), headers={"Content-Type": "application/json"})
        assert r.status_code == 413 and r.json()["detail"] == "That request is too large"


@pytest.mark.parametrize("ctype", ["application/x-pdf", "application/octet-stream", "application/pdf"])
async def test_pdf_content_types_accepted_when_magic_matches(fake_runner, rig, ctype):
    r = await rig.http.post("/papers", files={"file": ("a.pdf", build_pdf(), ctype)})
    assert r.status_code == 200


async def test_pdf_without_content_type_accepted_but_magic_still_required(fake_runner, rig):
    head = b'--B\r\nContent-Disposition: form-data; name="file"; filename="a.pdf"\r\n\r\n'
    h = {"Content-Type": "multipart/form-data; boundary=B"}
    assert (await rig.http.post("/papers", content=head + build_pdf() + b"\r\n--B--\r\n", headers=h)).status_code == 200
    assert (await rig.http.post("/papers", content=head + b"nope\r\n--B--\r\n", headers=h)).status_code == 415


async def test_id_with_trailing_newline_is_404(rig):
    pid = rig.seed("done")
    r = await rig.http.get(f"/papers/{pid}%0A/report?format=md")
    assert r.status_code == 404


def pin(i):
    return {"op": "pin", "by": "user", "node": "ref2", "value": 0.5, "reason": f"r{i}"}


async def test_override_total_is_capped_but_put_undo_works_at_500(rig):
    pid = rig.seed("done")
    full = [pin(i) for i in range(500)]
    assert (await rig.http.put(f"/papers/{pid}/overrides", json={"overrides": full})).status_code == 200
    r = await rig.http.post(f"/papers/{pid}/override", json={"ops": [pin(500)]})
    assert r.status_code == 400 and r.json()["detail"] == "Too many changes on this paper"
    undone = await rig.http.put(f"/papers/{pid}/overrides", json={"overrides": full[:-1]})
    assert undone.status_code == 200 and len(undone.json()["overrides"]) == 499
    assert (await rig.http.post(f"/papers/{pid}/override", json={"ops": [pin(500)]})).status_code == 200
    assert (await rig.http.post(f"/papers/{pid}/override", json={"ops": [pin(501)]})).status_code == 400


async def test_json_errors_are_human_readable(rig):
    pid = rig.seed("done")
    for path, method in (("/papers", "POST"), (f"/papers/{pid}/pull", "POST"), (f"/papers/{pid}/overrides", "PUT")):
        r = await rig.http.request(method, path, content=b"{nope", headers={"Content-Type": "application/json"})
        assert r.status_code == 400 and r.json()["detail"] == "That request wasn't valid JSON"


async def test_orphan_upload_sweep(tmp_path):
    import os
    r = Rig(tmp_path)
    up = Path(r.settings.upload_dir)
    up.mkdir()
    pid = r.seed("done")
    kept = up / f"{pid}.pdf"
    kept.write_bytes(b"%PDF-")
    old = up / "p_orphanorphan.pdf"
    fresh = up / "p_freshfresh00.pdf"
    other = up / "notes.txt"
    for f in (old, fresh, other):
        f.write_bytes(b"x")
    stale = datetime.now().timestamp() - 30 * 86400
    for f in (old, kept, other):
        os.utime(f, (stale, stale))
    async with r.app.router.lifespan_context(r.app):
        pass
    assert not old.exists()
    assert kept.exists() and fresh.exists() and other.exists()
