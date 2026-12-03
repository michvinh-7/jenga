import asyncio
import json
import logging

import pytest
from topple_core.constants import HEALTH
from topple_core.report import render_markdown
from topple_core.schema import Edge, Graph, Node, parse_graph, validate_graph
from topple_core.stability import state_for

from topple_pipeline import http
from topple_pipeline import runner as runner_mod
from topple_pipeline.config import Settings, get_settings
from topple_pipeline.resolve import Resolved
from topple_pipeline.runner import EventBus, Runner
from topple_pipeline.store import Store

from fakes import World, claim, conclusion, ref, structure
from pdfs import build_pdf, empty_pdf

STAGES = ["parse", "extract", "resolve", "check", "grade", "score"]
MODEL = "claude-sonnet-5-5"


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(http, "RETRY_DELAY", 0)


def three_refs():
    """R2 is cited centrally by C2 which con_1 rests on; con_2 rests on clean R1/R3."""
    return structure(
        [ref("R1", "10.1001/a"), ref("R2", "10.1001/b"), ref("R3", "10.1001/c")],
        [
            claim("C1", "Sleep helps memory.", [("R1", "central")]),
            claim("C2", "Coffee harms sleep.", [("R2", "central")]),
            claim("C3", "Exercise lifts mood.", [("R3", "central")]),
        ],
        [
            conclusion("K1", "Coffee should be avoided.", [("C2", "central")]),
            conclusion("K2", "Sleep and exercise matter.", [("C1", "central"), ("C3", "central")]),
        ],
    )


class Rig:
    def __init__(self, world: World, ttl: float = 600.0):
        self.world = world
        self.store = Store("sqlite:///:memory:")
        self.bus = EventBus(ttl=ttl)
        self.runner = Runner(self.store, self.bus, world.client(), world.claude(self.store),
                             Settings(extract_model=MODEL))
        self.pid = self.store.create_paper("text", "pasted", None, MODEL)

    async def run(self, source="Sparse Attention\n\nSome body text of the paper.", kind="text"):
        await self.runner.run(self.pid, source, kind, MODEL)

    async def events(self) -> list[dict]:
        return [e async for e in self.bus.subscribe(self.pid)]


def last_graph(events) -> Graph:
    assert events[-1]["type"] == "graph"
    return parse_graph(events[-1]["graph"])


async def test_full_run_events_graph_and_store():
    rig = Rig(World(three_refs()))
    await rig.run()
    events = await rig.events()
    stages = [(e["stage"], e["status"]) for e in events if e["type"] == "stage"]
    assert stages == [(s, st) for s in STAGES for st in ("start", "done")]
    # stage events are in order relative to each other and the graph is last
    assert events[-1]["type"] == "graph"
    assert [e["type"] for e in events].count("graph") == 1
    graph = last_graph(events)
    validate_graph(graph)
    assert graph.model == MODEL
    assert graph.paper == {"id": rig.pid, "title": "Sparse Attention"}
    assert graph.overrides == [] and graph.pulled == []
    assert len([n for n in graph.nodes if n.layer == "citation"]) == 3
    assert len([e for e in graph.edges if e.verdict]) == 3
    assert all(e.verdict == "supported" for e in graph.edges if e.verdict)
    for n in graph.nodes:
        if n.layer == "citation":
            assert n.status == "ok" and n.health == HEALTH["ok"] and n.doi
    row = rig.store.get_paper(rig.pid)
    assert row.status == "done"
    assert row.graph.model_dump(by_alias=True, mode="json", exclude_none=True) == events[-1]["graph"]


async def test_stage_start_precedes_its_events():
    rig = Rig(World(three_refs()))
    await rig.run()
    events = await rig.events()
    idx = {(e["stage"], e["status"]): i for i, e in enumerate(events) if e["type"] == "stage"}
    for i, e in enumerate(events):
        if e["type"] == "edge" and "verdict" in e["edge"]:
            assert idx[("grade", "start")] < i < idx[("grade", "done")]
        if e["type"] == "node" and e["node"]["layer"] == "citation":
            assert idx[("resolve", "start")] < i < idx[("check", "done")]


