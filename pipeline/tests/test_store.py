import json
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from topple_core.schema import Graph
from sqlalchemy import insert, update

from topple_pipeline.config import Settings, get_settings
from topple_pipeline.store import Store, papers

MOCK = Path(__file__).resolve().parents[2] / "fixtures" / "towers" / "mock_tower.json"


@pytest.fixture
def graph() -> Graph:
    return Graph.model_validate(json.loads(MOCK.read_text())["graph"])


@pytest.fixture(params=["memory", "file"])
def store(request, tmp_path) -> Store:
    url = "sqlite:///:memory:" if request.param == "memory" else f"sqlite:///{tmp_path / 't.db'}"
    return Store(url)


def now():
    return datetime.now(timezone.utc)


def test_round_trip(store, graph):
    pid = store.create_paper("text", "hello", "1.1.1.1", "m")
    assert pid.startswith("p_") and len(pid) == 14
    row = store.get_paper(pid)
    assert row.status == "queued" and row.graph is None and row.grade_model == "m"
    store.set_status(pid, "running")
    assert store.get_paper(pid).status == "running"
    store.save_graph(pid, graph)
    assert store.get_paper(pid).graph == graph


def test_get_missing(store):
    assert store.get_paper("nope") is None


def test_fail(store):
    pid = store.create_paper("pdf", "a.pdf", None, "m")
    store.fail(pid, "extract", "boom")
    row = store.get_paper(pid)
    assert (row.status, row.error_stage, row.error_message) == ("failed", "extract", "boom")


def test_cache(store):
    assert store.cache_get("doi", "x") is None
    store.cache_put("doi", "x", {"a": 1})
    assert store.cache_get("doi", "x") == {"a": 1}
    store.cache_put("doi", "x", {"a": 2})
    assert store.cache_get("doi", "x") == {"a": 2}
    assert store.cache_get("other", "x") is None


def test_spend(store):
    d = date(2026, 11, 28)
    assert store.spend_on(d) == 0.0
    store.add_spend(d, 1.5)
    store.add_spend(d, 0.25)
    store.add_spend(date(2026, 11, 29), 3)
    assert store.spend_on(d) == pytest.approx(1.75)
    assert store.spend_on(date(2026, 11, 29)) == 3


def test_count_recent_papers(store):
    store.create_paper("text", "a", "1.1.1.1", "m")
    store.create_paper("text", "b", "1.1.1.1", "m")
    store.create_paper("text", "c", "2.2.2.2", "m")
    assert store.count_recent_papers("1.1.1.1", now() - timedelta(hours=1)) == 2
    assert store.count_recent_papers("1.1.1.1", now() + timedelta(hours=1)) == 0
    assert store.count_recent_papers("3.3.3.3", now() - timedelta(hours=1)) == 0


def _age(store, pid, days):
    with store.engine.begin() as c:
        c.execute(update(papers).where(papers.c.id == pid).values(
            created_at=(now() - timedelta(days=days)).replace(tzinfo=None)))


def test_delete_older_than(store):
    old = store.create_paper("text", "old", "1.1.1.1", "m")
    new = store.create_paper("text", "new", "1.1.1.1", "m")
    _age(store, old, 10)
    assert store.delete_older_than(now() - timedelta(days=7)) == [old]
    assert store.get_paper(old) is None and store.get_paper(new) is not None


def test_delete_cache_older_than_only_named_kinds(store):
    from topple_pipeline.store import cache
    for kind in ("resolve", "notices", "grade"):
        store.cache_put(kind, "old", {"v": 1})
        store.cache_put(kind, "new", {"v": 2})
    with store.engine.begin() as c:
        c.execute(update(cache).where(cache.c.key == "old").values(created_at=datetime(2020, 1, 1)))
    assert store.delete_cache_older_than(("resolve", "notices"), now() - timedelta(hours=24)) == 2
    assert store.cache_get("resolve", "old") is None and store.cache_get("notices", "old") is None
    assert store.cache_get("grade", "old") == {"v": 1}
    assert all(store.cache_get(k, "new") == {"v": 2} for k in ("resolve", "notices", "grade"))


def test_demo_paper_survives_cleanup(store):
    with store.engine.begin() as c:
        c.execute(insert(papers).values(
            id="demo", status="done", source_kind="text", source_ref="demo",
            created_at=datetime(2020, 1, 1)))
    assert store.delete_older_than(now()) == []
    assert store.get_paper("demo") is not None


