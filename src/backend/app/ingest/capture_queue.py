"""The capture queue's Postgres side, as the API uses it (revision 2.14 row 5).

Outside app/api, like app/evaluation/commands.py: the API's own package holds no database driver
(A-9). It reads the queue and records a request through one granted procedure,
`request_capture_session`; nothing here inserts, updates or deletes a row.
"""

from __future__ import annotations

import asyncio
from typing import Any

import psycopg

from app.api.capture_requests import COLUMNS, RECENT, row_of
from app.evaluation.commands import Refused, StoreUnavailable


class PostgresCaptureRequests:
    def __init__(self, database_url: str):
        self._url = database_url.replace("postgresql+psycopg://", "postgresql://", 1)

    def _connect(self) -> psycopg.Connection:
        try:
            return psycopg.connect(self._url, connect_timeout=2, autocommit=True)
        except psycopg.OperationalError as exc:
            raise StoreUnavailable(type(exc).__name__) from None

    def _recent(self) -> list[dict[str, Any]]:
        try:
            with self._connect() as conn:
                rows = conn.execute(
                    f"SELECT {COLUMNS} FROM capture_requests ORDER BY id DESC LIMIT %s", (RECENT,)
                ).fetchall()
        except psycopg.Error as exc:
            raise StoreUnavailable(type(exc).__name__) from None
        return [row_of(r) for r in rows]

    def _request(self, analyst: int, origin: str, minutes: int) -> dict[str, Any]:
        try:
            with self._connect() as conn:
                rid = conn.execute(
                    "SELECT request_capture_session(%s, %s, %s)", (analyst, origin, minutes)
                ).fetchone()[0]
                row = conn.execute(
                    f"SELECT {COLUMNS} FROM capture_requests WHERE id = %s", (rid,)
                ).fetchone()
        except psycopg.errors.UniqueViolation:
            raise Refused(
                "conflict", "A capture session is already requested or running."
            ) from None
        except psycopg.Error as exc:
            raise StoreUnavailable(type(exc).__name__) from None
        return row_of(row)

    async def recent(self) -> list[dict[str, Any]]:
        return await asyncio.to_thread(self._recent)

    async def request(self, analyst: int, origin: str, minutes: int) -> dict[str, Any]:
        return await asyncio.to_thread(self._request, analyst, origin, minutes)
