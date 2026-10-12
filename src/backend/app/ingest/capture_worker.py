"""Scheduled raw-capture worker with an injected transport.

There is deliberately no concrete HTTP transport in this module. Live use requires an operator
supplied transport and a live-enabled schedule; tests use in-memory transports only.
"""

from __future__ import annotations

import logging
import math
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Protocol

import psycopg
from psycopg.types.json import Jsonb

from app.ingest.capture import (
    AttemptCeilingExceeded,
    create_attempt,
    digest_request,
    record_response,
)
from app.ingest.capture_config import CaptureConfig, VenueSchedule, validate_live_credentials
from app.ingest.payload_store import PayloadStore
from app.ingest.protocol import (
    Adapter,
    AdapterContext,
    AdapterError,
    RawResponse,
    RequestSpec,
    TransportError,
)
from app.ingest.retry_policy import should_retry
from app.ingest.session_lifecycle import activate_planned_session, seal_collection_session

log = logging.getLogger(__name__)


class LiveCaptureDisabled(RuntimeError):
    """No schedule or network transport may run until capture is explicitly enabled."""


class CaptureTransport(Protocol):
    def send(self, request: RequestSpec) -> RawResponse: ...


@dataclass(frozen=True)
class VenueRuntime:
    schedule: VenueSchedule
    provider_id: int
    venue_id: int
    adapter: Adapter
    context: AdapterContext


def _outcome(response: RawResponse) -> tuple[str, str | None]:
    if 200 <= response.status < 300:
        return "ok", None
    if response.status == 429:
        return "rate_limited", "http_429"
    if 400 <= response.status <= 599:
        return "http_error", "http_5xx" if response.status >= 500 else "http_4xx"
    if 300 <= response.status <= 399:
        return "http_error", "http_3xx"
    raise ValueError(f"unsupported HTTP status {response.status}")


def _retry_delay(
    response: RawResponse | None,
    minimum_seconds: int,
    current: datetime,
    retry_number: int = 0,
) -> float:
    """Honor Retry-After and bounded exponential backoff from the B13-configured floor."""
    configured = min(60.0, float(minimum_seconds) * (2 ** min(retry_number, 6)))
    if response is None:
        return configured
    retry_after = next(
        (value for key, value in response.headers.items() if key.lower() == "retry-after"),
        None,
    )
    if retry_after is None:
        return configured
    try:
        provider_delay = float(retry_after)
    except ValueError:
        try:
            retry_at = parsedate_to_datetime(retry_after)
        except (TypeError, ValueError, OverflowError):
            return configured
        if retry_at.tzinfo is None:
            retry_at = retry_at.replace(tzinfo=UTC)
        provider_delay = max(0.0, (retry_at - current).total_seconds())
    if not math.isfinite(provider_delay) or provider_delay < 0:
        return configured
    return max(configured, min(60.0, provider_delay))


def _write_result(
    conn: psycopg.Connection,
    *,
    attempt_id: int,
    session_id: int,
    outcome: str,
    completed_at: datetime,
    status: int | None,
    error_class: str | None,
    store: PayloadStore,
    response_headers: Mapping[str, str] | None = None,
    response_payload: tuple[bytes, str | None] | None = None,
) -> None:
    stored = None
    if response_payload is not None:
        # The write-once blob precedes the append-only result row, including for HTTP errors.
        payload = response_payload[0]
        blob = store.put(payload)
        stored = (blob.digest, blob.ref, response_payload[1])
    with conn.transaction():
        conn.execute(
            "INSERT INTO poll_attempt_results "
            "(attempt_id, session_id, outcome, completed_at, http_status, error_class, "
            "response_headers, response_sha256, response_payload_ref, response_content_encoding) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                attempt_id,
                session_id,
                outcome,
                completed_at,
                status,
                error_class,
                Jsonb(dict(response_headers or {})),
                stored[0] if stored else None,
                stored[1] if stored else None,
                stored[2] if stored else None,
            ),
        )