async def test_retracted_central_citation_makes_conclusion_fall():
    w = World(three_refs())
    w.retracted.add("10.1001/b")
    rig = Rig(w)
    await rig.run()
    graph = last_graph(await rig.events())
    nodes = {n.id: n for n in graph.nodes}
    assert nodes["cit_2"].status == "retracted" and nodes["cit_2"].health == 0.0
    assert nodes["cit_2"].evidence["notice_url"].startswith("https://doi.org/")
    assert state_for(graph.stability["con_1"]) == "fallen"
    assert state_for(graph.stability["con_2"]) == "stable"


async def test_late_subscriber_gets_full_log_ending_in_graph():
    rig = Rig(World(three_refs()))
    await rig.run()
    first = await rig.events()
    second = await rig.events()
    assert first == second
    assert first[0] == {"type": "stage", "stage": "parse", "status": "start"}
    assert first[-1]["type"] == "graph"


async def test_subscriber_joining_mid_run_gets_earlier_then_new_events():
    w = World(three_refs())
    w.delay = 0.03
    rig = Rig(w)
    seen: list[dict] = []

    async def watcher():
        async for e in rig.bus.subscribe(rig.pid):
            seen.append(e)

    watch = asyncio.create_task(watcher())
    task = asyncio.create_task(rig.run())
    for _ in range(200):
        await asyncio.sleep(0.01)
        if any(e["type"] == "node" for e in seen):
            break
    assert not task.done() and rig.bus.has_log(rig.pid)
    events = await asyncio.wait_for(rig.events(), 10)
    await task
    await watch
    assert events[0] == {"type": "stage", "stage": "parse", "status": "start"}
    assert events[-1]["type"] == "graph"
    assert events == seen == await rig.events()


async def test_two_concurrent_subscribers_each_get_everything():
    w = World(three_refs())
    w.delay = 0.01
    rig = Rig(w)
    a = asyncio.create_task(rig.events())
    b = asyncio.create_task(rig.events())
    await asyncio.sleep(0)
    await rig.run()
    ea, eb = await asyncio.wait_for(asyncio.gather(a, b), 10)
    assert ea == eb == await rig.events()
    assert ea[-1]["type"] == "graph"


async def test_parse_error_publishes_error_and_fails():
    rig = Rig(World(three_refs()))
    await rig.run(empty_pdf(), "pdf")
    events = await rig.events()
    assert events[-1] == {"type": "error", "stage": "parse", "message": "Couldn't read any text from this PDF"}
    assert [e["type"] for e in events].count("error") == 1
    assert events[-2] == {"type": "stage", "stage": "parse", "status": "start"}
    row = rig.store.get_paper(rig.pid)
    assert row.status == "failed" and row.error_stage == "parse"
    assert row.error_message == "Couldn't read any text from this PDF"


async def test_pdf_source_runs():
    rig = Rig(World(three_refs()))
    await rig.run(build_pdf(), "pdf")
    graph = last_graph(await rig.events())
    assert graph.paper["title"] == "Sparse Attention for Long Documents"


async def test_server_path_never_parses_a_pdf_in_process(monkeypatch):
    from topple_pipeline import parse as parse_mod

    def boom(_):
        raise AssertionError("parse_pdf called in the server process")

    monkeypatch.setattr(parse_mod, "parse_pdf", boom)
    if hasattr(runner_mod, "parse_pdf"):
        monkeypatch.setattr(runner_mod, "parse_pdf", boom)
    rig = Rig(World(three_refs()))
    await rig.run(build_pdf(), "pdf")
    graph = last_graph(await rig.events())
    assert graph.paper["title"] == "Sparse Attention for Long Documents"
    assert graph.integrity["status"] == "clean"


