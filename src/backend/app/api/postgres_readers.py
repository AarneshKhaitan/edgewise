"""Postgres-backed readers. Wave 1 has one: sessions, the only relation that exists to read.

It implements the same SessionReader protocol as the fixture reader, with the same ordering and
the same payload shapes, so swapping it in (EDGEWISE_SESSION_READER=postgres) changes no route
(wave-exit criterion C-1). Read-only: SELECTs against collection_sessions and the
session_capture_counts view; nothing here can open, close or seal a session.

psycopg runs in a worker thread: its async mode needs a selector event loop, which Windows' default
lacks, and the readiness probe already works this way.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

import psycopg

from app.api.errors import ReaderUnavailable
from app.api.pagination import Key
from app.api.readers import Page

ID_WIDTH = 20  # ids are bigints; zero-padding makes string order equal numeric order in cursors

SESSION_COLUMNS = (
    "id, state, planned_start, planned_end, opened_at, closed_at, sealed_at, "
    "drain_outcome, failure_reason"
)


def _ts(value: datetime | None) -> str | None:
    return None if value is None else value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _session(row: tuple) -> dict[str, Any]:
    (sid, state, planned_start, planned_end, opened, closed, sealed, drain, reason) = row
    return {
        "id": str(sid),
        "state": state,
        "planned_start": _ts(planned_start),
        "planned_end": _ts(planned_end),
        "opened_at": _ts(opened),
        "closed_at": _ts(closed),
        "sealed_at": _ts(sealed),
        "drain_outcome": drain,
        "failure_reason": reason,
    }


def _key(session: dict[str, Any]) -> Key:
    return (session["planned_start"], session["id"].zfill(ID_WIDTH))


BIGINT_MAX = 9223372036854775807


class PostgresSessionReader:
    # Sessions are durable rows ordered by a keyset, so a cursor cannot go stale the way a replaced
    # in-memory dataset can: a constant epoch is the honest value.
    epoch = "postgres-sessions-v1"

    def __init__(self, database_url: str):
        self._url = database_url.replace("postgresql+psycopg://", "postgresql://", 1)

    def _connect(self) -> psycopg.Connection:
        try:
            return psycopg.connect(self._url, connect_timeout=2)
        except psycopg.Error as exc:
            raise ReaderUnavailable(type(exc).__name__) from None

    def _page(self, after: Key | None, limit: int) -> Page:
        where, params = "", {"n": limit + 1}
        if after is not None:
            where = "WHERE (planned_start, id) < (%(ts)s, %(id)s)"
            try:
                params |= {"ts": datetime.fromisoformat(after[0]), "id": int(after[1])}
            except ValueError:
                raise ReaderUnavailable("bad cursor key") from None
        sql = (
            f"SELECT {SESSION_COLUMNS} FROM collection_sessions {where} "
            "ORDER BY planned_start DESC, id DESC LIMIT %(n)s"
        )
        try:
            with self._connect() as conn:
                rows = conn.execute(sql, params).fetchall()
        except psycopg.Error as exc:
            raise ReaderUnavailable(type(exc).__name__) from None
        sessions = [_session(r) for r in rows]
        chunk = sessions[:limit]
        return Page(chunk, _key(chunk[-1]) if len(sessions) > limit else None)

    def _get(self, session_id: str) -> dict[str, Any] | None:
        # A bigint reaches 9223372036854775807, which is 19 digits, so rejecting every
        # 19-digit id refused ids the database can legitimately hold. Bound by value.
        if not session_id.isdigit() or int(session_id) > BIGINT_MAX:
            return None  # not an id we could have issued: no such session
        try:
            with self._connect() as conn:
                row = conn.execute(
                    f"SELECT {SESSION_COLUMNS} FROM collection_sessions WHERE id = %s",
                    (int(session_id),),
                ).fetchone()
                if row is None:
                    return None
                counts = conn.execute(
                    "SELECT attempts, results, responses, failed_results, no_result_at_seal "
                    "FROM session_capture_counts WHERE session_id = %s",
                    (int(session_id),),
                ).fetchone()
        except psycopg.Error as exc:
            raise ReaderUnavailable(type(exc).__name__) from None
        attempts, results, responses, failed, no_result = counts
        return {
            "session": _session(row),
            "counts": {
                "attempts": attempts,
                "results": results,
                "responses": responses,
                "failed_results": failed,
                "no_result_at_seal": no_result,
            },
        }

    async def page(self, *, after: Key | None, limit: int) -> Page:
        return await asyncio.to_thread(self._page, after, limit)

    async def get(self, session_id: str) -> dict[str, Any] | None:
        return await asyncio.to_thread(self._get, session_id)
