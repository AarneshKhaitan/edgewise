"""Migrations run against a disposable database, never the one you develop against.

An earlier version downgraded whatever `EDGEWISE_DATABASE_URL` named to `base`. That was
harmless only because the baseline revision creates nothing: the moment G3a adds real
migrations, running the suite would drop every application table in the developer's
database. The harness in tests/support/db.py makes `assert_disposable` a precondition of
every Alembic call, so the protection is not a convention about how to invoke pytest.
"""

import pytest

from tests.support.db import (
    UnsafeMigrationTarget,
    assert_disposable,
    run_alembic,
    tables,
    with_database,
)

pytestmark = [pytest.mark.requires_services, pytest.mark.req("DATA-01", level="foundation")]


@pytest.fixture(scope="module")
def url(database_at) -> str:
    return database_at("base")


@pytest.fixture(autouse=True)
def _reset(url):
    run_alembic(url, "downgrade", "base")


def test_round_trip_twice(url):
    for _ in range(2):
        run_alembic(url, "upgrade", "0001_baseline")
        run_alembic(url, "downgrade", "base")


def test_baseline_creates_only_alembic_version(url):
    # Pinned to 0001_baseline, not head: stays true after G3a adds real tables.
    run_alembic(url, "upgrade", "0001_baseline")
    assert tables(url) == {"alembic_version"}


def test_guard_rejects_a_non_disposable_target(url, server_url):
    """Invoke the guard, rather than restating the comparison it makes."""
    # The development database, the maintenance database, and a plausible near-miss.
    for unsafe in ("postgres", "edgewise", "edgewise_prod", "test_edgewise"):
        with pytest.raises(UnsafeMigrationTarget, match="refusing to run"):
            assert_disposable(with_database(server_url, unsafe))
        # run_alembic applies the guard itself, so a destructive call cannot be made unguarded.
        with pytest.raises(UnsafeMigrationTarget, match="refusing to run"):
            run_alembic(with_database(server_url, unsafe), "downgrade", "base")

    # And the target the fixture actually chose is accepted.
    assert_disposable(url)
