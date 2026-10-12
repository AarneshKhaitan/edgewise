"""Shared database fixtures, loaded as a pytest plugin from tests/conftest.py.

`database_at(revision)` hands a module its own disposable database migrated to the
requested revision; everything is dropped at teardown. Tests create their own rows and
never depend on counts, so a module's tests may share one database.
"""

from __future__ import annotations

import os

import pytest

from tests.support import db


@pytest.fixture(scope="session")
def server_url() -> str:
    return os.environ["EDGEWISE_DATABASE_URL"]


@pytest.fixture(scope="module")
def database_at(server_url):
    created: list[str] = []

    def make(revision: str = "head") -> str:
        name, url = db.create_disposable(server_url)
        created.append(name)
        if revision != "base":
            db.run_alembic(url, "upgrade", revision)
        return url

    try:
        yield make
    finally:
        for name in created:
            db.drop_disposable(server_url, name)


@pytest.fixture(scope="module")
def head_db(database_at) -> str:
    return database_at("head")
