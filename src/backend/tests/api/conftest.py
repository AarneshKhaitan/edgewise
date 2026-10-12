"""Builders for API tests: apps with explicit authentication and reader wiring."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.api.app import create_app
from app.api.auth import AuthError, Principal
from app.api.deps import build_dependencies
from app.api.errors import ReaderUnavailable
from app.core.config import Settings
from tests.support.contract import FIXTURES

# The fixtures were generated at this instant; pinning the clock lets a response equal its fixture.
FIXTURE_CLOCK = datetime(2026, 10, 9, 9, 0, 0, tzinfo=UTC)

ANALYST = Principal("user_analyst_01", "Synthetic Analyst", provisioned=True)
ADMIN = Principal("user_admin_01", "Synthetic Admin", provisioned=True, privileged=True)
PENDING = Principal(None, None, provisioned=False)
TOKENS = {"analyst": ANALYST, "admin": ADMIN, "pending": PENDING}


class TokenVerifier:
    """Stands in for Clerk: a token is an index into a table."""

    def __init__(self, table=None):
        self.table = TOKENS if table is None else table

    def verify(self, token: str) -> Principal:
        try:
            return self.table[token]
        except KeyError:
            raise AuthError("unknown token") from None


class BrokenReader:
    """Raises as a Postgres-backed reader would when its database is down."""

    epoch = "broken"

    def __init__(self, message="connection to db.internal:5432 refused (password=hunter2)"):
        self.message = message

    async def page(self, **_):
        raise ReaderUnavailable(self.message)

    async def get(self, _):
        raise ReaderUnavailable(self.message)

    async def all_venues(self):
        raise ReaderUnavailable(self.message)


def make_client(*, auth: str = "disabled", identity: str = "analyst", verifier=None, **readers):
    """An app with the given auth mode and, optionally, replacement readers."""
    settings = Settings(_env_file=None, auth_mode=auth, dev_identity=identity)
    deps = build_dependencies(settings, verifier=verifier, clock=lambda: FIXTURE_CLOCK, **readers)
    return TestClient(
        create_app(settings, probes=[], dependencies=deps), raise_server_exceptions=False
    )


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def fixture(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@pytest.fixture
def open_client():
    """Auth disabled: the development setting. Serves the default fixture readers."""
    return make_client()


@pytest.fixture
def secured():
    """Auth required with a verifier, as it will be once Clerk is configured."""
    return make_client(auth="required", verifier=TokenVerifier())


@pytest.fixture
def unconfigured():
    """Auth required and nothing to verify with: the default a fresh deployment starts in."""
    return make_client(auth="required")
