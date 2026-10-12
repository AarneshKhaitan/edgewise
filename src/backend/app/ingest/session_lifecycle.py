"""Atomic lifecycle transitions shared by the raw-capture workers."""

from __future__ import annotations

from datetime import datetime

import psycopg


class SessionActivationError(RuntimeError):
    """The worker did not win activation of the configured planned session."""


def seal_collection_session(
    conn: psycopg.Connection,
    *,
    session_id: int,
    sealed_at: datetime,
    drain_outcome: str,
) -> None:
    """Close, drain and seal through the legal transition sequence."""
    if drain_outcome not in {"complete", "incomplete"}:
        raise ValueError("drain outcome must be complete or incomplete")
    current = conn.execute(
        "SELECT state FROM collection_sessions WHERE id=%s FOR UPDATE", (session_id,)
    ).fetchone()
    if current is None or current[0] not in {"active", "closing", "draining"}:
        raise RuntimeError("only an active capture session can be drained and sealed")
    state = current[0]
    if state == "active":
        conn.execute(
            "UPDATE collection_sessions SET state='closing', closed_at=%s WHERE id=%s",
            (sealed_at, session_id),
        )
        state = "closing"
    if state == "closing":
        conn.execute("UPDATE collection_sessions SET state='draining' WHERE id=%s", (session_id,))
    conn.execute(
        "UPDATE collection_sessions SET state='sealed', sealed_at=%s, drain_outcome=%s WHERE id=%s",
        (sealed_at, drain_outcome, session_id),
    )


def activate_planned_session(
    conn: psycopg.Connection, *, session_id: int, opened_at: datetime
) -> tuple[datetime, datetime]:
    """Atomically claim one planned session and return its immutable window.

    The guarded UPDATE is the sole activation decision. Concurrent workers serialize on the
    session row; exactly one receives a row from RETURNING and may proceed to create attempts.
    """
    row = conn.execute(
        "UPDATE collection_sessions SET state='active', opened_at=%s "
        "WHERE id=%s AND state='planned' AND planned_start <= %s AND planned_end > %s "
        "RETURNING planned_start, planned_end",
        (opened_at, session_id, opened_at, opened_at),
    ).fetchone()
    if row is None:
        raise SessionActivationError("worker did not win planned-session activation")
    return row[0], row[1]