async def test_runner_passes_the_parse_limits(monkeypatch):
    seen = {}

    async def fake_safe(data, *, memory_mb=None, timeout_s=None):
        seen.update(memory_mb=memory_mb, timeout_s=timeout_s)
        from topple_pipeline.parse import parse_pdf
        return parse_pdf(data)

    monkeypatch.setattr(runner_mod, "parse_pdf_safe", fake_safe)
    rig = Rig(World(three_refs()))
    rig.runner.settings = Settings(extract_model=MODEL, parse_memory_mb=777, parse_timeout_s=12.5)
    await rig.run(build_pdf(), "pdf")
    assert last_graph(await rig.events()).paper["title"] == "Sparse Attention for Long Documents"
    assert seen == {"memory_mb": 777, "timeout_s": 12.5}


async def test_extract_failure_twice_gives_extract_error():
    w = World(three_refs())
    w.claude_status = 500
    rig = Rig(w)
    await rig.run()
    events = await rig.events()
    assert events[-1] == {"type": "error", "stage": "extract", "message": "Couldn't read this paper's structure"}
    assert rig.store.get_paper(rig.pid).error_stage == "extract"
    assert rig.store.get_paper(rig.pid).status == "failed"


async def test_unresolvable_reference_degrades_to_unresolved():
    w = World(three_refs())
    w.broken.add("10.1001/b")
    rig = Rig(w)
    await rig.run()
    graph = last_graph(await rig.events())
    nodes = {n.id: n for n in graph.nodes}
    assert nodes["cit_2"].status == "unresolved" and nodes["cit_2"].health is None
    assert nodes["cit_1"].status == "ok"
    # its edge exists but cannot be verified (no abstract)
    edge = next(e for e in graph.edges if e.from_ == "cit_2")
    assert edge.verdict == "cant_verify"
    assert rig.store.get_paper(rig.pid).status == "done"


async def test_not_found_reference_still_gets_an_edge():
    w = World(three_refs())
    w.unknown.add("10.1001/c")
    rig = Rig(w)
    await rig.run()
    graph = last_graph(await rig.events())
    assert {n.id: n for n in graph.nodes}["cit_3"].status == "not_found"
    assert next(e for e in graph.edges if e.from_ == "cit_3").verdict == "cant_verify"


async def test_per_item_exception_in_resolve_and_grade_is_isolated(monkeypatch):
    async def boom_resolve(client, store, r):
        if r.id == "cit_1":
            raise RuntimeError("secret-key-xyz")
        return await real_resolve(client, store, r)

    async def boom_grade(claude, store, model, text, resolved, **kw):
        if resolved.ref_id == "cit_3":
            raise RuntimeError("secret-key-xyz")
        return await real_grade(claude, store, model, text, resolved, **kw)

    real_resolve, real_grade = runner_mod.resolve_reference, runner_mod.grade_edge
    monkeypatch.setattr(runner_mod, "resolve_reference", boom_resolve)
    monkeypatch.setattr(runner_mod, "grade_edge", boom_grade)
    rig = Rig(World(three_refs()))
    await rig.run()
    events = await rig.events()
    graph = last_graph(events)
    nodes = {n.id: n for n in graph.nodes}
    assert nodes["cit_1"].status == "unresolved"
    assert next(e for e in graph.edges if e.from_ == "cit_3").verdict == "cant_verify"
    assert "secret-key-xyz" not in str(events)


async def test_check_failure_keeps_provisional_node(monkeypatch):
    async def boom(*a, **k):
        raise RuntimeError("nope")

    monkeypatch.setattr(runner_mod, "check_notices", boom)
    rig = Rig(World(three_refs()))
    await rig.run()
    graph = last_graph(await rig.events())
    assert all(n.status == "ok" for n in graph.nodes if n.layer == "citation")