def test_thread_safety(store):
    errors = []

    def work():
        try:
            for _ in range(10):
                pid = store.create_paper("text", "x", "9.9.9.9", "m")
                store.set_status(pid, "running")
                assert store.get_paper(pid).status == "running"
        except Exception as e:  # pragma: no cover
            errors.append(e)

    ts = [threading.Thread(target=work) for _ in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errors
    assert store.count_recent_papers("9.9.9.9", now() - timedelta(hours=1)) == 40


ENV_VARS = ["DATABASE_URL", "ANTHROPIC_API_KEY", "EXTRACT_MODEL", "GRADE_MODEL_PUBLIC", "GRADE_MODEL_DEMO",
            "DAILY_SPEND_CAP_USD", "ALLOWED_ORIGINS", "CONTACT_EMAIL", "UPLOAD_DIR", "RETENTION_DAYS", "TRUSTED_PROXY_HOPS",
            "PARSE_MEMORY_MB", "PARSE_TIMEOUT_S"]


@pytest.fixture
def clean_env(monkeypatch):
    for k in ENV_VARS:
        monkeypatch.delenv(k, raising=False)
    get_settings.cache_clear()
    yield monkeypatch
    get_settings.cache_clear()


def test_settings_defaults(clean_env):
    s = Settings()
    assert s.database_url == "sqlite:///./topple.db" and s.anthropic_api_key is None
    assert s.extract_model == "claude-sonnet-5-5" and s.grade_model_public == "claude-sonnet-5-5"
    assert s.grade_model_demo == "claude-opus-5-5"
    assert s.daily_spend_cap_usd == 10.0 and s.upload_dir == "./uploads" and s.contact_email is None
    assert s.allowed_origins == ["http://localhost:3000"] and s.retention_days == 7
    clean_env.setenv("ALLOWED_ORIGINS", "http://a.com, http://b.com")
    clean_env.setenv("DAILY_SPEND_CAP_USD", "2.5")
    clean_env.setenv("RETENTION_DAYS", "3")
    s = Settings()
    assert s.allowed_origins == ["http://a.com", "http://b.com"]
    assert s.daily_spend_cap_usd == 2.5 and isinstance(s.daily_spend_cap_usd, float)
    assert s.retention_days == 3 and isinstance(s.retention_days, int)


def test_parse_limit_settings(clean_env):
    s = Settings()
    assert s.parse_memory_mb == 391 and s.parse_timeout_s == 60.0
    clean_env.setenv("PARSE_MEMORY_MB", "512")
    clean_env.setenv("PARSE_TIMEOUT_S", "30")
    s = Settings()
    assert s.parse_memory_mb == 512 and isinstance(s.parse_memory_mb, int)
    assert s.parse_timeout_s == 30.0 and isinstance(s.parse_timeout_s, float)


def test_get_settings_cached(clean_env):
    assert get_settings() is get_settings()


def test_settings_repr_hides_secrets(clean_env):
    clean_env.setenv("ANTHROPIC_API_KEY", "sk-ant-SECRET")
    clean_env.setenv("DATABASE_URL", "postgresql://u:hunter2@host/db")
    r = repr(Settings())
    assert "sk-ant-SECRET" not in r and "hunter2" not in r


def test_concurrent_first_writes_file_db(tmp_path):
    store = Store(f"sqlite:///{tmp_path / 'c.db'}")
    d = date(2026, 11, 28)
    n = 8
    barrier = threading.Barrier(n)
    errors = []

    def work(i):
        try:
            barrier.wait()
            store.add_spend(d, 1.0)
            store.cache_put("k", "same", {"i": i})
        except Exception as e:
            errors.append(e)

    ts = [threading.Thread(target=work, args=(i,)) for i in range(n)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errors
    assert store.spend_on(d) == pytest.approx(float(n))
    assert store.cache_get("k", "same") is not None


def test_promote_paper_swaps_in_one_transaction():
    st = Store("sqlite:///:memory:")
    st.create_paper("pdf", "old", "precompute", "m", paper_id="demo")
    tmp = st.create_paper("pdf", "new", "precompute", "m")
    assert st.promote_paper(tmp) is None
    assert st.get_paper(tmp) is None and st.get_paper("demo").source_ref == "new"
    with pytest.raises(KeyError):  # nothing to promote: the old row must survive
        st.promote_paper("p_missingmissi")
    assert st.get_paper("demo").source_ref == "new"


def test_fail_if_unfinished_only_touches_queued_or_running():
    st = Store("sqlite:///:memory:")
    q = st.create_paper("text", "r", None, "m")
    r = st.create_paper("text", "r", None, "m")
    d = st.create_paper("text", "r", None, "m")
    st.set_status(r, "running")
    st.set_status(d, "done")
    assert st.fail_if_unfinished(q, None, "boom") and st.fail_if_unfinished(r, "parse", "boom")
    assert not st.fail_if_unfinished(d, None, "boom") and not st.fail_if_unfinished("p_nonenonenone", None, "x")
    assert st.get_paper(d).status == "done" and st.get_paper(d).error_message is None
    assert st.get_paper(r).status == "failed" and st.get_paper(r).error_stage == "parse"
