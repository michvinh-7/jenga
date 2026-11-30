"""Database URL handling and engine settings (no database connection is made)."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

from topple_pipeline.store import engine_kwargs, normalize_database_url, spend


@pytest.mark.parametrize("url,expected", [
    ("postgres://u:p@h:6543/db", "postgresql+psycopg://u:p@h:6543/db"),
    ("postgresql://u:p@h/db?sslmode=require", "postgresql+psycopg://u:p@h/db?sslmode=require"),
    ("postgresql+psycopg://u:p@h/db", "postgresql+psycopg://u:p@h/db"),
    ("sqlite:///:memory:", "sqlite:///:memory:"),
    ("sqlite:///./x.db", "sqlite:///./x.db"),
    ("POSTGRES://u:p@h/db", "postgresql+psycopg://u:p@h/db"),
    ("PostgreSQL://u:p@h/db", "postgresql+psycopg://u:p@h/db"),
    ("postgresql+asyncpg://u:p@h/db", "postgresql+asyncpg://u:p@h/db"),  # other drivers untouched (unsupported)
    ("postgres://u:p%40x%3A%2F%23@h:6543/db", "postgresql+psycopg://u:p%40x%3A%2F%23@h:6543/db"),
    ("postgres://u:p@h:6543/db?pgbouncer=true", "postgresql+psycopg://u:p@h:6543/db"),
    ("postgres://u:p@h/db?pgbouncer=true&connection_limit=1&sslmode=require&pool_timeout=0&schema=public",
     "postgresql+psycopg://u:p@h/db?sslmode=require"),
    ("postgres://u:p@h/db?sslmode=require&connect_timeout=5",
     "postgresql+psycopg://u:p@h/db?sslmode=require&connect_timeout=5"),
])
def test_database_url_normalisation(url, expected):
    assert normalize_database_url(url) == expected


def test_postgres_engine_kwargs_without_connecting():
    url = normalize_database_url("postgres://u:p@h/db")
    kw = engine_kwargs(url)
    assert kw["pool_pre_ping"] is True
    assert kw["connect_args"] == {"prepare_threshold": None}
    eng = create_engine(url, **kw)  # lazy: nothing connects
    assert eng.dialect.driver == "psycopg" and eng.pool._pre_ping is True


def test_sqlite_engine_kwargs():
    kw = engine_kwargs("sqlite:///:memory:")
    assert "pool_pre_ping" not in kw and kw["connect_args"] == {"check_same_thread": False}
    assert "poolclass" in kw
    assert "poolclass" not in engine_kwargs("sqlite:///./x.db")


def test_spend_column_is_double_precision():
    ddl = str(CreateTable(spend).compile(dialect=postgresql.dialect()))
    assert "FLOAT" in ddl and "REAL" not in ddl  # FLOAT without precision is double precision on Postgres


def test_postgres_test_guard_refuses_populated_databases(monkeypatch):
    from test_store_postgres import refuse_if_populated

    from topple_pipeline.store import Store
    monkeypatch.delenv("TOPPLE_PG_ALLOW_WIPE", raising=False)
    store = Store("sqlite:///:memory:")
    refuse_if_populated(store.engine)  # empty papers table: fine
    store.create_paper("text", "x", None, "m")
    with pytest.raises(RuntimeError, match="refusing"):
        refuse_if_populated(store.engine)
    monkeypatch.setenv("TOPPLE_PG_ALLOW_WIPE", "1")
    refuse_if_populated(store.engine)