@pytest.mark.parametrize("target,stage", [
    ("scan_hidden_text", "parse"),
    ("extract_structure", "extract"),
    ("to_graph_parts", "extract"),
    ("compute_stability", "score"),
])
async def test_unexpected_exception_is_generic_and_names_running_stage(monkeypatch, caplog, target, stage):
    def boom(*a, **k):
        raise RuntimeError("secret-key-xyz")

    async def aboom(*a, **k):
        raise RuntimeError("secret-key-xyz")

    monkeypatch.setattr(runner_mod, target, aboom if target == "extract_structure" else boom)
    rig = Rig(World(three_refs()))
    with caplog.at_level(logging.ERROR):
        await rig.run()
    events = await rig.events()
    assert events[-1] == {"type": "error", "stage": stage,
                          "message": "Something went wrong while checking this paper"}
    assert "secret-key-xyz" not in str(events)
    # the log names the exception type and stage only: a message (e.g. a pydantic error) can embed paper text
    assert "secret-key-xyz" not in caplog.text
    rec = [r for r in caplog.records if r.name == "topple_pipeline.runner" and r.levelno >= logging.ERROR]
    assert len(rec) == 1 and rec[0].exc_info is None
    assert "RuntimeError" in rec[0].getMessage() and f"stage {stage}" in rec[0].getMessage()
    row = rig.store.get_paper(rig.pid)
    assert row.status == "failed" and row.error_stage == stage
    assert "secret-key-xyz" not in (row.error_message or "")


async def test_no_references_paper():
    s = structure([], [claim("C1", "We measured 12%.", kind="own_data")],
                  [conclusion("K1", "It works.", [("C1", "central")])])
    rig = Rig(World(s))
    await rig.run()
    graph = last_graph(await rig.events())
    assert [n.layer for n in graph.nodes] == ["claim", "conclusion"]
    assert [(e.from_, e.to) for e in graph.edges] == [("clm_1", "con_1")]
    assert rig.store.get_paper(rig.pid).status == "done"
    render_markdown(graph)


async def test_no_conclusions_paper():
    s = structure([ref("R1", "10.1001/a")], [claim("C1", "Sleep helps.", [("R1", "central")])], [])
    rig = Rig(World(s))
    await rig.run()
    graph = last_graph(await rig.events())
    assert not [n for n in graph.nodes if n.layer == "conclusion"]
    assert "No conclusions were found in this paper." in render_markdown(graph)
    assert rig.store.get_paper(rig.pid).status == "done"


async def test_unreferenced_citation_is_still_a_node():
    s = structure([ref("R1", "10.1001/a"), ref("R2", "10.1001/b")],
                  [claim("C1", "Sleep helps.", [("R1", "central")])],
                  [conclusion("K1", "Rest.", [("C1", "central")])])
    rig = Rig(World(s))
    await rig.run()
    graph = last_graph(await rig.events())
    assert {n.id for n in graph.nodes if n.layer == "citation"} == {"cit_1", "cit_2"}
    assert not [e for e in graph.edges if e.from_ == "cit_2"]


async def test_doi_source_puts_doi_in_paper():
    rig = Rig(World(three_refs()))
    rig.pid = rig.store.create_paper("doi", "10.5/paper", None, MODEL)
    await rig.run(kind="doi")
    assert last_graph(await rig.events()).paper["doi"] == "10.5/paper"


def replay(events: list[dict]) -> None:
    """Apply node/edge events like the web app: every partial graph must validate."""
    nodes: dict[str, dict] = {}
    edges: dict[tuple[str, str], dict] = {}
    terminal_seen = False
    for ev in events:
        assert not terminal_seen, "event after a terminal event"
        if ev["type"] in ("graph", "error"):
            terminal_seen = True
        if ev["type"] == "node":
            n = Node.model_validate(ev["node"])
            nodes[n.id] = ev["node"]
        elif ev["type"] == "edge":
            e = Edge.model_validate(ev["edge"])
            assert e.from_ in nodes and e.to in nodes, "edge before its nodes"
            edges[(e.from_, e.to)] = ev["edge"]
        else:
            continue
        # strict JSON path, mirroring the web app's schema validation
        partial = {"paper": {}, "integrity": {}, "nodes": list(nodes.values()), "edges": list(edges.values())}
        parse_graph(json.loads(json.dumps(partial)))


