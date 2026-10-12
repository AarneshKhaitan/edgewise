"""Raw-capture write helpers: the request digest and the bytes-before-commit response write.

No provider is contacted here. These are the storage-side halves of an adapter call, so that
the ordering rules of Record 3.6 are code and not a convention a future adapter must remember.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from datetime import datetime
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import psycopg

from app.core.logging import REDACTED, redact
from app.ingest.payload_store import PayloadStore


class AttemptCeilingExceeded(RuntimeError):
    """A session has exhausted the B13 attempt ceiling."""


def redact_url(url: str) -> str:
    """Redact sensitive query parameters, keeping everything else byte-identical.

    Headers and explicit params were redacted while the URL went in raw, so a provider that
    takes its key in the query string -- `?api_key=...`, a signed `token`, a `sig` -- put the
    secret into the persisted digest and made two requests differing only in a credential
    produce different digests. Both are SEC-07 failures: the digest is meant to be
    recomputable from what was stored, without the secret.
    """
    parts = urlsplit(url)
    if not parts.query:
        return url
    pairs = parse_qsl(parts.query, keep_blank_values=True)
    # redact() decides what is sensitive, so the definition lives in one place.
    safe = [(k, REDACTED if redact("x", k) is REDACTED else v) for k, v in pairs]
    return urlunsplit(parts._replace(query=urlencode(safe)))


def digest_request(
    method: str,
    url: str,
    *,
    headers: Mapping[str, Any] | None = None,
    params: Mapping[str, Any] | None = None,
    body: bytes | None = None,
) -> bytes:
    """SHA-256 over the REDACTED request description.

    Metadata is redacted before persistence (SEC-07), and the digest is taken over the redacted
    form: the only ordering that satisfies SEC-07 without making the digest unverifiable. Two
    requests differing only in a credential therefore share a digest, and the digest can be
    recomputed later from what was stored, without the secret.
    """
    canonical = {
        "method": method.upper(),
        "url": redact_url(url),
        "headers": redact({k.lower(): v for k, v in (headers or {}).items()}),
        "params": redact(dict(params or {})),
    }
    if body is not None:
        # Batch-query bodies carry public identifiers only; bodiless digests are unchanged.
        canonical["body_sha256"] = hashlib.sha256(body).hexdigest()
    blob = json.dumps(canonical, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(blob.encode("utf-8")).digest()


def create_attempt(
    conn: psycopg.Connection,
    *,
    session_id: int,
    provider_id: int,
    venue_id: int,
    requested_at: datetime,
    request_digest: bytes,
    max_attempts_per_session: int,
) -> int:
    """Serialize claims on the session row before enforcing its configured attempt ceiling."""
    if max_attempts_per_session <= 0:
        raise ValueError("max_attempts_per_session must be positive")
    with conn.transaction():
        session = conn.execute(
            "SELECT state FROM collection_sessions WHERE id = %s FOR UPDATE", (session_id,)
        ).fetchone()
        if session is None or session[0] != "active":
            raise ValueError("attempt creation requires an active session")
        attempts = conn.execute(
            "SELECT count(*) FROM poll_attempts WHERE session_id = %s", (session_id,)
        ).fetchone()[0]
        if attempts >= max_attempts_per_session:
            raise AttemptCeilingExceeded(
                f"session {session_id} reached its {max_attempts_per_session}-attempt ceiling"
            )
        return conn.execute(
            "INSERT INTO poll_attempts "
            "(session_id, provider_id, venue_id, requested_at, request_digest) "
            "VALUES (%s, %s, %s, %s, %s) RETURNING id",
            (session_id, provider_id, venue_id, requested_at, request_digest),
        ).fetchone()[0]


def record_response(
    conn: psycopg.Connection,
    store: PayloadStore,
    *,
    attempt_id: int,
    session_id: int,
    received_at: datetime | str,
    body: bytes,
    content_encoding: str | None = None,
) -> int:
    """Persist a response body and its row; returns the response id. The caller commits.

    Order is the contract: the bytes reach the store FIRST, then the row is inserted. If the
    insert is refused (session sealed, outcome not ok, ...) or the commit later fails, the
    result is an orphan blob -- harmless and collectable. Doing it the other way round would
    risk committing a reference to bytes that were never written.
    """
    stored = store.put(body)  # 1. bytes, before any database write
    return conn.execute(  # 2. the row, inside the caller's transaction
        "INSERT INTO poll_responses "
        "(attempt_id, session_id, venue_id, is_ok, received_at, body_sha256, payload_ref, "
        "content_encoding) SELECT %s, %s, venue_id, true, %s, %s, %s, %s "
        "FROM poll_attempts WHERE id = %s RETURNING id",
        (
            attempt_id,
            session_id,
            received_at,
            stored.digest,
            stored.ref,
            content_encoding,
            attempt_id,
        ),
    ).fetchone()[0]
