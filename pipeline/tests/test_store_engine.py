"""Database URL handling and engine settings (no database connection is made)."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

from jenga_pipeline.store import engine_kwargs, normalize_database_url, spend


@pytest.mark.parametrize("url,expected", [
    ("postgres://u:p@h:6543/db", "postgresql+psycopg://u:p@h:6543/db"),
    ("postgresql://u:p@h/db?sslmode=require", "postgresql+psycopg://u:p@h/db?sslmode=require"),
    ("postgresql+psycopg://u:p@h/db", "postgresql+psycopg://u:p@h/db"),
    ("sqlite:///:memory:", "sqlite:///:memory:"),
    ("sqlite:///./x.db", "sqlite:///./x.db"),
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