async def test_p27_replay_every_partial_graph_validates():
    w = World(three_refs())
    w.retracted.add("10.1001/b")   # forces a re-published citation node
    w.broken.add("10.1001/c")      # and an unresolved one
    w.delay = 0.005
    rig = Rig(w)
    await rig.run()
    events = await rig.events()
    assert sum(1 for e in events if e["type"] == "node" and e["node"]["id"] == "cit_2") == 2
    replay(events)
    assert events[-1]["type"] == "graph"
    # the final graph equals what the stream built
    assert len([e for e in events if e["type"] == "edge"]) == len(last_graph(events).edges)


async def test_replay_holds_when_run_fails_late(monkeypatch):
    monkeypatch.setattr(runner_mod, "compute_stability", lambda g: (_ for _ in ()).throw(RuntimeError("x")))
    rig = Rig(World(three_refs()))
    await rig.run()
    events = await rig.events()
    assert events[-1]["type"] == "error"
    replay(events)


async def test_concurrency_bounds(monkeypatch):
    # Retraction checks search Crossref, which allows several at once only with a contact email
    # (tests/test_crossref_pacing.py covers the public pool's one at a time).
    monkeypatch.setenv("CONTACT_EMAIL", "team@example.org")
    get_settings.cache_clear()
    refs = [ref(f"R{i}", f"10.1001/r{i}") for i in range(24)]
    claims = [claim(f"C{i}", f"Claim number {i} is true.", [(f"R{i}", "central")]) for i in range(24)]
    s = structure(refs, claims, [conclusion("K1", "All true.", [(f"C{i}", "central") for i in range(24)])])
    w = World(s)
    w.delay = 0.02
    rig = Rig(w)
    await rig.run()
    assert last_graph(await rig.events())
    assert 2 <= w.max_in_flight["resolve"] <= 8
    assert 2 <= w.max_in_flight["check"] <= 8
    assert 2 <= w.max_in_flight["grade"] <= 5


async def test_cancellation_propagates_marks_failed_and_publishes_nothing():
    w = World(three_refs())
    w.delay = 5
    rig = Rig(w)
    seen: list[dict] = []

    async def watcher():
        async for e in rig.bus.subscribe(rig.pid):
            seen.append(e)

    watch = asyncio.create_task(watcher())
    task = asyncio.create_task(rig.run())
    for _ in range(200):
        await asyncio.sleep(0.01)
        if w.calls:
            break
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.wait_for(watch, 1)  # live subscriber ended cleanly
    assert not rig.bus.has_log(rig.pid)
    row = rig.store.get_paper(rig.pid)
    assert row.status == "failed" and row.error_stage == "extract"
    assert row.error_message == "The check was interrupted"
    assert seen and all(e["type"] not in ("error", "graph") for e in seen)


async def test_status_is_running_during_run():
    w = World(three_refs())
    w.delay = 0.05
    rig = Rig(w)
    task = asyncio.create_task(rig.run())
    await asyncio.sleep(0.02)
    assert rig.store.get_paper(rig.pid).status == "running"
    await task


# ---- EventBus ---------------------------------------------------------------

async def test_bus_ignores_publish_after_terminal_and_warns(caplog):
    bus = EventBus()
    bus.publish("p", {"type": "stage", "stage": "parse", "status": "start"})
    bus.publish("p", {"type": "error", "stage": "parse", "message": "bad"})
    with caplog.at_level(logging.WARNING):
        bus.publish("p", {"type": "node", "node": {}})
        bus.publish("p", {"type": "graph", "graph": {}})
    assert "after the terminal event" in caplog.text
    events = [e async for e in bus.subscribe("p")]
    assert [e["type"] for e in events] == ["stage", "error"]


async def test_bus_stops_after_terminal_even_if_log_has_more():
    bus = EventBus()
    bus.publish("p", {"type": "graph", "graph": {}})
    assert [e["type"] async for e in bus.subscribe("p")] == ["graph"]


async def test_bus_close_drops_log_after_ttl():
    bus = EventBus(ttl=0.05)
    bus.publish("p", {"type": "graph", "graph": {}})
    assert bus.has_log("p")
    await asyncio.sleep(0.15)
    assert not bus.has_log("p")


