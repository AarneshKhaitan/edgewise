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


@pytest.fixture(scope="session")
def _head_template(server_url):
    """One database migrated to head, used only as a CREATE DATABASE template."""
    name, url = db.create_disposable(server_url)
    try:
        db.run_alembic(url, "upgrade", "head")
        yield name
    finally:
        db.drop_disposable(server_url, name)


@pytest.fixture
def fresh_db(server_url, _head_template) -> str:
    """A pristine head database per test, cloned from the template in a fraction of a migration.

    For tests whose assertions depend on state a module-shared database would carry: the one
    system budget ledger, a ledger's exact totals, or the analysts table.
    """
    name, url = db.clone_disposable(server_url, _head_template)
    try:
        yield url
    finally:
        db.drop_disposable(server_url, name)
