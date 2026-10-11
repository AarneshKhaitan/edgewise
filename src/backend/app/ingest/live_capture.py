"""Concurrent, one-shot live provider loops over the append-only capture primitives."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Protocol

import psycopg

from app.ingest.capture import (
    AttemptCeilingExceeded,
    create_attempt,
    digest_request,
    record_response,
)
from app.ingest.capture_config import CaptureConfig, validate_live_credentials
from app.ingest.capture_worker import VenueRuntime, _outcome, _retry_delay, _write_result
from app.ingest.payload_store import PayloadStore
from app.ingest.protocol import AdapterError, RawResponse, RequestSpec, TransportError
from app.ingest.retry_policy import should_retry
from app.ingest.session_lifecycle import activate_planned_session, seal_collection_session

log = logging.getLogger(__name__)


class SyncTransport(Protocol):
    def send(self, request: RequestSpec) -> RawResponse: ...


def run_concurrent_live_session(
    database_url: str,
    store: PayloadStore,
    *,
    config: CaptureConfig,
    runtimes: Sequence[VenueRuntime],
    transport: SyncTransport,
    environ: Mapping[str, str] | None = None,
    stop_requested: Callable[[], bool] = lambda: False,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    sleep: Callable[[float], None] = time.sleep,
    health_hook: Callable[[str, datetime], None] | None = None,
) -> None:
    """Run independent cadence loops and drain in-flight requests before sealing one session."""
    if not config.live_enabled or config.active_session_id is None:
        raise ValueError("concurrent capture requires explicit live mode and active session id")
    validate_live_credentials(config, environ)
    by_slug = {runtime.schedule.venue_slug: runtime for runtime in runtimes}
    if len(by_slug) != len(runtimes) or set(by_slug) != {s.venue_slug for s in config.schedules}:
        raise ValueError("each configured venue must have exactly one runtime")
    for schedule in config.schedules:
        runtime = by_slug[schedule.venue_slug]
        if (
            runtime.adapter.provider_slug != schedule.provider_slug
            or runtime.adapter.venue_slug != schedule.venue_slug
        ):
            raise ValueError("adapter identity does not match configured provider/venue")

    session_id = config.active_session_id
    with psycopg.connect(database_url) as conn, conn.transaction():
        session = conn.execute(
            "SELECT state, planned_start, planned_end FROM collection_sessions WHERE id=%s",
            (session_id,),
        ).fetchone()
        if session is None or session[0] != "planned":
            raise ValueError("live capture requires an existing planned collection session")
        _, planned_start, planned_end = session
        if planned_end <= now():
            raise ValueError("configured collection session has ended")
    while now() < planned_start and not stop_requested():
        sleep(min(1.0, (planned_start - now()).total_seconds()))
    if stop_requested():
        return
    with psycopg.connect(database_url) as conn, conn.transaction():
        _, planned_end = activate_planned_session(conn, session_id=session_id, opened_at=now())

    def health(point: str) -> None:
        """Wave 3 §4.2 invocation points; health evaluation never stops capture."""
        if health_hook is None:
            return
        try:
            health_hook(point, now())
        except Exception as exc:  # noqa: BLE001 - recorded, not raised: capture is primary
            log.warning("health evaluation at %s failed (%s)", point, type(exc).__name__)

    health("session_start")

    draining = threading.Event()
    incomplete = threading.Event()

    def provider_loop(runtime: VenueRuntime) -> None:
        schedule = runtime.schedule
        due_at = now()
        while not draining.is_set() and not stop_requested() and now() < planned_end:
            delay = (due_at - now()).total_seconds()
            if delay > 0:
                sleep(min(delay, 0.25))
                continue
            if stop_requested():
                return
            try:
                request_plan = tuple(runtime.adapter.request_plan(runtime.context))
            except AdapterError as exc:
                log.warning(
                    "capture plan rejected for %s (%s)", schedule.venue_slug, type(exc).__name__
                )
                due_at = now() + timedelta(seconds=schedule.cadence_seconds)
                continue
            for planned_request in request_plan:
                for retry_number in range(config.max_retries_per_request + 1):
                    if draining.is_set() or stop_requested() or now() >= planned_end:
                        return
                    try:
                        with psycopg.connect(database_url) as conn:
                            attempt_id = create_attempt(
                                conn,
                                session_id=session_id,
                                provider_id=runtime.provider_id,
                                venue_id=runtime.venue_id,
                                requested_at=now(),
                                request_digest=digest_request(
                                    planned_request.method,
                                    planned_request.url,
                                    headers=planned_request.headers,
                                    params=planned_request.params,
                                    body=planned_request.body,
                                ),
                                max_attempts_per_session=config.max_attempts_per_session,
                            )
                    except AttemptCeilingExceeded:
                        incomplete.set()
                        draining.set()
                        return
                    try:
                        response = transport.send(planned_request)
                    except (TimeoutError, OSError, TransportError) as exc:
                        log.warning(
                            "capture transport failed for %s (%s)",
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
                    with psycopg.connect(database_url) as conn:
                        _write_result(
                            conn,
                            attempt_id=attempt_id,
                            session_id=session_id,
                            outcome=outcome,
                            completed_at=now(),
                            status=status,
                            error_class=error_class,
                            store=store,
                            response_headers=response.headers if response else None,
                            response_payload=(response.body, response.content_encoding)
                            if response
                            else None,
                        )
                        if response is not None and outcome == "ok":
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
                    if not should_retry(
                        outcome=outcome,
                        error_class=error_class,
                        retry_number=retry_number,
                        max_retries=config.max_retries_per_request,
                    ):
                        break
                    wait = _retry_delay(
                        response, schedule.retry_backoff_seconds, now(), retry_number
                    )
                    retry_end = min(planned_end, now() + timedelta(seconds=wait))
                    while now() < retry_end and not draining.is_set() and not stop_requested():
                        sleep(min(0.25, (retry_end - now()).total_seconds()))
            due_at = now() + timedelta(seconds=schedule.cadence_seconds)
            health("cycle_tick")
            with psycopg.connect(database_url) as conn, conn.transaction():
                attempts = conn.execute(
                    "SELECT count(*) FROM poll_attempts WHERE session_id=%s", (session_id,)
                ).fetchone()[0]
            if attempts >= config.max_attempts_per_session:
                incomplete.set()
                draining.set()
                return

    import concurrent.futures

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(runtimes)) as pool:
            futures = [pool.submit(provider_loop, runtime) for runtime in runtimes]
            try:
                while any(not future.done() for future in futures):
                    if stop_requested():
                        incomplete.set()
                        draining.set()
                    for future in futures:
                        if future.done():
                            try:
                                future.result()
                            except Exception:
                                draining.set()
                                raise
                    sleep(0.1)
                for future in futures:
                    future.result()
                if stop_requested():
                    incomplete.set()
            except KeyboardInterrupt:
                incomplete.set()
                draining.set()
                raise
        with psycopg.connect(database_url) as conn, conn.transaction():
            seal_collection_session(
                conn,
                session_id=session_id,
                sealed_at=now(),
                drain_outcome="incomplete" if incomplete.is_set() else "complete",
            )
        health("session_drain")
    except KeyboardInterrupt:
        draining.set()
        with psycopg.connect(database_url) as conn, conn.transaction():
            seal_collection_session(
                conn,
                session_id=session_id,
                sealed_at=now(),
                drain_outcome="incomplete",
            )
        raise
    except Exception as exc:
        draining.set()
        with psycopg.connect(database_url) as conn, conn.transaction():
            current = conn.execute(
                "SELECT state FROM collection_sessions WHERE id=%s FOR UPDATE", (session_id,)
            ).fetchone()
            if current and current[0] in {"active", "closing", "draining"}:
                conn.execute(
                    "UPDATE collection_sessions SET state='failed', failure_reason=%s WHERE id=%s",
                    (f"capture worker failed ({type(exc).__name__})", session_id),
                )
        raise