async def test_bus_close_ends_waiting_subscribers():
    bus = EventBus()
    bus.publish("p", {"type": "stage", "stage": "parse", "status": "start"})
    got = []

    async def sub():
        async for e in bus.subscribe("p"):
            got.append(e)

    t = asyncio.create_task(sub())
    await asyncio.sleep(0.01)
    bus.close("p")
    await asyncio.wait_for(t, 1)
    assert len(got) == 1 and not bus.has_log("p")


async def test_bus_keeps_papers_separate():
    bus = EventBus()
    bus.publish("a", {"type": "graph", "graph": {"x": 1}})
    bus.publish("b", {"type": "error", "message": "m"})
    assert [e async for e in bus.subscribe("a")] == [{"type": "graph", "graph": {"x": 1}}]
    assert [e async for e in bus.subscribe("b")] == [{"type": "error", "message": "m"}]


# ---- fix round 1 ----------------------------------------------------------------

def patch_resolve(monkeypatch, retracted, doi=None):
    real = runner_mod.resolve_reference

    async def fake(client, store, r):
        if r.id != "cit_2":
            return await real(client, store, r)
        return Resolved(r.id, "found", doi, "A title of some length", 2020,
                        "This study of it found that the treatment clearly improved outcomes in adults.",
                        "Smith 2020", retracted)

    monkeypatch.setattr(runner_mod, "resolve_reference", fake)


async def test_doi_less_found_ref_flagged_by_openalex_is_retracted(monkeypatch):
    patch_resolve(monkeypatch, True)
    rig = Rig(World(three_refs()))
    await rig.run()
    graph = last_graph(await rig.events())
    n = {x.id: x for x in graph.nodes}["cit_2"]
    assert n.status == "retracted" and n.health == 0.0
    assert state_for(graph.stability["con_1"]) == "fallen"
    assert state_for(graph.stability["con_2"]) == "stable"


async def test_doi_less_found_ref_unflagged_is_ok_but_unchecked(monkeypatch):
    patch_resolve(monkeypatch, False)
    rig = Rig(World(three_refs()))
    await rig.run()
    n = {x.id: x for x in last_graph(await rig.events()).nodes}["cit_2"]
    assert n.status == "ok" and n.evidence == {"notice_check": "unavailable"}


async def test_check_failure_still_honours_openalex_retraction(monkeypatch):
    async def boom(*a, **k):
        raise RuntimeError("nope")

    patch_resolve(monkeypatch, True, doi="10.1001/b")
    monkeypatch.setattr(runner_mod, "check_notices", boom)
    rig = Rig(World(three_refs()))
    await rig.run()
    events = await rig.events()
    n = {x.id: x for x in last_graph(events).nodes}["cit_2"]
    assert n.status == "retracted" and n.health == 0.0
    replay(events)


async def test_taskgroup_escape_cancels_siblings(monkeypatch):
    refs = [ref(f"R{i}", f"10.1001/r{i}") for i in range(6)]
    claims = [claim(f"C{i}", f"Claim number {i} is true.", [(f"R{i}", "central")]) for i in range(6)]
    s = structure(refs, claims, [conclusion("K1", "All true.", [(f"C{i}", "central") for i in range(6)])])
    w = World(s)
    w.delay = 0.05
    rig = Rig(w)

    def bad_to_edge(*a, **k):  # raises outside the per-item try
        raise RuntimeError("secret-key-xyz")

    monkeypatch.setattr(runner_mod, "to_edge", bad_to_edge)
    await rig.run()
    events = await rig.events()
    assert events[-1] == {"type": "error", "stage": "grade",
                          "message": "Something went wrong while checking this paper"}
    assert "secret-key-xyz" not in str(events)
    n = len(w.calls)
    await asyncio.sleep(0.2)
    assert len(w.calls) == n  # nothing keeps running after the failure


async def test_bus_drops_empty_subscriber_list():
    bus = EventBus()
    bus.publish("p", {"type": "stage", "stage": "parse", "status": "start"})

    gen = bus.subscribe("p")
    await gen.__anext__()  # registered and replaying
    assert "p" in bus._subs
    await gen.aclose()
    assert "p" not in bus._subs


