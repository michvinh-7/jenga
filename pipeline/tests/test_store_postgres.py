"""Store round-trips against a real Postgres. Skipped unless TOPPLE_PG_URL is set, e.g.
TOPPLE_PG_URL=postgresql://postgres:pw@localhost:55432/postgres pytest -m live tests/test_store_postgres.py
Drops and recreates the store's tables: point it at a throwaway database only. It refuses to run if
any of its tables (papers, cache, spend) already has rows, unless TOPPLE_PG_ALLOW_WIPE=1."""

import json
import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from topple_core.schema import Graph
from sqlalchemy import inspect, text

from topple_pipeline.store import DEMO_ID, Store, metadata

PG_URL = os.environ.get("TOPPLE_PG_URL")
pytestmark = [pytest.mark.live, pytest.mark.skipif(not PG_URL, reason="TOPPLE_PG_URL not set")]

MOCK = Path(__file__).resolve().parents[2] / "fixtures" / "towers" / "mock_tower.json"


def refuse_if_populated(engine) -> None:
    """Never wipe a database that holds any of the store's data (the owner has the production URL:
    papers, cached lookups and the spend history all matter) without an explicit opt-in."""
    if os.environ.get("TOPPLE_PG_ALLOW_WIPE") == "1":
        return
    present = inspect(engine)
    with engine.connect() as c:
        for table in ("papers", "cache", "spend"):
            if present.has_table(table) and c.execute(text(f"SELECT count(*) FROM {table}")).scalar_one():
                raise RuntimeError(f"refusing to wipe a database whose {table} table has rows; "
                                   "set TOPPLE_PG_ALLOW_WIPE=1 to override")


@pytest.fixture
def store():
    s = Store(PG_URL)
    refuse_if_populated(s.engine)
    metadata.drop_all(s.engine)
    metadata.create_all(s.engine)
    yield s
    metadata.drop_all(s.engine)
    s.engine.dispose()


def test_postgres_roundtrips(store):
    assert store.engine.dialect.name == "postgresql"
    graph = Graph.model_validate(json.loads(MOCK.read_text())["graph"])

    pid = store.create_paper("text", "pasted", "1.2.3.4", "m")
    assert store.get_paper(pid).status == "queued"
    store.set_status(pid, "running")
    store.save_graph(pid, graph)
    row = store.get_paper(pid)
    assert row.status == "running" and row.graph.model_dump() == graph.model_dump()
    assert store.fail_if_unfinished(pid, "extract", "boom") is True
    assert store.fail_if_unfinished(pid, "extract", "again") is False

    assert store.cache_get("k", "a") is None
    store.cache_put("k", "a", {"x": 1})
    store.cache_put("k", "a", {"x": 2})  # update path
    assert store.cache_get("k", "a") == {"x": 2}

    d = date(2026, 1, 2)
    store.add_spend(d, 0.1)
    store.add_spend(d, 0.2)
    assert store.spend_on(d) == pytest.approx(0.3, abs=1e-12)  # double precision, not REAL

    assert store.count_recent_papers("1.2.3.4", datetime.now(timezone.utc) - timedelta(hours=1)) == 1

    tmp = store.create_paper("text", "x", None, "m")
    demo = store.create_paper("text", "old demo", None, "m", paper_id=DEMO_ID)
    store.promote_paper(tmp)
    assert store.get_paper(tmp) is None and store.get_paper(DEMO_ID).source_ref == "x"
    with pytest.raises(KeyError):
        store.promote_paper("missing")
    assert demo == DEMO_ID

    old = store.create_paper("text", "o", None, "m")
    removed = store.delete_older_than(datetime.now(timezone.utc) + timedelta(days=1))
    assert old in removed and pid in removed and DEMO_ID not in removed
    assert store.delete_paper(DEMO_ID) is True