def run_scheduled_session(
    conn: psycopg.Connection,
    store: PayloadStore,
    *,
    session_id: int,
    config: CaptureConfig,
    runtimes: Sequence[VenueRuntime],
    transport: CaptureTransport,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    sleep: Callable[[float], None] = time.sleep,
    environ: Mapping[str, str] | None = None,
    stop_requested: Callable[[], bool] = lambda: False,
) -> None:
    """Poll independently scheduled venues until planned end, then drain and seal.

    Session-row locks serialize start, attempt-budget checks, and close. Provider failures are
    recorded per attempt and isolated per venue; raw parsing remains a separate repeatable step.
    """
    if not config.live_enabled:
        raise LiveCaptureDisabled("live capture is disabled by configuration")
    validate_live_credentials(config, environ)
    by_slug = {runtime.schedule.venue_slug: runtime for runtime in runtimes}
    if len(by_slug) != len(runtimes) or set(by_slug) != {
        schedule.venue_slug for schedule in config.schedules
    }:
        raise ValueError("each configured venue must have exactly one runtime")
    for schedule in config.schedules:
        runtime = by_slug[schedule.venue_slug]
        if (
            runtime.adapter.provider_slug != schedule.provider_slug
            or runtime.adapter.venue_slug != schedule.venue_slug
        ):
            raise ValueError("adapter identity does not match its configured provider/venue")

    with conn.transaction():
        session = conn.execute(
            "SELECT state, planned_start, planned_end FROM collection_sessions WHERE id = %s",
            (session_id,),
        ).fetchone()
        if session is None or session[0] != "planned":
            raise ValueError("scheduled capture requires an existing planned session")
        _, planned_start, planned_end = session
        if planned_end <= now():
            raise ValueError("scheduled capture window has already ended")

    while now() < planned_start and not stop_requested():
        sleep(min((planned_start - now()).total_seconds(), 1.0))
    if stop_requested():
        return
    with conn.transaction():
        _, planned_end = activate_planned_session(conn, session_id=session_id, opened_at=now())

    try:
        incomplete = False
        last_attempt: dict[str, datetime] = {}
        while now() < planned_end and not stop_requested():
            current = now()
            due = config.due(current, last_attempt)
            for schedule in due:
                runtime = by_slug[schedule.venue_slug]
                try:
                    requests = tuple(runtime.adapter.request_plan(runtime.context))
                except AdapterError as exc:
                    # Adapter failure is isolated to this venue; no request metadata is logged.
                    log.warning(
                        "request plan failed for venue %s (%s)",
                        schedule.venue_slug,
                        type(exc).__name__,
                    )
                    last_attempt[schedule.venue_slug] = current
                    continue

                for planned_request in requests:
                    request = replace(
                        planned_request,
                        headers={
                            **{
                                key: value
                                for key, value in planned_request.headers.items()
                                if key.lower() != "accept-encoding"
                            },
                            "Accept-Encoding": "identity",
                        },
                    )
                    for retry_number in range(config.max_retries_per_request + 1):
                        if now() >= planned_end or stop_requested():
                            break
                        try:
                            attempt_id = create_attempt(
                                conn,
                                session_id=session_id,
                                provider_id=runtime.provider_id,
                                venue_id=runtime.venue_id,
                                requested_at=now(),
                                request_digest=digest_request(
                                    request.method,
                                    request.url,
                                    headers=request.headers,
                                    params=request.params,
                                    body=request.body,
                                ),
                                max_attempts_per_session=config.max_attempts_per_session,
                            )
                        except AttemptCeilingExceeded:
                            break
                        try:
                            response = transport.send(request)
                        except (TimeoutError, OSError, TransportError) as exc:
                            # Transport exceptions are captured as timeout attempts, without
                            # logging exception text that might contain request credentials.
                            log.warning(
                                "transport failed for venue %s (%s)",
                                schedule.venue_slug,
                                type(exc).__name__,
                            )
                            response = None
                            outcome = "timeout"
                            error_class = (
                                exc.category
                                if isinstance(exc, TransportError)
                                else "timeout"
                                if isinstance(exc, TimeoutError)
                                else "transport_failure"
                            )
                            status = None
                        else:
                            outcome, error_class = _outcome(response)
                            status = response.status
                        _write_result(
                            conn,
                            attempt_id=attempt_id,
                            session_id=session_id,
                            outcome=outcome,
                            completed_at=now(),
                            status=status,
                            error_class=error_class,
                            store=store,
                            response_headers=response.headers if response is not None else None,
                            response_payload=(response.body, response.content_encoding)
                            if response is not None
                            else None,
                        )
                        if outcome == "ok" and response is not None:
                            with conn.transaction():
                                record_response(
                                    conn,
                                    store,
                                    attempt_id=attempt_id,
                                    session_id=session_id,
                                    received_at=response.received_at,
                                    body=response.body,
                                    content_encoding=response.content_encoding,
                                )
                            break
                        if not should_retry(
                            outcome=outcome,
                            error_class=error_class,
                            retry_number=retry_number,
                            max_retries=config.max_retries_per_request,
                        ):
                            break
                        delay = _retry_delay(
                            response, schedule.retry_backoff_seconds, now(), retry_number
                        )
                        if now() + timedelta(seconds=delay) >= planned_end:
                            break
                        sleep(delay)
                    if now() >= planned_end or stop_requested():
                        break
                last_attempt[schedule.venue_slug] = current

            with conn.transaction():
                ceiling_reached = conn.execute(
                    "SELECT count(*) >= %s FROM poll_attempts WHERE session_id = %s",
                    (config.max_attempts_per_session, session_id),
                ).fetchone()[0]
            if ceiling_reached or now() >= planned_end:
                incomplete = bool(ceiling_reached)
                break
            next_due = min(
                (
                    last_attempt.get(item.venue_slug, current)
                    + timedelta(seconds=item.cadence_seconds)
                    for item in config.schedules
                ),
                default=planned_end,
            )
            sleep(
                max(
                    0.0,
                    min((next_due - now()).total_seconds(), (planned_end - now()).total_seconds()),
                )
            )

        incomplete = incomplete or stop_requested()
        with conn.transaction():
            seal_collection_session(
                conn,
                session_id=session_id,
                sealed_at=now(),
                drain_outcome="incomplete" if incomplete else "complete",
            )
    except KeyboardInterrupt:
        with conn.transaction():
            seal_collection_session(
                conn,
                session_id=session_id,
                sealed_at=now(),
                drain_outcome="incomplete",
            )
        raise
    except Exception as exc:
        with conn.transaction():
            state = conn.execute(
                "SELECT state FROM collection_sessions WHERE id = %s FOR UPDATE", (session_id,)
            ).fetchone()
            if state and state[0] in {"active", "closing", "draining"}:
                conn.execute(
                    "UPDATE collection_sessions SET state = 'failed', failure_reason = %s "
                    "WHERE id = %s",
                    (f"capture worker failed ({type(exc).__name__})", session_id),
                )
        raise
