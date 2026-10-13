"""Disposable databases for migration and integrity tests.

Every migration test runs against a database it created itself, whose name carries
`edgewise_test_`. `assert_disposable` is a precondition of every Alembic invocation made
through `run_alembic`, so the protection does not depend on how pytest was invoked: pointing
the suite at the development database fails loudly instead of downgrading it.
"""

from __future__ import annotations

import os
import uuid
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlparse, urlunparse

import psycopg
from alembic import command
from alembic.config import Config

ROOT = Path(__file__).resolve().parents[2]
DISPOSABLE_PREFIX = "edgewise_test_"


class UnsafeMigrationTarget(RuntimeError):
    """Raised rather than asserted: a bare assert disappears under python -O."""


def with_database(url: str, name: str) -> str:
    return urlunparse(urlparse(url)._replace(path=f"/{name}"))


def database_name(url: str) -> str:
    return urlparse(url).path.lstrip("/")


def admin_url(url: str) -> str:
    """A URL on the same server but the maintenance database, so we can create and drop."""
    return with_database(url.replace("postgresql+psycopg://", "postgresql://", 1), "postgres")


def assert_disposable(url: str) -> None:
    """The safety mechanism, as a callable so it can be exercised directly."""
    name = database_name(url)
    if not name.startswith(DISPOSABLE_PREFIX):
        raise UnsafeMigrationTarget(
            f"refusing to run destructive migration tests against {name!r}: "
            f"the target database name must start with {DISPOSABLE_PREFIX!r}"
        )


def create_disposable(configured: str) -> tuple[str, str]:
    """Create `edgewise_test_<suffix>` on the configured server; return (name, url)."""
    name = f"{DISPOSABLE_PREFIX}{uuid.uuid4().hex[:12]}"
    with psycopg.connect(admin_url(configured), connect_timeout=5, autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{name}"')
        _unsynchronised(conn, name)
    return name, with_database(configured, name)


def _unsynchronised(conn: psycopg.Connection, name: str) -> None:
    """A disposable database's commits need not wait for the WAL flush. Per database, so the
    server's own durability -- and every non-test database on it -- is unchanged."""
    conn.execute(f'ALTER DATABASE "{name}" SET synchronous_commit = off')


def clone_disposable(configured: str, template: str) -> tuple[str, str]:
    """Create `edgewise_test_<suffix>` as a copy of another disposable database."""
    assert_disposable(with_database(configured, template))
    name = f"{DISPOSABLE_PREFIX}{uuid.uuid4().hex[:12]}"
    with psycopg.connect(admin_url(configured), connect_timeout=5, autocommit=True) as conn:
        # FILE_COPY: PostgreSQL 15+ defaults to WAL_LOG, which writes the whole copy through
        # the WAL. A disposable clone needs no crash-safe copy, and the WAL and page-cache churn
        # of ~100 clones per run is what grew the Docker VM's memory during the suite.
        conn.execute(f'CREATE DATABASE "{name}" TEMPLATE "{template}" STRATEGY = FILE_COPY')
        _unsynchronised(conn, name)
    return name, with_database(configured, name)


def drop_disposable(configured: str, name: str) -> None:
    assert_disposable(with_database(configured, name))
    with psycopg.connect(admin_url(configured), connect_timeout=5, autocommit=True) as conn:
        # Terminate anything still attached, or the DROP blocks.
        conn.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s", (name,)
        )
        conn.execute(f'DROP DATABASE IF EXISTS "{name}"')


def _config() -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "app" / "models" / "alembic"))
    return cfg


@contextmanager
def _pointed_at(url: str):
    previous = os.environ.get("EDGEWISE_DATABASE_URL")
    os.environ["EDGEWISE_DATABASE_URL"] = url
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop("EDGEWISE_DATABASE_URL", None)
        else:
            os.environ["EDGEWISE_DATABASE_URL"] = previous


def run_alembic(url: str, action: str, revision: str) -> None:
    """upgrade / downgrade, guarded: the target must be a disposable database."""
    assert_disposable(url)
    with _pointed_at(url):
        getattr(command, action)(_config(), revision)


def connect(url: str, *, autocommit: bool = False) -> psycopg.Connection:
    return psycopg.connect(url, connect_timeout=5, autocommit=autocommit)


def tables(url: str) -> set[str]:
    with connect(url, autocommit=True) as conn:
        rows = conn.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'public' AND table_type = 'BASE TABLE'"
        ).fetchall()
    return {r[0] for r in rows}
