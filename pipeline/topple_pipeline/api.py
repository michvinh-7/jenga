"""HTTP API: the endpoints the web app talks to (contract/events.md)."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import ipaddress
import json
import logging
import re
import time
import weakref
from dataclasses import replace
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response, StreamingResponse
from topple_core.overrides import OverrideError, apply_overrides
from topple_core.report import render_markdown
from topple_core.schema import Graph, GraphError, Override
from topple_core.stability import compute_stability
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictStr
from starlette.datastructures import Headers, UploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException

from topple_pipeline.byok import CORS_HEADERS, H_ADMIN, RunConfig, read_run_config
from topple_pipeline.claims import MAX_INPUT_CHARS, ClaimsChecker, ClaimsError
from topple_pipeline.claude import ClaudeClient, ClaudeError, SpendMeter, run_scope
from topple_pipeline.config import Settings, set_contact_override
from topple_pipeline.gemini import GeminiClient
from topple_pipeline.doi_input import FETCH_FAILED, DoiInputError, fetch_open_pdf
from topple_pipeline.http import make_client
from topple_pipeline.resolve import CACHE_TTL, normalise_doi
from topple_pipeline.runner import EventBus, Runner
from topple_pipeline.library import matches, summarize
from topple_pipeline.store import DEMO_ID, PaperRow, Store

log = logging.getLogger(__name__)

PING_INTERVAL = 15.0
CLEANUP_INTERVAL = 6 * 3600
REGISTRY_CACHE_TTL = CACHE_TTL  # resolve and notices cache rows are only trusted this long
MAX_PDF_BYTES = 20 * 1024 * 1024
MAX_UPLOAD_BODY = MAX_PDF_BYTES + 64 * 1024  # multipart framing around the file
MAX_JSON_BODY = 1024 * 1024
MAX_TEXT_CHARS = 200_000
MAX_DOI_CHARS = 300
MAX_OPS = 500
MAX_PENDING_RUNS = 20
PDF_CONTENT_TYPES = {"application/pdf", "application/x-pdf", "application/octet-stream", ""}
RATE_LIMIT = 3
RATE_WINDOW = timedelta(hours=1)
MAX_CONCURRENT_RUNS = 3
GENERIC_ERROR = "Something went wrong while checking this paper"
RESTART_MESSAGE = "The check was interrupted by a restart"
ADMIN_MISSES = 10  # wrong admin tokens per IP per hour before it stops answering
LIBRARY_OPEN_LIMIT = 30  # library papers opened per IP per hour (copies cost nothing but rows)
CLAIMS_RATE_LIMIT = 30  # short-text checks per IP per hour (Topple Live); separate from papers
CLAIMS_CONCURRENCY = 3
CLAIMS_RUN_BUDGET_USD = 0.50
CLAIMS_TIMEOUT_S = 120.0

ID_RE = re.compile(r"(?:p_[A-Za-z0-9_-]{12}|demo)")
TERMINAL = ("graph", "error")
PING = ": ping\n\n"

EXACTLY_ONE = "Send exactly one of: a PDF file, pasted text, or a DOI"
STILL_CHECKING = "Still checking"
NO_PAPER = "Paper not found"
SPEND_FULL = "Daily checking budget reached — try again tomorrow, or explore the demo paper"
BUSY = "We're busy right now — try again in a few minutes"
UPLOAD_UNREADABLE = "The upload could not be read"
TOO_MANY_OVERRIDES = "Too many changes on this paper"
JSON_INVALID = "That request wasn't valid JSON"
RATE_LIMITED = f"You've checked {RATE_LIMIT} papers this hour — try again later"


class BodyTooLarge(HTTPException):
    """Raised from the receive wrapper; being an HTTPException it survives FastAPI's body parsing as a 413."""

    def __init__(self):
        super().__init__(413, "That request is too large")


