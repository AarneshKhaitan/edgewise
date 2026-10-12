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

import psycopg

from app.core.logging import redact
from app.ingest.payload_store import PayloadStore


def digest_request(
    method: str,
    url: str,
    *,
    headers: Mapping[str, Any] | None = None,
    params: Mapping[str, Any] | None = None,
) -> bytes:
    """SHA-256 over the REDACTED request description.

    Metadata is redacted before persistence (SEC-07), and the digest is taken over the redacted
    form: the only ordering that satisfies SEC-07 without making the digest unverifiable. Two
    requests differing only in a credential therefore share a digest, and the digest can be
    recomputed later from what was stored, without the secret.
    """
    canonical = {
        "method": method.upper(),
        "url": url,
        "headers": redact({k.lower(): v for k, v in (headers or {}).items()}),
        "params": redact(dict(params or {})),
    }
    blob = json.dumps(canonical, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(blob.encode("utf-8")).digest()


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
        "INSERT INTO poll_responses (attempt_id, session_id, is_ok, received_at, body_sha256, "
        "payload_ref, content_encoding) VALUES (%s, %s, true, %s, %s, %s, %s) RETURNING id",
        (attempt_id, session_id, received_at, stored.digest, stored.ref, content_encoding),
    ).fetchone()[0]
