"""Stage runner and event bus: runs every stage for one paper and streams events."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable

import httpx
from topple_core.constants import HEALTH
from topple_core.schema import Edge, Graph, Node, validate_graph
from topple_core.stability import compute_stability

from topple_pipeline.claude import ClaudeClient, run_scope
from topple_pipeline.config import Settings, get_settings
from topple_pipeline.extract import ExtractError, GraphParts, RefInput, extract_structure, to_graph_parts
from topple_pipeline.grade import (
    NOT_GRADED_DAILY, NOT_GRADED_LINKS, NOT_GRADED_RUN, GradeResult, grade_edge, to_edge,
)
from topple_pipeline.hidden import scan_hidden_text
from topple_pipeline.notices import NoticeResult, check_notices, citation_node
from topple_pipeline.parse import ParseError, ParsedDoc, parse_pdf_safe, parse_text
from topple_pipeline.resolve import Resolved, add_abstracts, resolve_reference
from topple_pipeline.store import Store

log = logging.getLogger(__name__)

RESOLVE_CONCURRENCY = 8
CHECK_CONCURRENCY = 3
GRADE_CONCURRENCY = 5
GENERIC_ERROR = "Something went wrong while checking this paper"
INTERRUPTED = "The check was interrupted"
LOG_TTL_SECONDS = 600.0
TERMINAL = ("graph", "error")


class EventBus:
    """In-memory per-paper event log with replay for late subscribers."""

    def __init__(self, ttl: float = LOG_TTL_SECONDS):
        self._ttl = ttl
        self._logs: dict[str, list[dict]] = {}
        self._subs: dict[str, list[asyncio.Queue]] = {}
        self._timers: dict[str, asyncio.TimerHandle] = {}

    def has_log(self, paper_id: str) -> bool:
        """False means no log yet OR already closed: a just-queued paper has no log,
        so callers must consult the store to tell the cases apart."""
        return paper_id in self._logs

    def publish(self, paper_id: str, event: dict) -> None:
        log_ = self._logs.get(paper_id)
        if log_ and log_[-1].get("type") in TERMINAL:
            log.warning("ignoring %r event published after the terminal event of %s", event.get("type"), paper_id)
            return
        self._logs.setdefault(paper_id, []).append(event)
        for q in list(self._subs.get(paper_id, ())):
            q.put_nowait(event)
        if event.get("type") in TERMINAL:
            old = self._timers.pop(paper_id, None)
            if old:
                old.cancel()
            try:
                self._timers[paper_id] = asyncio.get_running_loop().call_later(self._ttl, self.close, paper_id)
            except RuntimeError:  # no running loop: the caller must close() itself
                pass

    def close(self, paper_id: str) -> None:
        self._logs.pop(paper_id, None)
        timer = self._timers.pop(paper_id, None)
        if timer:
            timer.cancel()
        for q in self._subs.pop(paper_id, []):
            q.put_nowait(None)  # end any subscriber still waiting

    async def subscribe(self, paper_id: str) -> AsyncIterator[dict]:
        snapshot = list(self._logs.get(paper_id, ()))
        q: asyncio.Queue = asyncio.Queue()
        if not (snapshot and snapshot[-1].get("type") in TERMINAL):
            self._subs.setdefault(paper_id, []).append(q)  # no await since the snapshot
        try:
            for event in snapshot:
                yield event
                if event.get("type") in TERMINAL:
                    return
            while True:
                event = await q.get()
                if event is None:
                    return
                yield event
                if event.get("type") in TERMINAL:
                    return
        finally:
            subs = self._subs.get(paper_id)
            if subs and q in subs:
                subs.remove(q)
                if not subs:
                    del self._subs[paper_id]


def _node_event(n: Node) -> dict:
    return {"type": "node", "node": n.model_dump(mode="json", exclude_none=True)}


def _edge_event(e: Edge) -> dict:
    return {"type": "edge", "edge": e.model_dump(by_alias=True, mode="json", exclude_none=True)}


def _unresolved(ref: RefInput) -> Resolved:
    return Resolved(ref_id=ref.id, found="unresolved", doi=None, title=None, year=None,
                    abstract=None, label=ref.raw[:40], reason="Lookup failed", lookup={"reference": ref.raw[:600]})


async def _bounded(limit: int, items: list, work: Callable[[int, object], Awaitable[None]]) -> None:
    sem = asyncio.Semaphore(limit)

    async def one(i: int, item: object) -> None:
        async with sem:
            await work(i, item)

    async with asyncio.TaskGroup() as tg:  # an escaped error cancels the siblings
        for i, it in enumerate(items):
            tg.create_task(one(i, it))


class Runner:
    def __init__(self, store: Store, bus: EventBus, client: httpx.AsyncClient, claude: ClaudeClient,
                 settings: Settings | None = None):
        self.store = store
        self.bus = bus
        self.client = client
        self.claude = claude
        self.settings = settings or get_settings()

    async def run(self, paper_id: str, source: bytes | str, source_kind: str, grade_model: str) -> None:
        with run_scope():  # this run's own spend, for RUN_BUDGET_USD; concurrent runs never share it
            await self._run(paper_id, source, source_kind, grade_model)

    async def _run(self, paper_id: str, source: bytes | str, source_kind: str, grade_model: str) -> None:
        def pub(event: dict) -> None:
            self.bus.publish(paper_id, event)

        stage = "parse"

        def begin(name: str) -> None:
            nonlocal stage
            stage = name
            if name == "parse" and source_kind == "doi":
                return  # the API announced it before fetching the PDF
            pub({"type": "stage", "stage": name, "status": "start"})

        def end(name: str) -> None:
            pub({"type": "stage", "stage": name, "status": "done"})

        try:
            self.store.set_status(paper_id, "running")

            begin("parse")
            if isinstance(source, bytes):  # never parsed in this process: see parse_pdf_safe
                doc = await parse_pdf_safe(source, memory_mb=self.settings.parse_memory_mb,
                                           timeout_s=self.settings.parse_timeout_s)
            else:
                doc = parse_text(source)
            integrity = doc.integrity if doc.integrity is not None else await asyncio.to_thread(scan_hidden_text, doc)
            end("parse")

            begin("extract")
            structure = await extract_structure(self.claude, self.settings.extract_model, doc)
            parts = to_graph_parts(structure, max_links=self.settings.max_links)
            for n in (*parts.claims, *parts.conclusions):
                pub(_node_event(n))
            for e in parts.claim_edges:
                pub(_edge_event(e))
            end("extract")

            begin("resolve")
            resolved = await self._resolve(parts, pub)
            end("resolve")

            begin("check")
            cit_nodes = await self._check(resolved, pub)
            end("check")

            begin("grade")
            cite_edges = await self._grade(parts, resolved, grade_model, pub)
            end("grade")

            begin("score")
            graph = self._score(paper_id, doc, parts, integrity, cit_nodes, cite_edges, source_kind, grade_model)
            self.store.save_graph(paper_id, graph)
            self.store.set_status(paper_id, "done")
            end("score")
            pub({"type": "graph", "graph": graph.model_dump(by_alias=True, mode="json", exclude_none=True)})
        except asyncio.CancelledError:
            self._record_failure(paper_id, stage, INTERRUPTED)
            self.bus.close(paper_id)  # no wire event; ends live subscribers and frees the log
            raise
        except ParseError as e:
            self._fail(paper_id, "parse", str(e))
        except ExtractError as e:
            self._fail(paper_id, "extract", str(e))
        except Exception as e:  # noqa: BLE001 - the user gets a generic message
            # Type and stage only: an exception's message (e.g. a pydantic validation error) can
            # embed paper text, so neither it nor the traceback is logged.
            log.error("pipeline failed for %s in stage %s: %s", paper_id, stage, type(e).__name__)
            self._fail(paper_id, stage, GENERIC_ERROR)

    # ---- failure handling ---------------------------------------------------

    def _record_failure(self, paper_id: str, stage: str, message: str) -> None:
        try:
            self.store.fail(paper_id, stage, message)
        except Exception:  # noqa: BLE001
            log.exception("could not record failure for %s", paper_id)

    def _fail(self, paper_id: str, stage: str, message: str) -> None:
        self._record_failure(paper_id, stage, message)
        self.bus.publish(paper_id, {"type": "error", "stage": stage, "message": message})

    # ---- stages -------------------------------------------------------------

    async def _resolve(self, parts: GraphParts, pub: Callable[[dict], None]) -> list[Resolved]:
        resolved = [_unresolved(r) for r in parts.refs]

        async def work(i: int, ref: object) -> None:
            assert isinstance(ref, RefInput)
            try:
                resolved[i] = await resolve_reference(self.client, self.store, ref)
            except Exception as e:  # noqa: BLE001 - one bad reference must not stop the run
                log.warning("resolve failed for %s: %s", ref.id, type(e).__name__)
            pub(_node_event(citation_node(resolved[i], None)))

        await _bounded(RESOLVE_CONCURRENCY, list(parts.refs), work)
        await add_abstracts(self.client, resolved)
        return resolved

    async def _check(self, resolved: list[Resolved], pub: Callable[[dict], None]) -> list[Node]:
        nodes = [citation_node(r, None) for r in resolved]
        todo = [i for i, r in enumerate(resolved) if r.found == "found"]

        async def work(_: int, i: object) -> None:
            assert isinstance(i, int)
            r = resolved[i]
            try:
                notice = await check_notices(self.client, self.store, r.doi or "", r.openalex_is_retracted)
                node = citation_node(r, notice)
            except Exception as e:  # noqa: BLE001 - never lose a known retraction flag
                log.warning("notice check failed for %s: %s", r.ref_id, type(e).__name__)
                node = citation_node(r, NoticeResult("retracted" if r.openalex_is_retracted else "ok", None, False))
            if node != nodes[i]:
                nodes[i] = node
                pub(_node_event(node))

        await _bounded(CHECK_CONCURRENCY, todo, work)
        return nodes

    async def _grade(self, parts: GraphParts, resolved: list[Resolved], model: str,
                     pub: Callable[[dict], None]) -> list[Edge]:
        text = {n.id: n.text or "" for n in parts.claims}
        links = list(parts.cite_links)
        edges: list[Edge | None] = [None] * len(links)
        # Cost bounds, all degrading to cant_verify (excluded from scoring, so nothing falls):
        # at most MAX_GRADED_LINKS links are graded, central ones first, then context, in claim order;
        # and before every Claude call the daily cap and this run's budget are checked.
        order = sorted(range(len(links)), key=lambda j: (links[j][2] != "central", j))
        graded = set(order[:max(0, self.settings.max_graded_links)])
        meter = self.claude.meter
        budget = self.settings.run_budget_usd
        stopped: list[str] = []  # once a budget trips, every later edge is left ungraded too

        def gate() -> str | None:
            if not stopped:
                if meter.cap_reached():
                    stopped.append(NOT_GRADED_DAILY)
                elif meter.run_spent() >= budget:
                    stopped.append(NOT_GRADED_RUN)
            return stopped[0] if stopped else None

        async def work(j: int, link: object) -> None:
            ref_index, claim_id, role = link  # type: ignore[misc]
            r = resolved[ref_index]
            try:
                if j in graded:
                    g = await grade_edge(self.claude, self.store, model, text[claim_id], r, gate=gate)
                else:
                    g = GradeResult("cant_verify", None, None, NOT_GRADED_LINKS)
            except Exception as e:  # noqa: BLE001 - one bad edge must not stop the run
                log.warning("grade failed for %s->%s: %s", r.ref_id, claim_id, type(e).__name__)
                g = GradeResult("cant_verify", None, None, "Could not be checked")
            edge = to_edge(r.ref_id, claim_id, role, g)
            edges[j] = edge
            pub(_edge_event(edge))

        await _bounded(GRADE_CONCURRENCY, list(parts.cite_links), work)
        return [e for e in edges if e is not None]

    def _score(self, paper_id: str, doc: ParsedDoc, parts: GraphParts, integrity: dict,
               cit_nodes: list[Node], cite_edges: list[Edge], source_kind: str, grade_model: str) -> Graph:
        paper: dict = {"id": paper_id, "title": doc.title or "Untitled paper"}
        if source_kind == "doi":
            row = self.store.get_paper(paper_id)
            if row and row.source_ref:
                paper["doi"] = row.source_ref
        graph = Graph(
            paper=paper, integrity=integrity,
            nodes=[*cit_nodes, *parts.claims, *parts.conclusions],
            edges=[*parts.claim_edges, *cite_edges],
            overrides=[], pulled=[], model=grade_model,
        )
        validate_graph(graph)
        graph.stability = {nid: r.score for nid, r in compute_stability(graph).items()}
        for n in graph.nodes:
            if n.layer == "citation" and n.status is not None:
                n.health = HEALTH[n.status]
        return graph
