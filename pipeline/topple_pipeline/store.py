"""SQLAlchemy Core store for papers, cache and spend.

Timestamps are naive UTC: callers may pass aware or naive datetimes; aware
ones are converted to UTC, naive ones are assumed to already be UTC.
Every call opens its own short transaction, so the store is thread-safe.
"""

from __future__ import annotations

import json
import re
import secrets
import threading
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from datetime import date, datetime, timezone

from topple_core.schema import Graph
from sqlalchemy import (
    Column, Date, DateTime, Float, MetaData, String, Table, Text,
    create_engine, delete, func, insert, select, update,
)
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import StaticPool

DEMO_ID = "demo"  # never removed by retention cleanup

metadata = MetaData()

papers = Table(
    "papers", metadata,
    Column("id", String, primary_key=True),
    Column("status", String, nullable=False),
    Column("source_kind", String, nullable=False),
    Column("source_ref", String, nullable=False),
    Column("client_ip", String),
    Column("created_at", DateTime, nullable=False),
    Column("graph_json", Text),
    Column("error_stage", String),
    Column("error_message", Text),
    Column("grade_model", String),
)
cache = Table(
    "cache", metadata,
    Column("kind", String, primary_key=True),
    Column("key", String, primary_key=True),
    Column("value_json", Text, nullable=False),
    Column("created_at", DateTime, nullable=False),
)
spend = Table(
    "spend", metadata,
    Column("day", Date, primary_key=True),
    Column("usd", Float, nullable=False),
)


def _utc(dt: datetime) -> datetime:
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _now() -> datetime:
    return _utc(datetime.now(timezone.utc))


@dataclass
class PaperRow:
    id: str
    status: str
    source_kind: str
    source_ref: str
    client_ip: str | None
    created_at: datetime
    graph: Graph | None
    error_stage: str | None
    error_message: str | None
    grade_model: str | None


_POOLER_PARAMS = {"pgbouncer", "connection_limit", "pool_timeout", "schema"}  # Prisma-style, unknown to libpq


def normalize_database_url(url: str) -> str:
    """postgres:// and postgresql:// (what Supabase hands out) -> the psycopg 3 driver, dropping
    query params libpq rejects. Other drivers (postgresql+x://) and sqlite are left alone; only
    psycopg 3 is supported. String surgery only, so percent-escapes in the password survive."""
    m = re.match(r"(?i)postgres(?:ql)?://", url)
    if not m:
        return url
    rest = url[m.end():]
    base, sep, query = rest.partition("?")
    if sep:
        kept = [kv for kv in query.split("&") if kv and kv.partition("=")[0].lower() not in _POOLER_PARAMS]
        base += "?" + "&".join(kept) if kept else ""
    return "postgresql+psycopg://" + base


def engine_kwargs(url: str) -> dict:
    kwargs: dict = {}
    parsed = make_url(url)
    backend = parsed.get_backend_name()
    if backend == "sqlite":
        kwargs["connect_args"] = {"check_same_thread": False}
        if parsed.database in (None, "", ":memory:"):
            kwargs["poolclass"] = StaticPool
    elif backend == "postgresql":
        # Supabase's pooled connection is pgbouncer in transaction mode, which breaks
        # server-side prepared statements; pre-ping survives connections the pooler dropped.
        kwargs["pool_pre_ping"] = True
        kwargs["connect_args"] = {"prepare_threshold": None}
    return kwargs