class _CatchAll:
    """Turns an unhandled error into a generic 500 inside the CORS layer, so the browser can read it."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        started = False

        async def tracking_send(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, receive, tracking_send)
        except Exception as exc:  # noqa: BLE001
            log.error("unhandled %s on %s %s", type(exc).__name__, scope["method"], scope["path"], exc_info=exc)
            if started:
                raise
            await JSONResponse({"detail": "Something went wrong"}, status_code=500)(scope, receive, send)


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


def _client_ip(request: Request, hops: int) -> str:
    """The X-Forwarded-For entry `hops` from the right (what our own proxy appended), else the socket peer.

    hops=0 ignores the header. Rate limiting only."""
    peer = request.client.host if request.client else "unknown"
    if hops <= 0:
        return peer
    parts = [p.strip() for p in ",".join(request.headers.getlist("x-forwarded-for")).split(",")]
    if len(parts) < hops:
        return peer
    try:
        return str(ipaddress.ip_address(parts[-hops]))
    except ValueError:
        return peer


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
    if e.get("type") == "json_invalid":
        return JSON_INVALID
    loc = ".".join(str(p) for p in e.get("loc", ()) if p != "body")
    msg = str(e.get("msg", "invalid"))
    return (f"{loc}: {msg}" if loc else msg)[:300]


def create_app(settings: Settings, store: Store | None = None, client: httpx.AsyncClient | None = None,
               pdf_client: httpx.AsyncClient | None = None) -> FastAPI:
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
    paper_locks: weakref.WeakValueDictionary[str, asyncio.Lock] = weakref.WeakValueDictionary()

    def paper_lock(paper_id: str) -> asyncio.Lock:
        """Only called for ids that exist; the entry vanishes once nobody holds the lock."""
        lock = paper_locks.get(paper_id)
        if lock is None:
            lock = paper_locks[paper_id] = asyncio.Lock()
        return lock

    # ---- retention -----------------------------------------------------------

    def cleanup() -> None:
        # Registry lookups and notice checks are only trusted for 24 h anyway; grades do not expire.
        store.delete_cache_older_than(("resolve", "notices"), datetime.now(timezone.utc) - REGISTRY_CACHE_TTL)
        cutoff = datetime.now(timezone.utc) - timedelta(days=settings.retention_days)
        for pid in store.delete_older_than(cutoff):
            paper_locks.pop(pid, None)
            with suppress(OSError):
                (upload_dir / f"{pid}.pdf").unlink()
        # files no row references (a crash between the write and the insert, or a manual delete)
        if not upload_dir.is_dir():
            return
        limit = cutoff.timestamp()
        for f in upload_dir.glob("*.pdf"):
            try:
                if (f.is_symlink() or not f.is_file() or not ID_RE.fullmatch(f.stem) or f.stem == DEMO_ID
                        or f.stat().st_mtime >= limit or store.get_paper(f.stem) is not None):
                    continue
                f.unlink()
            except OSError:
                continue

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

    app = FastAPI(title="Topple pipeline", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.store, app.state.bus, app.state.tasks = store, bus, tasks
    app.state.paper_locks = paper_locks
    app.add_middleware(_BodyLimit)
    app.add_middleware(_CatchAll)  # inside CORS, so even a 500 carries the CORS headers
    app.add_middleware(
        CORSMiddleware, allow_origins=settings.allowed_origins, allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "OPTIONS"], allow_headers=["Content-Type", *CORS_HEADERS],
    )

    # ---- errors: every non-2xx body is {"detail": "<message>"} ------------------

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(_: Request, exc: StarletteHTTPException):
        return JSONResponse({"detail": str(exc.detail)}, status_code=exc.status_code, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def _invalid(_: Request, exc: RequestValidationError):
        return JSONResponse({"detail": _validation_message(exc)}, status_code=400)

    # ---- helpers -------------------------------------------------------------

    def load(paper_id: str) -> PaperRow:
        row = store.get_paper(paper_id) if ID_RE.fullmatch(paper_id) else None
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
                if any(v is not None and not isinstance(v, str) for v in (text, doi)):
                    raise HTTPException(400, "text and doi must be plain text")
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
                raise HTTPException(400, JSON_INVALID) from None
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
        norm = normalise_doi(doi) if len(doi) <= MAX_DOI_CHARS else None
        if norm is None:
            raise HTTPException(400, "That doesn't look like a DOI")
        return "doi", norm

    def check_pdf(file: UploadFile, data: bytes) -> tuple[str, bytes]:
        if len(data) > MAX_PDF_BYTES:
            raise HTTPException(413, "That file is over the 20 MB limit")
        ctype = (file.content_type or "").split(";")[0].strip().lower()
        if ctype not in PDF_CONTENT_TYPES or not data.startswith(b"%PDF-"):
            raise HTTPException(415, "Only PDF files are accepted")
        return "pdf", data

    def write_file(path: Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def give_up(paper_id: str, message: str, stage: str | None = None) -> None:
        """Fail a paper outside the runner. No stage: the run never started."""
        try:
            store.fail(paper_id, stage, message)  # type: ignore[arg-type]
        except Exception as exc:  # noqa: BLE001 - viewers must still hear about it
            log.error("could not record failure for %s: %s", paper_id, type(exc).__name__)
        event: dict = {"type": "error", "message": message}
        if stage:
            event["stage"] = stage
        bus.publish(paper_id, event)

    def own_runner(cfg: RunConfig) -> Runner:
        """A runner on the visitor's own key. Their spend never counts against the public daily cap, and
        their limits only ever tighten or stay within the server's (see byok.read_run_config)."""
        set_contact_override(cfg.contact)  # this run's task only: a task copies its own context
        own_meter = SpendMeter(store, settings.daily_spend_cap_usd, to_store=False)
        llm = (GeminiClient if cfg.provider == "gemini" else ClaudeClient)(client, cfg.api_key, own_meter)
        own = replace(
            settings,
            extract_model=cfg.extract_model or settings.extract_model,
            run_budget_usd=cfg.run_budget_usd if cfg.run_budget_usd is not None else settings.run_budget_usd,
            max_graded_links=min(cfg.max_graded_links, settings.max_graded_links) if cfg.max_graded_links else settings.max_graded_links,
        )
        return Runner(store, bus, client, llm, own)

    async def run_paper(paper_id: str, source: bytes | str | Path, kind: str, model: str, cfg: RunConfig | None = None) -> None:
        try:
            async with run_slots:
                # the budget may have run out while this paper waited
                if cfg is None and await asyncio.to_thread(meter.cap_reached):
                    give_up(paper_id, SPEND_FULL)
                    return
                if isinstance(source, Path):  # kept on disk, not in memory, while queued
                    try:
                        source = await asyncio.to_thread(source.read_bytes)
                    except OSError:
                        give_up(paper_id, UPLOAD_UNREADABLE)
                        return
                if kind == "doi":
                    assert isinstance(source, str)
                    bus.publish(paper_id, {"type": "stage", "stage": "parse", "status": "start"})
                    try:
                        source = await fetch_open_pdf(client, source, pdf_client=pdf_client)
                    except DoiInputError as e:
                        give_up(paper_id, str(e), "parse")
                        return
                    except Exception as e:  # noqa: BLE001 - never leave the paper queued
                        log.error("DOI fetch crashed for %s: %s", paper_id, type(e).__name__)
                        give_up(paper_id, FETCH_FAILED, "parse")
                        return
                    try:  # the file is only kept for retention; the run uses the bytes in memory
                        await asyncio.to_thread(write_file, upload_dir / f"{paper_id}.pdf", source)
                    except OSError as e:
                        log.error("could not save the fetched PDF for %s: %s", paper_id, type(e).__name__)
                await (runner if cfg is None else own_runner(cfg)).run(paper_id, source, kind, model)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - the runner records its own failures
            log.exception("run task crashed for %s", paper_id)
            try:
                changed = store.fail_if_unfinished(paper_id, None, GENERIC_ERROR)
            except Exception as e:  # noqa: BLE001 - viewers must still hear about it
                log.error("could not record failure for %s: %s", paper_id, type(e).__name__)
                changed = True
            if changed:  # a crash outside the runner must not leave viewers waiting forever
                bus.publish(paper_id, {"type": "error", "message": GENERIC_ERROR})

    @app.post("/papers")
    async def create_paper(request: Request):
        cfg = read_run_config(request, settings)
        if cfg is None and not settings.anthropic_api_key:
            raise HTTPException(503, "Checking isn't available right now")
        if cfg is None and await asyncio.to_thread(meter.cap_reached):
            raise HTTPException(503, SPEND_FULL)
        if len(tasks) >= MAX_PENDING_RUNS:
            raise HTTPException(503, BUSY)
        kind, source = await read_input(request)
        model = (cfg.grade_model if cfg and cfg.grade_model else settings.grade_model_public)
        ip = _client_ip(request, settings.trusted_proxy_hops)
        async with create_lock:  # check + create must be atomic for the limit to hold in a burst
            if len(tasks) >= MAX_PENDING_RUNS:  # re-check: a burst passes the early check together
                raise HTTPException(503, BUSY)
            since = datetime.now(timezone.utc) - RATE_WINDOW
            if store.count_recent_papers(ip, since) >= RATE_LIMIT:
                raise HTTPException(429, RATE_LIMITED)
            pid = store.new_paper_id()
            path: Path | None = None
            if kind == "pdf":
                assert isinstance(source, bytes)
                path = upload_dir / f"{pid}.pdf"
                await asyncio.to_thread(write_file, path, source)
                ref = str(path)
            elif kind == "doi":
                assert isinstance(source, str)
                ref = source  # the normalised DOI: the runner reads paper.doi from here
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
            task = asyncio.create_task(run_paper(pid, path if path is not None else source, kind, model, cfg))
            tasks.add(task)
            task.add_done_callback(tasks.discard)
        return {"id": pid}

    # ---- Topple Live: claim-level checks of short text --------------------------
    claim_hits: dict[str, list[float]] = {}
    claim_slots = asyncio.Semaphore(CLAIMS_CONCURRENCY)

    @app.post("/claims/check")
    async def check_claims(request: Request):
        """Check the claims in a short piece of text and return one mini tower per claim.

        Synchronous (no event stream): a paragraph takes seconds, not minutes. Nothing is stored
        except the shared registry and grade caches."""
        cfg = read_run_config(request, settings)
        if cfg is None and not settings.anthropic_api_key:
            raise HTTPException(503, "Checking isn't available right now")
        if cfg is None and await asyncio.to_thread(meter.cap_reached):
            raise HTTPException(503, SPEND_FULL)
        ctype = request.headers.get("content-type", "").split(";")[0].strip().lower()
        if ctype != "application/json":
            raise HTTPException(415, "Send JSON: {\"text\": \"...\"}")
        try:
            body = json.loads(await request.body())
        except (ValueError, UnicodeDecodeError):
            raise HTTPException(400, JSON_INVALID) from None
        text = body.get("text") if isinstance(body, dict) else None
        if not isinstance(text, str) or not text.strip():
            raise HTTPException(400, "Send the text to check")
        if len(text) > MAX_INPUT_CHARS:
            raise HTTPException(413, f"Check at most {MAX_INPUT_CHARS} characters at a time")
        ip = _client_ip(request, settings.trusted_proxy_hops)
        now = time.monotonic()
        hits = [t for t in claim_hits.get(ip, []) if now - t < 3600]
        if len(hits) >= CLAIMS_RATE_LIMIT:
            raise HTTPException(429, f"You've run {CLAIMS_RATE_LIMIT} claim checks this hour — try again later")
        claim_hits[ip] = [*hits, now]
        if len(claim_hits) > 5000:  # bounded: drop the oldest visitors
            for k in sorted(claim_hits, key=lambda k: claim_hits[k][-1])[:1000]:
                claim_hits.pop(k, None)

        if cfg is None:
            llm, extract_model, grade_model = claude, settings.extract_model, settings.grade_model_public
            budget = CLAIMS_RUN_BUDGET_USD
        else:
            set_contact_override(cfg.contact)
            own_meter = SpendMeter(store, settings.daily_spend_cap_usd, to_store=False)
            llm = (GeminiClient if cfg.provider == "gemini" else ClaudeClient)(client, cfg.api_key, own_meter)
            extract_model = cfg.extract_model or settings.extract_model
            grade_model = cfg.grade_model or settings.grade_model_public
            budget = cfg.run_budget_usd if cfg.run_budget_usd is not None else CLAIMS_RUN_BUDGET_USD
        checker = ClaimsChecker(store, client, llm, extract_model, grade_model, budget)
        if claim_slots.locked():
            raise HTTPException(503, BUSY)
        async with claim_slots:
            with run_scope():
                started = time.monotonic()
                try:
                    result = await asyncio.wait_for(checker.check(text), CLAIMS_TIMEOUT_S)
                except ClaimsError as e:
                    raise HTTPException(502, str(e)) from None
                except TimeoutError:
                    raise HTTPException(504, "Checking took too long — try a shorter passage") from None
                # What this one check took: for the live_eval script and the panel's footer.
                result["usage"] = {"seconds": round(time.monotonic() - started, 2),
                                   "cost_usd": round(llm.meter.run_spent(), 4)}
                return result

    # ---- library: finished DOI papers anyone can search and open -----------------

    open_hits: dict[str, list[float]] = {}
    admin_misses: dict[str, list[float]] = {}

    def is_admin(request: Request) -> bool:
        """True for the owner's token. No header = a visitor. A header that is wrong (or sent to a server with
        no usable token) is a 403, so the Settings page can say so; wrong guesses are rate limited per IP."""
        given = request.headers.get(H_ADMIN)
        if not given:
            return False
        ip = _client_ip(request, settings.trusted_proxy_hops)
        now = time.monotonic()
        misses = [t for t in admin_misses.get(ip, []) if now - t < 3600]
        if len(misses) >= ADMIN_MISSES:
            raise HTTPException(429, "Too many wrong admin tokens — try again later")
        want = settings.admin_token or ""
        if len(want) >= 16 and hmac.compare_digest(given.encode(), want.encode()):
            return True
        admin_misses[ip] = [*misses, now]
        if len(admin_misses) > 5000:
            for k in sorted(admin_misses, key=lambda k: admin_misses[k][-1])[:1000]:
                admin_misses.pop(k, None)
        raise HTTPException(403, "That admin token isn't right")

    @app.get("/library")
    async def library(request: Request, q: str = Query(default="", max_length=200),
                      limit: int = Query(default=50, ge=1, le=100)):
        admin = is_admin(request)
        rows = await asyncio.to_thread(store.list_library, 300, admin)
        out = []
        for r in rows:
            s = summarize(r.id, r.graph, r.created_at.replace(tzinfo=timezone.utc).isoformat(), r.source_kind)
            if matches(s, q):
                out.append(s)
                if len(out) >= limit:
                    break
        return out

    @app.post("/library/{paper_id}/open")
    async def open_library_paper(paper_id: str, request: Request):
        """Give the visitor their own copy of a library paper, so pulls and overrides never touch the shared one."""
        admin = is_admin(request)
        row = await asyncio.to_thread(store.library_paper, paper_id, admin) if ID_RE.fullmatch(paper_id) else None
        if row is None:
            raise HTTPException(404, NO_PAPER)
        if paper_id == DEMO_ID:  # already read-only for everyone
            return {"id": DEMO_ID}
        ip = _client_ip(request, settings.trusted_proxy_hops)
        now = time.monotonic()
        hits = [t for t in open_hits.get(ip, []) if now - t < 3600]
        if len(hits) >= LIBRARY_OPEN_LIMIT:
            raise HTTPException(429, f"You've opened {LIBRARY_OPEN_LIMIT} papers this hour — try again later")
        open_hits[ip] = [*hits, now]
        if len(open_hits) > 5000:
            for k in sorted(open_hits, key=lambda k: open_hits[k][-1])[:1000]:
                open_hits.pop(k, None)
        new_id = store.new_paper_id()
        graph = row.graph.model_copy(deep=True)
        graph.overrides, graph.pulled = [], []
        graph.paper = {**graph.paper, "id": new_id}
        # No client_ip: a copy must not use up the visitor's allowance of new papers.
        store.create_paper("copy", paper_id, None, row.grade_model or "", paper_id=new_id)
        store.save_graph(new_id, graph)
        store.set_status(new_id, "done")
        graph.stability = {nid: r.score for nid, r in compute_stability(graph).items()}
        store.save_graph(new_id, graph)
        return {"id": new_id}

    # ---- reads -----------------------------------------------------------------

    @app.get("/papers/{paper_id}/graph")
    async def get_graph(paper_id: str):
        return JSONResponse(_graph_json(load_done(paper_id).graph))

    @app.get("/papers/{paper_id}/events")
    async def get_events(paper_id: str, request: Request):
        await asyncio.to_thread(load, paper_id)  # store reads stay off the event loop

        async def stream() -> AsyncIterator[str]:
            terminal = _terminal_event(await asyncio.to_thread(store.get_paper, paper_id))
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
                        terminal = _terminal_event(await asyncio.to_thread(store.get_paper, paper_id))
                        if terminal:
                            yield _frame(terminal)
                            return
                        yield PING
                        continue
                    event, pending = pending.result(), None
                    if event is None:  # the bus closed the log: fall back to the store
                        terminal = _terminal_event(await asyncio.to_thread(store.get_paper, paper_id))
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
                headers={"Content-Disposition": f'attachment; filename="topple-report-{paper_id}.md"'},
            )
        if format == "pdf":
            raise HTTPException(501, "PDF export isn't available yet")
        raise HTTPException(400, "format must be md or pdf")

    # ---- mutations ---------------------------------------------------------------

    @app.post("/papers/{paper_id}/pull")
    async def pull(paper_id: str, body: PullBody):
        load_for_edit(paper_id)  # 404/403/409 before a lock entry can exist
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
        load_for_edit(paper_id)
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
        def append(current: list[Override]) -> list[Override]:
            if len(current) + len(body.ops) > MAX_OPS:
                raise HTTPException(400, TOO_MANY_OVERRIDES)
            return [*current, *body.ops]

        return await replace_overrides(paper_id, append)

    @app.put("/papers/{paper_id}/overrides")
    async def put_overrides(paper_id: str, body: OverridesBody):
        return await replace_overrides(paper_id, lambda _: list(body.overrides))

    test_hits: dict[str, list[float]] = {}

    @app.post("/settings/test")
    async def test_settings(request: Request):
        """Check a visitor's key and model with one tiny call. Their spend, not metered against the public cap."""
        cfg = read_run_config(request, settings)
        if cfg is None:
            raise HTTPException(400, "Add an API key to test")
        ip = _client_ip(request, settings.trusted_proxy_hops)
        now = time.monotonic()
        hits = [t for t in test_hits.get(ip, []) if now - t < 3600]
        if len(hits) >= 20:
            raise HTTPException(429, "Too many tests; try again later")
        test_hits[ip] = [*hits, now]
        if len(test_hits) > 5000:  # bounded: drop the oldest visitors
            for k in sorted(test_hits, key=lambda k: test_hits[k][-1])[:1000]:
                test_hits.pop(k, None)
        model = cfg.grade_model or settings.grade_model_public
        own_meter = SpendMeter(store, settings.daily_spend_cap_usd, to_store=False)
        llm = (GeminiClient if cfg.provider == "gemini" else ClaudeClient)(client, cfg.api_key, own_meter)
        tool = {"name": "ping", "description": "Reply with ok.", "input_schema": {
            "type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"], "additionalProperties": False}}
        try:
            await llm.call_tool(model, "Connectivity check.", "Call ping with ok true.", tool, 64, timeout=30.0)
        except ClaudeError as e:
            return {"ok": False, "provider": cfg.provider, "model": model, "message": str(e)}
        return {"ok": True, "provider": cfg.provider, "model": model}

    @app.get("/healthz")
    async def healthz():
        return {"ok": True}

    return app
