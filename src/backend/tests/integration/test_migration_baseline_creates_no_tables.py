"""Migrations run against a disposable database, never the one you develop against.

An earlier version downgraded whatever `EDGEWISE_DATABASE_URL` named to `base`. That was
harmless only because the baseline revision creates nothing: the moment G3a adds real
migrations, running the suite would drop every application table in the developer's
database. The damage would arrive with the first real schema, which is exactly when it
would be least expected.

So each session creates its own `edgewise_test_<suffix>` database, points Alembic at it,
and drops it afterwards. `_guard_disposable_target` is the part that matters: it refuses
to let a downgrade run unless the target database name carries the disposable prefix, so
the protection is a precondition rather than a convention about how to invoke pytest.
"""

import os
import uuid
from pathlib import Path
from urllib.parse import urlparse, urlunparse

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

pytestmark = [pytest.mark.requires_services, pytest.mark.req("DATA-01", level="foundation")]

ROOT = Path(__file__).resolve().parents[2]
DISPOSABLE_PREFIX = "edgewise_test_"


def _with_database(url: str, name: str) -> str:
    parts = urlparse(url)
    return urlunparse(parts._replace(path=f"/{name}"))


def _database_name(url: str) -> str:
    return urlparse(url).path.lstrip("/")


def _admin_url(url: str) -> str:
    """A URL on the same server but the maintenance database, so we can create and drop."""
    return _with_database(url.replace("postgresql+psycopg://", "postgresql://", 1), "postgres")


class UnsafeMigrationTarget(RuntimeError):
    """Raised rather than asserted: a bare assert disappears under python -O."""


def assert_disposable(url: str) -> None:
    """The safety mechanism, as a callable so it can be exercised directly.

    Inlining this in the fixture meant the only test of it restated its arithmetic
    instead of invoking it -- the test passed whatever the guard did.
    """
    name = _database_name(url)
    if not name.startswith(DISPOSABLE_PREFIX):
        raise UnsafeMigrationTarget(
            f"refusing to run destructive migration tests against {name!r}: "
            f"the target database name must start with {DISPOSABLE_PREFIX!r}"
        )


@pytest.fixture(scope="session")
def disposable_database() -> str:
    """Create a database for this session alone, and drop it afterwards."""
    configured = os.environ["EDGEWISE_DATABASE_URL"]
    name = f"{DISPOSABLE_PREFIX}{uuid.uuid4().hex[:12]}"
    admin = _admin_url(configured)

    with psycopg.connect(admin, connect_timeout=5, autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{name}"')
    try:
        yield _with_database(configured, name)
    finally:
        with psycopg.connect(admin, connect_timeout=5, autocommit=True) as conn:
            # Terminate anything still attached, or the DROP blocks.
            conn.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s",
                (name,),
            )
            conn.execute(f'DROP DATABASE IF EXISTS "{name}"')


@pytest.fixture(autouse=True)
def _guard_disposable_target(disposable_database, monkeypatch):
    """Point Alembic at the disposable database, having proved that is where it points."""
    assert_disposable(disposable_database)
    monkeypatch.setenv("EDGEWISE_DATABASE_URL", disposable_database)
    monkeypatch.chdir(ROOT)
    command.downgrade(_cfg(), "base")


def _cfg() -> Config:
    return Config(str(ROOT / "alembic.ini"))


def _tables() -> set[str]:
    url = os.environ["EDGEWISE_DATABASE_URL"].replace("postgresql://", "postgresql+psycopg://", 1)
    engine = create_engine(url)
    try:
        return set(inspect(engine).get_table_names(schema="public"))
    finally:
        engine.dispose()


def test_round_trip_twice():
    for _ in range(2):
        command.upgrade(_cfg(), "0001_baseline")
        command.downgrade(_cfg(), "base")


def test_baseline_creates_only_alembic_version():
    # Pinned to 0001_baseline, not head: stays true after G3a adds real tables.
    command.upgrade(_cfg(), "0001_baseline")
    assert _tables() == {"alembic_version"}


def test_guard_rejects_a_non_disposable_target():
    """Invoke the guard, rather than restating the comparison it makes.

    The earlier version asserted two name prefixes and would have passed even if the
    guard did nothing at all.
    """
    configured = os.environ["EDGEWISE_DATABASE_URL"]

    # The development database, the maintenance database, and a plausible near-miss.
    for unsafe in ("postgres", "edgewise", "edgewise_prod", "test_edgewise"):
        with pytest.raises(UnsafeMigrationTarget, match="refusing to run"):
            assert_disposable(_with_database(configured, unsafe))

    # And the target the fixture actually chose is accepted.
    assert_disposable(configured)