async def test_bus_new_run_after_close_starts_fresh_and_old_timer_is_cancelled():
    bus = EventBus(ttl=0.1)
    bus.publish("p", {"type": "graph", "graph": {"n": 1}})
    bus.close("p")
    bus.publish("p", {"type": "stage", "stage": "parse", "status": "start"})
    bus.publish("p", {"type": "graph", "graph": {"n": 2}})  # arms a new timer
    await asyncio.sleep(0.05)
    bus.publish("p", {"type": "node"})  # ignored (terminal)
    await asyncio.sleep(0.03)
    assert bus.has_log("p")
    assert [e["type"] async for e in bus.subscribe("p")] == ["stage", "graph"]
    await asyncio.sleep(0.1)
    assert not bus.has_log("p")


async def test_bus_close_cancels_pending_timer():
    bus = EventBus(ttl=0.1)
    bus.publish("p", {"type": "error", "message": "m"})
    first = bus._timers["p"]
    bus.close("p")
    assert first.cancelled() and "p" not in bus._timers


# ---- per-run cost bounds (final review C2) ------------------------------------------------------

NOT_GRADED_LINKS = "Not graded: too many links in this paper"
NOT_GRADED_DAILY = "Not graded: daily budget reached"
NOT_GRADED_RUN = "Not graded: this paper reached its checking budget"


def many_links(n_claims: int, per_claim: int, n_refs: int = 60) -> dict:
    """Claim i cites `per_claim` references: the first centrally, the rest as context."""
    refs = [ref(f"R{i}", f"10.1001/r{i}") for i in range(n_refs)]
    claims = [claim(f"C{c}", f"Claim number {c} about sleep.",
                    [(f"R{(c * per_claim + k) % n_refs}", "central" if k == 0 else "context")
                     for k in range(per_claim)])
              for c in range(n_claims)]
    return structure(refs, claims, [conclusion("K1", "It all matters.",
                                               [(f"C{c}", "central") for c in range(min(n_claims, 20))])])


def cite_edges(graph: Graph) -> list[Edge]:
    return [e for e in graph.edges if e.verdict is not None]


def reasons(graph: Graph) -> list[str | None]:
    return [(e.evidence or {}).get("reason") for e in cite_edges(graph)]


@pytest.fixture
def one_at_a_time(monkeypatch):
    monkeypatch.setattr(runner_mod, "GRADE_CONCURRENCY", 1)


def priced(monkeypatch, usd_per_call: float):
    """Every fake Claude call (10 input tokens) costs `usd_per_call`."""
    from topple_pipeline import claude as claude_mod
    monkeypatch.setitem(claude_mod.PRICES, MODEL, (usd_per_call * 1e6 / 10, 0.0))


async def test_graded_links_are_capped_central_first():
    w = World(many_links(50, 6))
    rig = Rig(w)
    assert rig.runner.settings.max_graded_links == 200
    await rig.run()
    graph = last_graph(await rig.events())
    validate_graph(graph)
    edges = cite_edges(graph)
    assert len(edges) == 300
    assert w.calls.count("grade") == 200  # exactly the cap, no call for the rest
    skipped = [e for e in edges if (e.evidence or {}).get("reason") == NOT_GRADED_LINKS]
    assert len(skipped) == 100 and all(e.verdict == "cant_verify" for e in skipped)
    assert all(e.role == "context" for e in skipped)  # every central link was graded
    # context links are taken in claim order: the skipped ones belong to the last claims
    assert {e.to for e in skipped} == {f"clm_{i}" for i in range(31, 51)}


async def test_daily_cap_reached_mid_run_stops_grading(one_at_a_time):
    w = World(many_links(5, 2))
    rig = Rig(w)
    rig.runner.claude.meter.cap_reached = lambda: w.calls.count("grade") >= 2
    await rig.run()
    graph = last_graph(await rig.events())
    assert w.calls.count("grade") == 2
    assert reasons(graph).count(NOT_GRADED_DAILY) == 8
    assert all(e.verdict == "cant_verify" for e in cite_edges(graph)
               if (e.evidence or {}).get("reason") == NOT_GRADED_DAILY)


