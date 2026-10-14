"""Capture-session requests: the dashboard's one way to start a session (revision 2.14 row 5).

The API records a request through one granted procedure and reads the queue back; it never plans,
opens or runs a session itself -- the capture worker does (`app.ingest.capture_requests`). A second
request while one is open is refused by the database's one-open index, not by a check here that two
API processes could race past. Fixture mode serves the recorded fixture list and refuses writes.
The Postgres store is app/ingest/capture_queue.py: the API's package holds no driver (A-9).
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from app.api.fixture_readers import DEFAULT_FIXTURES, load_fixture
from app.evaluation.commands import StoreUnavailable

RECENT = 10


class CaptureRequests(Protocol):
    async def recent(self) -> list[dict[str, Any]]: ...

    async def request(self, analyst: int, origin: str, minutes: int) -> dict[str, Any]: ...


def _ts(value: datetime | None) -> str | None:
    return None if value is None else value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


COLUMNS = (
    "id, origin, minutes, state, session_id, failure_reason, requested_at, started_at, finished_at"
)


def row_of(row: tuple) -> dict[str, Any]:
    rid, origin, minutes, state, session, reason, requested, started, finished = row
    return {
        "id": str(rid),
        "origin": origin,
        "minutes": minutes,
        "state": state,
        "session_id": None if session is None else str(session),
        "failure_reason": reason,
        "requested_at": _ts(requested),
        "started_at": _ts(started),
        "finished_at": _ts(finished),
    }


class FixtureCaptureRequests:
    def __init__(self, directory: Path | None = None):
        self._items = load_fixture(directory or DEFAULT_FIXTURES, "capture-requests.list.json")[
            "items"
        ]

    async def recent(self) -> list[dict[str, Any]]:
        return self._items

    async def request(self, analyst: int, origin: str, minutes: int) -> dict[str, Any]:
        raise StoreUnavailable("fixture mode serves no writes")
