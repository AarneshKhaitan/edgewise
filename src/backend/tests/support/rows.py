"""Row builders for the raw-capture tests. They only issue INSERT/UPDATE; any guard in force is
the guard under test, so nothing here bypasses or replaces it."""

from __future__ import annotations

import hashlib
import itertools
import uuid

import psycopg

T0, T1, T2 = "2026-10-09T08:00Z", "2026-10-09T09:00Z", "2026-10-09T09:01Z"
_counter = itertools.count(1)

# state -> (columns that must be set to be in that state)
STATE_FIELDS = {
    "planned": {},
    "active": {"opened_at": T0},
    "closing": {"opened_at": T0, "closed_at": T1},
    "draining": {"opened_at": T0, "closed_at": T1},
    "sealed": {"opened_at": T0, "closed_at": T1, "sealed_at": T2, "drain_outcome": "complete"},
    "failed": {"opened_at": T0, "failure_reason": "capture integrity could not be established"},
}
# The legal path to each state.
PATH = {
    "planned": ["planned"],
    "active": ["planned", "active"],
    "closing": ["planned", "active", "closing"],
    "draining": ["planned", "active", "closing", "draining"],
    "sealed": ["planned", "active", "closing", "draining", "sealed"],
    "failed": ["planned", "active", "failed"],
}


def sha(data: bytes) -> bytes:
    return hashlib.sha256(data).digest()


def ref_of(digest: bytes) -> str:
    return "sha256:" + digest.hex()


def new_session(conn: psycopg.Connection, state: str = "planned") -> int:
    """Create a session in `state`, walking the legal path so a trigger in force is satisfied."""
    sid = conn.execute(
        "INSERT INTO collection_sessions (state, planned_start, planned_end) "
        "VALUES ('planned', %s, %s) RETURNING id",
        (T0, T1),
    ).fetchone()[0]
    for step in PATH[state][1:]:
        advance(conn, sid, step)
    return sid


def advance(conn: psycopg.Connection, sid: int, to: str, **overrides) -> None:
    cols = {"state": to, **STATE_FIELDS[to], **overrides}
    sets = ", ".join(f"{c} = %s" for c in cols)
    conn.execute(f"UPDATE collection_sessions SET {sets} WHERE id = %s", [*cols.values(), sid])


def new_provider(conn: psycopg.Connection) -> int:
    n = uuid.uuid4().hex[:10]
    provider_id = conn.execute(
        "INSERT INTO providers (slug, display_name, domain) VALUES (%s, %s, %s) RETURNING id",
        (f"prov-{n}", f"Provider {n}", f"domain-{n}"),
    ).fetchone()[0]
    if _venues_exist(conn):
        new_venue(conn, provider_id)
    return provider_id


def _venues_exist(conn: psycopg.Connection) -> bool:
    return conn.execute("SELECT to_regclass('public.venues') IS NOT NULL").fetchone()[0]


def new_venue(
    conn: psycopg.Connection, provider_id: int, *, failure_domain: str | None = None
) -> int:
    """Create a disposable test venue; this is not approved provider configuration."""
    if not _venues_exist(conn):
        raise RuntimeError("venues are available only from migration 0006")
    provider_slug = conn.execute(
        "SELECT slug FROM providers WHERE id = %s", (provider_id,)
    ).fetchone()[0]
    return conn.execute(
        "INSERT INTO venues (provider_id, slug, display_name, failure_domain, b1_reference, created_at) "
        "VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
        (
            provider_id,
            f"test-venue-{provider_slug}",
            f"Test venue for {provider_slug}",
            failure_domain or f"test-domain-{provider_id}",
            "synthetic-test-only",
            T0,
        ),
    ).fetchone()[0]


def new_attempt(conn: psycopg.Connection, sid: int, pid: int) -> int:
    digest = sha(f"request-{next(_counter)}".encode())
    if _venues_exist(conn):
        venue = conn.execute("SELECT id FROM venues WHERE provider_id = %s", (pid,)).fetchone()
        venue_id = venue[0] if venue else new_venue(conn, pid)
        return conn.execute(
            "INSERT INTO poll_attempts (session_id, provider_id, venue_id, requested_at, request_digest) "
            "VALUES (%s, %s, %s, %s, %s) RETURNING id",
            (sid, pid, venue_id, T0, digest),
        ).fetchone()[0]
    return conn.execute(
        "INSERT INTO poll_attempts (session_id, provider_id, requested_at, request_digest) "
        "VALUES (%s, %s, %s, %s) RETURNING id",
        (sid, pid, T0, digest),
    ).fetchone()[0]


# outcome -> (http_status, error_class) that satisfies the status rule
OUTCOME_FIELDS = {
    "ok": (200, None),
    "timeout": (None, "timeout"),
    "http_error": (503, "http_5xx"),
    "rate_limited": (429, "http_429"),
}


def new_result(
    conn: psycopg.Connection, aid: int, sid: int, outcome: str = "ok", **overrides
) -> None:
    status, error_class = OUTCOME_FIELDS[outcome]
    cols = {
        "attempt_id": aid,
        "session_id": sid,
        "outcome": outcome,
        "completed_at": T1,
        "http_status": status,
        "error_class": error_class,
        **overrides,
    }
    names = ", ".join(cols)
    marks = ", ".join(["%s"] * len(cols))
    conn.execute(
        f"INSERT INTO poll_attempt_results ({names}) VALUES ({marks})", list(cols.values())
    )


def new_response(
    conn: psycopg.Connection, aid: int, sid: int, body: bytes | None = None, **overrides
) -> int:
    body = body if body is not None else f"payload-{next(_counter)}".encode()
    digest = sha(body)
    cols = {
        "attempt_id": aid,
        "session_id": sid,
        "is_ok": True,
        "received_at": T1,
        "body_sha256": digest,
        "payload_ref": ref_of(digest),
        **overrides,
    }
    if _venues_exist(conn):
        cols["venue_id"] = conn.execute(
            "SELECT venue_id FROM poll_attempts WHERE id = %s", (aid,)
        ).fetchone()[0]
    names = ", ".join(cols)
    marks = ", ".join(["%s"] * len(cols))
    return conn.execute(
        f"INSERT INTO poll_responses ({names}) VALUES ({marks}) RETURNING id", list(cols.values())
    ).fetchone()[0]


def full_ok_capture(conn: psycopg.Connection, sid: int, pid: int) -> int:
    """An attempt with an ok result and its response."""
    aid = new_attempt(conn, sid, pid)
    new_result(conn, aid, sid, "ok")
    new_response(conn, aid, sid)
    return aid