async def test_run_budget_stops_grading(monkeypatch, one_at_a_time):
    priced(monkeypatch, 0.1)
    w = World(many_links(5, 2))
    rig = Rig(w)
    rig.runner.settings = Settings(extract_model=MODEL, run_budget_usd=0.35)
    await rig.run()
    graph = last_graph(await rig.events())
    # extraction ($0.10) always runs; then grade calls while this run has spent < $0.35
    assert w.calls.count("extract") == 1 and w.calls.count("grade") == 3
    assert reasons(graph).count(NOT_GRADED_RUN) == 7
    assert rig.runner.claude.meter.run_spent() == 0.0  # the scope ends with the run


async def test_concurrent_runs_have_separate_budgets(monkeypatch, one_at_a_time):
    priced(monkeypatch, 0.1)
    big, small = World(many_links(5, 2)), World(many_links(2, 1))
    big.delay = small.delay = 0.005  # interleave the two runs
    a, b = Rig(big), Rig(small)
    b.runner.claude.meter = a.runner.claude.meter  # one meter, as in the server
    for rig in (a, b):
        rig.runner.settings = Settings(extract_model=MODEL, run_budget_usd=0.35)
    await asyncio.gather(a.run(), b.run())
    ga, gb = last_graph(await a.events()), last_graph(await b.events())
    assert big.calls.count("grade") == 3 and reasons(ga).count(NOT_GRADED_RUN) == 7
    assert small.calls.count("grade") == 2 and NOT_GRADED_RUN not in reasons(gb)


async def test_not_graded_edges_never_make_anything_fall():
    rig = Rig(World(three_refs()))
    rig.runner.settings = Settings(extract_model=MODEL, max_graded_links=1)
    await rig.run()
    graph = last_graph(await rig.events())
    validate_graph(graph)
    assert reasons(graph).count(NOT_GRADED_LINKS) == 2
    assert all(state_for(s) != "fallen" for s in graph.stability.values() if s is not None)
    assert state_for(graph.stability["clm_1"]) == "stable"  # the graded one still scores


async def test_not_graded_results_are_not_cached(monkeypatch, one_at_a_time):
    w = World(many_links(5, 2))
    rig = Rig(w)
    rig.runner.claude.meter.cap_reached = lambda: True
    await rig.run()
    assert w.calls.count("grade") == 0
    with rig.store._connect() as c:
        from sqlalchemy import text
        assert c.execute(text("SELECT count(*) FROM cache WHERE kind = 'grade'")).scalar_one() == 0


async def test_cost_settings_from_env(monkeypatch):
    monkeypatch.setenv("RUN_BUDGET_USD", "1.5")
    monkeypatch.setenv("MAX_GRADED_LINKS", "50")
    monkeypatch.setenv("MAX_LINKS", "120")
    s = Settings()
    assert (s.run_budget_usd, s.max_graded_links, s.max_links) == (1.5, 50, 120)
    for k in ("RUN_BUDGET_USD", "MAX_GRADED_LINKS", "MAX_LINKS"):
        monkeypatch.delenv(k)
    s = Settings()
    assert (s.run_budget_usd, s.max_graded_links, s.max_links) == (2.0, 200, 400)


async def test_runner_applies_max_links():
    w = World(many_links(10, 3))
    rig = Rig(w)
    rig.runner.settings = Settings(extract_model=MODEL, max_links=7)
    await rig.run()
    graph = last_graph(await rig.events())
    assert len(cite_edges(graph)) == 7 and w.calls.count("grade") == 7


async def test_a_source_without_an_abstract_is_graded_against_europe_pmcs():
    world = World(three_refs())
    world.no_abstract.add("10.1001/a")
    world.europepmc["10.1001/a"] = "Europe PMC reports that sleep helps memory."
    rig = Rig(world)
    await rig.run()
    (graded,) = [e for e in last_graph(await rig.events()).edges if e.verdict and e.from_ == "cit_1"]
    assert graded.verdict == "supported" and graded.evidence["quote"] == world.europepmc["10.1001/a"]
