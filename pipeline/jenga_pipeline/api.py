"""HTTP API: the endpoints the web app talks to (contract/events.md)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response, StreamingResponse
from jenga_core.overrides import OverrideError, apply_overrides
from jenga_core.report import render_markdown
from jenga_core.schema import Graph, GraphError, Override
from jenga_core.stability import compute_stability
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictStr
from starlette.datastructures import Headers, UploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException

from jenga_pipeline.claude import ClaudeClient, SpendMeter
from jenga_pipeline.config import Settings
from jenga_pipeline.http import make_client
from jenga_pipeline.resolve import normalise_doi
from jenga_pipeline.runner import EventBus, Runner
from jenga_pipeline.store import DEMO_ID, PaperRow, Store

log = logging.getLogger(__name__)

PING_INTERVAL = 15.0
CLEANUP_INTERVAL = 6 * 3600
MAX_PDF_BYTES = 20 * 1024 * 1024
MAX_UPLOAD_BODY = MAX_PDF_BYTES + 64 * 1024  # multipart framing around the file
MAX_JSON_BODY = 1024 * 1024
MAX_TEXT_CHARS = 200_000
MAX_DOI_CHARS = 300
MAX_OPS = 500
RATE_LIMIT = 3
RATE_WINDOW = timedelta(hours=1)
MAX_CONCURRENT_RUNS = 3
RESTART_MESSAGE = "The check was interrupted by a restart"

ID_RE = re.compile(r"^(?:p_[A-Za-z0-9_-]{12}|demo)$")
TERMINAL = ("graph", "error")
PING = ": ping\n\n"

EXACTLY_ONE = "Send exactly one of: a PDF file, pasted text, or a DOI"
STILL_CHECKING = "Still checking"
NO_PAPER = "Paper not found"
SPEND_FULL = "Daily checking budget reached — try again tomorrow, or explore the demo paper"
RATE_LIMITED = f"You've checked {RATE_LIMIT} papers this hour — try again later"


class BodyTooLarge(Exception):
    pass


class _BodyLimit:
    """Caps request bodies: 20 MB for the PDF upload, 1 MB for everything else."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in ("POST", "PUT"):
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)
        multipart = headers.get("content-type", "").lower().startswith("multipart/form-data")
        limit = MAX_UPLOAD_BODY if multipart and scope["path"] == "/papers" else MAX_JSON_BODY
        declared = headers.get("content-length", "")
        if declared.isdigit() and int(declared) > limit:
            return await _too_large()(scope, receive, send)
        seen = 0

        async def limited():
            nonlocal seen
            msg = await receive()
            if msg["type"] == "http.request":
                seen += len(msg.get("body", b""))
                if seen > limit:
                    raise BodyTooLarge
            return msg

        await self.app(scope, limited, send)


def _too_large() -> JSONResponse:
    return JSONResponse({"detail": "That request is too large"}, status_code=413)


class PullBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    node: StrictStr = Field(max_length=200)
    pulled: StrictBool


class OpsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ops: list[Override] = Field(max_length=MAX_OPS)


class OverridesBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    overrides: list[Override] = Field(max_length=MAX_OPS)


def _client_ip(request: Request) -> str:
    """First X-Forwarded-For entry (Render sets it), else the socket peer. Rate limiting only."""
    first = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    if first and len(first) <= 45:
        return first
    return request.client.host if request.client else "unknown"


def _graph_json(graph: Graph) -> dict:
    return graph.model_dump(by_alias=True, mode="json", exclude_none=True)


def _frame(event: dict) -> str:
    return f"data: {json.dumps(event, separators=(',', ':'))}\n\n"  # ensure_ascii: never a raw newline


def _terminal_event(row: PaperRow | None) -> dict | None:
    """The single closing event for a paper whose run is over, from the store."""
    if row is None:
        return None
    if row.status == "done" and row.graph is not None:
        return {"type": "graph", "graph": _graph_json(row.graph)}
    if row.status == "failed":
        event = {"type": "error", "message": row.error_message or "The check failed"}
        if row.error_stage:
            event["stage"] = row.error_stage
        return event
    return None


