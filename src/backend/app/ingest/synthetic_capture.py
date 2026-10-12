"""Fixture-only capture path for G1b-syn.

This module accepts already retained fixture responses and has no HTTP client or provider
credentials. It writes the Wave 1 raw rows; repeated venue calls may append to one active session,
and the final call seals it. Parsing is a separate operation over committed payloads so a parser
failure cannot erase raw evidence.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

import psycopg

from app.ingest.capture import create_attempt, digest_request, record_response
from app.ingest.payload_store import PayloadStore
from app.ingest.protocol import (
    Adapter,
    AdapterContext,
    ParsedMarket,
    RawResponse,
    RequestSpec,
)


@dataclass(frozen=True)
class CapturedResponse:
    response_id: int
    request: RequestSpec
    status: int


def capture_fixture_session(
    conn: psycopg.Connection,
    store: PayloadStore,
    *,
    session_id: int,
    provider_id: int,
    venue_id: int,
    adapter: Adapter,
    context: AdapterContext,
    responses: Mapping[str, RawResponse],
    seal_session: bool = True,
    session_attempt_ceiling: int | None = None,
) -> tuple[CapturedResponse, ...]:
    """Capture fixture responses for one venue and optionally seal the shared session.

    All response bytes are written to the content-addressed store before their response rows.
    The DB transaction is atomic; if a later write fails, any already written bytes are harmless
    orphans. No parse or mapping result is written here.
    """
    plan = tuple(adapter.request_plan(context))
    missing = [request.request_id for request in plan if request.request_id not in responses]
    if missing:
        raise ValueError(f"fixture response missing for request(s): {', '.join(missing)}")
    if len({request.request_id for request in plan}) != len(plan):
        raise ValueError("adapter request ids must be unique within a plan")

    captured: list[CapturedResponse] = []
    with conn.transaction():
        provider = conn.execute(
            "SELECT slug FROM providers WHERE id = %s", (provider_id,)
        ).fetchone()
        if provider is None or provider[0] != adapter.provider_slug:
            raise ValueError("fixture provider id does not match the adapter identity")
        venue = conn.execute(
            "SELECT slug FROM venues WHERE id = %s AND provider_id = %s",
            (venue_id, provider_id),
        ).fetchone()
        if venue is None or venue[0] != adapter.venue_slug:
            raise ValueError("fixture venue id does not match the adapter identity")
        state = conn.execute(
            "SELECT state FROM collection_sessions WHERE id = %s FOR UPDATE", (session_id,)
        ).fetchone()
        if state is None or state[0] not in {"planned", "active"}:
            raise ValueError("fixture capture requires a planned or active session")

        opened_at = datetime.now(UTC)
        if state[0] == "planned":
            conn.execute(
                "UPDATE collection_sessions SET state = 'active', opened_at = %s WHERE id = %s",
                (opened_at, session_id),
            )
        for request in plan:
            response = responses[request.request_id]
            requested_at = datetime.now(UTC)
            request_digest = digest_request(
                request.method,
                request.url,
                headers=request.headers,
                params=request.params,
            )
            attempt_id = create_attempt(
                conn,
                session_id=session_id,
                provider_id=provider_id,
                venue_id=venue_id,
                requested_at=requested_at,
                request_digest=request_digest,
                max_attempts_per_session=session_attempt_ceiling or len(plan),
            )

            completed_at = datetime.now(UTC)
            if 200 <= response.status < 300:
                outcome, error_class = "ok", None
            elif response.status == 429:
                outcome, error_class = "rate_limited", "http_429"
            elif 400 <= response.status <= 599:
                outcome = "http_error"
                error_class = "http_5xx" if response.status >= 500 else "http_4xx"
            else:
                raise ValueError(f"fixture returned unsupported HTTP status {response.status}")

            conn.execute(
                "INSERT INTO poll_attempt_results "
                "(attempt_id, session_id, outcome, completed_at, http_status, error_class) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (
                    attempt_id,
                    session_id,
                    outcome,
                    completed_at,
                    response.status,
                    error_class,
                ),
            )
            if outcome == "ok":
                response_id = record_response(
                    conn,
                    store,
                    attempt_id=attempt_id,
                    session_id=session_id,
                    received_at=response.received_at,
                    body=response.body,
                    content_encoding=response.content_encoding,
                )
                captured.append(CapturedResponse(response_id, request, response.status))

        if seal_session:
            closed_at = datetime.now(UTC)
            conn.execute(
                "UPDATE collection_sessions SET state = 'closing', closed_at = %s WHERE id = %s",
                (closed_at, session_id),
            )
            conn.execute(
                "UPDATE collection_sessions SET state = 'draining' WHERE id = %s", (session_id,)
            )
            conn.execute(
                "UPDATE collection_sessions SET state = 'sealed', sealed_at = %s, "
                "drain_outcome = 'complete' WHERE id = %s",
                (datetime.now(UTC), session_id),
            )
    return tuple(captured)


def parse_captured_response(
    conn: psycopg.Connection,
    store: PayloadStore,
    *,
    adapter: Adapter,
    captured: CapturedResponse,
) -> tuple[ParsedMarket, ...]:
    """Parse a committed response artefact; safe to repeat for parser-version changes."""
    row = conn.execute(
        "SELECT r.received_at, r.payload_ref, r.content_encoding "
        "FROM poll_responses r WHERE r.id = %s",
        (captured.response_id,),
    ).fetchone()
    if row is None:
        raise LookupError(f"captured response {captured.response_id} does not exist")
    received_at, payload_ref, content_encoding = row
    response = RawResponse(
        status=captured.status,
        received_at=received_at,
        response_url=captured.request.url,
        headers={},
        body=store.read(payload_ref),
        content_encoding=content_encoding,
    )
    return adapter.parse_response(captured.request, response)