class Store:
    def __init__(self, url: str):
        url = normalize_database_url(url)
        kwargs = engine_kwargs(url)
        # StaticPool shares one connection, so serialise access to it.
        self._lock = threading.RLock() if "poolclass" in kwargs else nullcontext()
        self.engine = create_engine(url, **kwargs)
        metadata.create_all(self.engine)

    @contextmanager
    def _begin(self):
        with self._lock, self.engine.begin() as c:
            yield c

    @contextmanager
    def _connect(self):
        with self._lock, self.engine.connect() as c:
            yield c

    @staticmethod
    def new_paper_id() -> str:
        return "p_" + secrets.token_urlsafe(9)  # 9 bytes -> 12 url-safe chars

    def create_paper(self, source_kind: str, source_ref: str, client_ip: str | None, grade_model: str,
                     paper_id: str | None = None) -> str:
        pid = paper_id or self.new_paper_id()
        with self._begin() as c:
            c.execute(insert(papers).values(
                id=pid, status="queued", source_kind=source_kind, source_ref=source_ref,
                client_ip=client_ip, created_at=_now(), grade_model=grade_model,
            ))
        return pid

    @staticmethod
    def _to_row(r) -> PaperRow:
        graph = Graph.model_validate_json(r["graph_json"]) if r["graph_json"] else None
        return PaperRow(
            id=r["id"], status=r["status"], source_kind=r["source_kind"], source_ref=r["source_ref"],
            client_ip=r["client_ip"], created_at=r["created_at"], graph=graph,
            error_stage=r["error_stage"], error_message=r["error_message"], grade_model=r["grade_model"],
        )

    def get_paper(self, paper_id: str) -> PaperRow | None:
        with self._connect() as c:
            r = c.execute(select(papers).where(papers.c.id == paper_id)).mappings().first()
        return None if r is None else self._to_row(r)

    @staticmethod
    def _in_library(admin: bool = False):
        """Finished papers that came from a public DOI, plus the demo. Uploaded PDFs and pasted text are
        someone's own material and are never listed to visitors; copies made from the library are not listed
        twice. The owner (admin) also sees uploads."""
        done = (papers.c.status == "done") & papers.c.graph_json.is_not(None)
        if admin:
            return done & (papers.c.source_kind != "copy")
        return done & ((papers.c.source_kind == "doi") | (papers.c.id == DEMO_ID))

    def library_paper(self, paper_id: str, admin: bool = False) -> PaperRow | None:
        with self._connect() as c:
            r = c.execute(select(papers).where(papers.c.id == paper_id, self._in_library(admin))).mappings().first()
        return None if r is None else self._to_row(r)

    def list_library(self, limit: int = 300, admin: bool = False) -> list[PaperRow]:
        """Newest first. A row whose graph no longer parses is skipped, not fatal."""
        with self._connect() as c:
            rs = c.execute(select(papers).where(self._in_library(admin)).order_by(papers.c.created_at.desc())
                           .limit(limit)).mappings().all()
        out = []
        for r in rs:
            try:
                out.append(self._to_row(r))
            except ValueError:
                continue
        return out

    def _update(self, paper_id: str, **values) -> None:
        with self._begin() as c:
            c.execute(update(papers).where(papers.c.id == paper_id).values(**values))

    def set_status(self, paper_id: str, status: str) -> None:
        self._update(paper_id, status=status)

    def save_graph(self, paper_id: str, graph: Graph) -> None:
        self._update(paper_id, graph_json=graph.model_dump_json(by_alias=True))

    def fail(self, paper_id: str, stage: str, message: str) -> None:
        self._update(paper_id, status="failed", error_stage=stage, error_message=message)

    def fail_if_unfinished(self, paper_id: str, stage: str | None, message: str) -> bool:
        """Fail the paper only while it is queued or running; True if it was changed."""
        with self._begin() as c:
            return c.execute(
                update(papers).where(papers.c.id == paper_id, papers.c.status.in_(("queued", "running")))
                .values(status="failed", error_stage=stage, error_message=message)
            ).rowcount > 0

    def fail_unfinished(self, message: str) -> int:
        """Mark every queued/running paper failed (their run died with the process)."""
        with self._begin() as c:
            return c.execute(
                update(papers).where(papers.c.status.in_(("queued", "running")))
                .values(status="failed", error_message=message)
            ).rowcount

    def cache_get(self, kind: str, key: str) -> dict | None:
        with self._connect() as c:
            v = c.execute(select(cache.c.value_json).where(cache.c.kind == kind, cache.c.key == key)).scalar()
        return None if v is None else json.loads(v)

    def cache_put(self, kind: str, key: str, value: dict) -> None:
        now = _now()
        v = json.dumps(value)
        where = (cache.c.kind == kind) & (cache.c.key == key)
        for _ in range(2):
            try:
                with self._begin() as c:
                    if c.execute(update(cache).where(where).values(value_json=v, created_at=now)).rowcount:
                        return
                    c.execute(insert(cache).values(kind=kind, key=key, value_json=v, created_at=now))
                    return
            except IntegrityError:
                continue  # a concurrent insert won; retry as an update
        raise RuntimeError("cache_put failed after retry")

    def delete_cache_older_than(self, kinds: tuple[str, ...], cutoff: datetime) -> int:
        """Drop cache rows of these kinds written before `cutoff`; the number removed."""
        with self._begin() as c:
            return c.execute(
                delete(cache).where(cache.c.kind.in_(kinds), cache.c.created_at < _utc(cutoff))
            ).rowcount

    def add_spend(self, day: date, usd: float) -> None:
        for _ in range(2):
            try:
                with self._begin() as c:
                    if c.execute(update(spend).where(spend.c.day == day).values(usd=spend.c.usd + usd)).rowcount:
                        return
                    c.execute(insert(spend).values(day=day, usd=usd))
                    return
            except IntegrityError:
                continue  # a concurrent insert won; retry as an update (adds, never overwrites)
        raise RuntimeError("add_spend failed after retry")

    def spend_on(self, day: date) -> float:
        with self._connect() as c:
            v = c.execute(select(spend.c.usd).where(spend.c.day == day)).scalar()
        return float(v or 0.0)

    def count_recent_papers(self, ip: str, since: datetime) -> int:
        with self._connect() as c:
            return c.execute(
                select(func.count()).select_from(papers)
                .where(papers.c.client_ip == ip, papers.c.created_at >= _utc(since))
            ).scalar_one()

    def delete_paper(self, paper_id: str) -> bool:
        with self._begin() as c:
            return c.execute(delete(papers).where(papers.c.id == paper_id)).rowcount > 0

    def promote_paper(self, temp_id: str, target_id: str = DEMO_ID) -> None:
        """In one transaction: drop the target row and give the temp row the target's id.
        Raises KeyError (and changes nothing) if the temp row does not exist."""
        with self._begin() as c:
            if not c.execute(select(papers.c.id).where(papers.c.id == temp_id)).first():
                raise KeyError(temp_id)
            c.execute(delete(papers).where(papers.c.id == target_id))
            c.execute(update(papers).where(papers.c.id == temp_id).values(id=target_id))

    def delete_older_than(self, cutoff: datetime) -> list[str]:
        cond = (papers.c.created_at < _utc(cutoff)) & (papers.c.id != DEMO_ID)
        with self._begin() as c:
            ids = list(c.execute(select(papers.c.id).where(cond)).scalars())
            if ids:
                c.execute(delete(papers).where(papers.c.id.in_(ids)))
        return ids