def _validation_message(exc: RequestValidationError) -> str:
    errs = exc.errors()
    if not errs:
        return "That request isn't valid"
    e = errs[0]
    loc = ".".join(str(p) for p in e.get("loc", ()) if p != "body")
    msg = str(e.get("msg", "invalid"))
    return (f"{loc}: {msg}" if loc else msg)[:300]


def create_app(settings: Settings, store: Store | None = None, client: httpx.AsyncClient | None = None) -> FastAPI:
    store = store or Store(settings.database_url)
    own_client = client is None
    client = client or make_client()
    meter = SpendMeter(store, settings.daily_spend_cap_usd)
    claude = ClaudeClient(client, settings.anthropic_api_key, meter)
    bus = EventBus()
    runner = Runner(store, bus, client, claude, settings)
    upload_dir = Path(settings.upload_dir)

    tasks: set[asyncio.Task] = set()
    run_slots = asyncio.Semaphore(MAX_CONCURRENT_RUNS)
    create_lock = asyncio.Lock()
    paper_locks: dict[str, asyncio.Lock] = {}

    def paper_lock(paper_id: str) -> asyncio.Lock:
        return paper_locks.setdefault(paper_id, asyncio.Lock())

    # ---- retention -----------------------------------------------------------

    def cleanup() -> None:
        cutoff = datetime.now(timezone.utc) - timedelta(days=settings.retention_days)
        for pid in store.delete_older_than(cutoff):
            paper_locks.pop(pid, None)
            with suppress(OSError):
                (upload_dir / f"{pid}.pdf").unlink()

    async def cleanup_loop() -> None:
        while True:
            await asyncio.sleep(CLEANUP_INTERVAL)
            try:
                await asyncio.to_thread(cleanup)
            except Exception:  # noqa: BLE001 - one failed sweep must not stop the next
                log.exception("retention cleanup failed")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        n = await asyncio.to_thread(store.fail_unfinished, RESTART_MESSAGE)
        if n:
            log.info("marked %d unfinished papers failed after restart", n)
        await asyncio.to_thread(cleanup)
        sweeper = asyncio.create_task(cleanup_loop())
        try:
            yield
        finally:
            pending = [sweeper, *tasks]
            for t in pending:
                t.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            tasks.clear()
            if own_client:
                await client.aclose()

    app = FastAPI(title="Jenga pipeline", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.store, app.state.bus, app.state.tasks = store, bus, tasks
    app.add_middleware(_BodyLimit)
    app.add_middleware(
        CORSMiddleware, allow_origins=settings.allowed_origins, allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "OPTIONS"], allow_headers=["Content-Type"],
    )

    # ---- errors: every non-2xx body is {"detail": "<message>"} ------------------

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(_: Request, exc: StarletteHTTPException):
        return JSONResponse({"detail": str(exc.detail)}, status_code=exc.status_code, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def _invalid(_: Request, exc: RequestValidationError):
        return JSONResponse({"detail": _validation_message(exc)}, status_code=400)

    @app.exception_handler(BodyTooLarge)
    async def _big(_: Request, exc: BodyTooLarge):
        return _too_large()

    @app.exception_handler(Exception)
    async def _crash(request: Request, exc: Exception):
        log.error("unhandled %s on %s %s", type(exc).__name__, request.method, request.url.path, exc_info=exc)
        return JSONResponse({"detail": "Something went wrong"}, status_code=500)

    # ---- helpers -------------------------------------------------------------

    def load(paper_id: str) -> PaperRow:
        row = store.get_paper(paper_id) if ID_RE.match(paper_id) else None
        if row is None:
            raise HTTPException(404, NO_PAPER)
        return row

    def load_done(paper_id: str) -> PaperRow:
        row = load(paper_id)
        if row.status == "failed":
            raise HTTPException(409, row.error_message or "The check failed")
        if row.status != "done" or row.graph is None:
            raise HTTPException(409, STILL_CHECKING)
        return row

    def load_for_edit(paper_id: str) -> PaperRow:
        if paper_id == DEMO_ID:
            raise HTTPException(403, "The demo paper is read-only")
        return load_done(paper_id)

    def finish(graph: Graph) -> dict:
        graph.stability = {nid: r.score for nid, r in compute_stability(graph).items()}
        return _graph_json(graph)

    # ---- POST /papers --------------------------------------------------------

    async def read_input(request: Request) -> tuple[str, bytes | str]:
        ctype = request.headers.get("content-type", "").lower()
        file: UploadFile | None = None
        text = doi = None
        if ctype.startswith("multipart/form-data"):
            try:
                form = await request.form(max_files=2, max_fields=10)
            except (BodyTooLarge, HTTPException):
                raise
            except Exception:  # noqa: BLE001
                raise HTTPException(400, "Couldn't read that upload") from None
            try:
                f = form.get("file")
                file = f if isinstance(f, UploadFile) else None
                text, doi = form.get("text"), form.get("doi")
                given = sum(bool(v) for v in (file, text, doi))
                if given != 1:
                    raise HTTPException(400, EXACTLY_ONE)
                if file is not None:
                    data = await file.read(MAX_PDF_BYTES + 1)
                    return check_pdf(file, data)
            finally:
                await form.close()
        elif ctype.startswith("application/json"):
            try:
                body = json.loads(await request.body())
            except (ValueError, UnicodeDecodeError):
                raise HTTPException(400, "The request body isn't valid JSON") from None
            if not isinstance(body, dict):
                raise HTTPException(400, "Send a JSON object")
            text, doi = body.get("text"), body.get("doi")
            for v in (text, doi):
                if v is not None and not isinstance(v, str):
                    raise HTTPException(400, "text and doi must be strings")
            if sum(bool(v) for v in (text, doi)) != 1:
                raise HTTPException(400, EXACTLY_ONE)
        else:
            raise HTTPException(415, "Send a PDF file, pasted text, or a DOI")

        if text:
            if len(text) > MAX_TEXT_CHARS:
                raise HTTPException(413, "That text is too long")
            return "text", text
        assert isinstance(doi, str)
        if len(doi) > MAX_DOI_CHARS or normalise_doi(doi) is None:
            raise HTTPException(400, "That doesn't look like a DOI")
        raise HTTPException(501, "DOI input isn't available yet")  # Task 10

    def check_pdf(file: UploadFile, data: bytes) -> tuple[str, bytes]:
        if len(data) > MAX_PDF_BYTES:
            raise HTTPException(413, "That file is over the 20 MB limit")
        if (file.content_type or "").lower() != "application/pdf" or not data.startswith(b"%PDF-"):
            raise HTTPException(415, "Only PDF files are accepted")
        return "pdf", data

    def write_file(path: Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    async def run_paper(paper_id: str, source: bytes | str, kind: str, model: str) -> None:
        try:
            async with run_slots:
                await runner.run(paper_id, source, kind, model)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - the runner records its own failures
            log.exception("run task crashed for %s", paper_id)

    @app.post("/papers")
    async def create_paper(request: Request):
        if not settings.anthropic_api_key:
            raise HTTPException(503, "Checking isn't available right now")
        if meter.cap_reached():
            raise HTTPException(503, SPEND_FULL)
        kind, source = await read_input(request)
        model = settings.grade_model_public
        ip = _client_ip(request)
        async with create_lock:  # check + create must be atomic for the limit to hold in a burst
            since = datetime.now(timezone.utc) - RATE_WINDOW
            if store.count_recent_papers(ip, since) >= RATE_LIMIT:
                raise HTTPException(429, RATE_LIMITED)
            pid = store.new_paper_id()
            path = None
            if kind == "pdf":
                assert isinstance(source, bytes)
                path = upload_dir / f"{pid}.pdf"
                await asyncio.to_thread(write_file, path, source)
                ref = str(path)
            else:
                assert isinstance(source, str)
                ref = f"text:{len(source)}:{hashlib.sha256(source.encode()).hexdigest()[:16]}"
            try:
                store.create_paper(kind, ref, ip, model, paper_id=pid)
            except BaseException:
                if path is not None:
                    with suppress(OSError):
                        path.unlink()
                raise
        task = asyncio.create_task(run_paper(pid, source, kind, model))
        tasks.add(task)
        task.add_done_callback(tasks.discard)
        return {"id": pid}

    # ---- reads -----------------------------------------------------------------

    @app.get("/papers/{paper_id}/graph")
    async def get_graph(paper_id: str):
        return JSONResponse(_graph_json(load_done(paper_id).graph))

    @app.get("/papers/{paper_id}/events")
    async def get_events(paper_id: str, request: Request):
        load(paper_id)

        async def stream() -> AsyncIterator[str]:
            terminal = _terminal_event(store.get_paper(paper_id))
            if terminal:
                yield _frame(terminal)
                return
            events = bus.subscribe(paper_id)

            async def advance():
                try:
                    return await events.__anext__()
                except StopAsyncIteration:
                    return None

            pending: asyncio.Future | None = None
            try:
                while True:
                    if pending is None:
                        pending = asyncio.ensure_future(advance())
                    finished, _ = await asyncio.wait({pending}, timeout=PING_INTERVAL)
                    if not finished:
                        if await request.is_disconnected():
                            return
                        # the run may have ended without this subscriber seeing it
                        terminal = _terminal_event(store.get_paper(paper_id))
                        if terminal:
                            yield _frame(terminal)
                            return
                        yield PING
                        continue
                    event, pending = pending.result(), None
                    if event is None:  # the bus closed the log: fall back to the store
                        terminal = _terminal_event(store.get_paper(paper_id))
                        if terminal:
                            yield _frame(terminal)
                        return
                    yield _frame(event)
                    if event.get("type") in TERMINAL or await request.is_disconnected():
                        return
            finally:
                if pending is not None:
                    pending.cancel()
                    with suppress(asyncio.CancelledError):
                        await pending
                await events.aclose()

        return StreamingResponse(
            stream(), media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/papers/{paper_id}/report")
    async def get_report(paper_id: str, format: str | None = Query(default=None)):
        row = load_done(paper_id)
        if format == "md":
            return Response(
                render_markdown(row.graph), media_type="text/markdown; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="jenga-report-{paper_id}.md"'},
            )
        if format == "pdf":
            raise HTTPException(501, "PDF export isn't available yet")
        raise HTTPException(400, "format must be md or pdf")

    # ---- mutations ---------------------------------------------------------------

    @app.post("/papers/{paper_id}/pull")
    async def pull(paper_id: str, body: PullBody):
        async with paper_lock(paper_id):
            row = load_for_edit(paper_id)
            graph = row.graph.model_copy(deep=True)
            if body.node not in {n.id for n in graph.nodes}:
                raise HTTPException(400, "That block isn't in this paper")
            rest = [p for p in graph.pulled if p != body.node]
            graph.pulled = [*rest, body.node] if body.pulled else rest
            out = finish(graph)
            store.save_graph(paper_id, graph)
        return JSONResponse(out)

    async def replace_overrides(paper_id: str, build) -> JSONResponse:
        async with paper_lock(paper_id):
            row = load_for_edit(paper_id)
            graph = row.graph.model_copy(deep=True)
            graph.overrides = build(graph.overrides)
            try:
                apply_overrides(graph)
                out = finish(graph)
            except (OverrideError, GraphError) as e:
                raise HTTPException(400, str(e)[:500]) from None
            store.save_graph(paper_id, graph)
        return JSONResponse(out)

    @app.post("/papers/{paper_id}/override")
    async def add_overrides(paper_id: str, body: OpsBody):
        return await replace_overrides(paper_id, lambda current: [*current, *body.ops])

    @app.put("/papers/{paper_id}/overrides")
    async def put_overrides(paper_id: str, body: OverridesBody):
        return await replace_overrides(paper_id, lambda _: list(body.overrides))

    @app.get("/healthz")
    async def healthz():
        return {"ok": True}

    return app
