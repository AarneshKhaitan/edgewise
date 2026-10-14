"""The capture worker: runs the bounded sessions administrators request from the dashboard.

WAVE-04-ACCEPTANCE revision 2.14 row 5. The API only records a request (one granted procedure); this
worker claims it, plans the session, attaches it to the request, and runs the same path as the
operator runbook's L2 -- capture, seal, derive, detect under the approved live policy, finalize --
with the detector queueing explanations when EDGEWISE_DETECT_QUEUE_EXPLANATIONS=1, so the
explanation worker explains each new episode. One request runs at a time.

A `live` request calls the venues' public APIs, so the worker runs one only when the operator
started it with EDGEWISE_CAPTURE_ALLOW_LIVE=1; otherwise the request fails with that reason and no
call is made. A `demo` request runs over the demo mapping with simulated order books
(`demo_world`) and makes no network call; it never touches the FOMC markets.
A failure reason is one of a fixed set of sentences: exception text never reaches the dashboard.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from pathlib import Path

import psycopg

from app.core.config import Settings
from app.ingest.demo_world import (
    DEMO_MAPPING,
    DEMO_POLICY,
    DemoWorldTransport,
    demo_rotation,
    load_demo_mapping,
    seed_demo_mapping,
)
from app.ingest.live_session import REPO_ROOT, PolicyRefused, run_bounded_session
from app.ingest.venue_probe import PROBE_EVERY_SECONDS, probe_all

POLICY = REPO_ROOT / "config" / "wave4" / "live-policy-v2.json"
MAPPING = REPO_ROOT / "config" / "wave2" / "fomc-2026-10-mapping-v1.json"
POLL_SECONDS = 2.0

LIVE_DISABLED = "Live capture is not enabled on the capture worker."
POLICY_REFUSED = "The approved policy and mapping do not match."
SESSION_FAILED = "The session stopped with an error; see the capture worker's log."


def chosen_demo_markets() -> set[str] | None:
    """EDGEWISE_DEMO_DIVERGE: comma-separated demo market slugs that disagree in every demo session
    this worker runs, instead of the rotation. An operator setting for regenerating one market."""
    raw = os.environ.get("EDGEWISE_DEMO_DIVERGE", "").strip()
    return {slug.strip() for slug in raw.split(",") if slug.strip()} if raw else None


def _finish(url: str, request_id: int, reason: str | None) -> None:
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("SELECT finish_capture_request(%s, %s)", (request_id, reason))


def _attach(url: str, request_id: int, session_id: int) -> None:
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("SELECT attach_capture_session(%s, %s)", (request_id, session_id))


def claim(url: str) -> tuple[int, str, int] | None:
    with psycopg.connect(url, autocommit=True) as conn:
        row = conn.execute("SELECT id, origin, minutes FROM claim_capture_request()").fetchone()
    return None if row is None else (int(row[0]), str(row[1]), int(row[2]))


def handle(
    settings: Settings,
    request: tuple[int, str, int],
    *,
    allow_live: bool,
    log,
    stop_requested: Callable[[], bool] = lambda: False,
    policy_path: Path = POLICY,
    mapping_path: Path = MAPPING,
    run=run_bounded_session,
) -> str | None:
    """Run one claimed request to its end; returns the failure reason recorded, or None."""
    assert settings.database_url and settings.blob_uri
    url = settings.database_url.replace("postgresql+psycopg://", "postgresql://", 1)
    request_id, origin, minutes = request
    transport = None
    reason: str | None = None
    if origin == "live" and not allow_live:
        reason = LIVE_DISABLED
    elif origin == "demo":
        mapping = load_demo_mapping()
        with psycopg.connect(url) as conn:
            seed_demo_mapping(conn, mapping)
        transport = DemoWorldTransport(
            mapping, rotation=demo_rotation(url), diverging=chosen_demo_markets()
        )
        policy_path, mapping_path = DEMO_POLICY, DEMO_MAPPING
    if reason is None:
        try:
            result = run(
                settings,
                policy_path=policy_path,
                mapping_path=str(mapping_path),
                minutes=minutes,
                origin=origin,
                transport=transport,
                on_planned=lambda session_id: _attach(url, request_id, session_id),
                stop_requested=stop_requested,
            )
            log.info(
                "capture.request_done",
                request=request_id,
                origin=origin,
                session=result["session_id"],
                claimed=result["detected"]["claimed"],
            )
        except PolicyRefused:
            reason = POLICY_REFUSED
        except Exception as exc:  # noqa: BLE001 - recorded on the request; the worker carries on
            log.info("capture.request_failed", request=request_id, error=type(exc).__name__)
            reason = SESSION_FAILED
    _finish(url, request_id, reason)
    return reason


def run_capture_requests(
    settings: Settings,
    *,
    allow_live: bool,
    stop_requested: Callable[[], bool],
    log,
    poll_seconds: float = POLL_SECONDS,
    probe_every: float = PROBE_EVERY_SECONDS,
) -> None:
    if not settings.database_url or not settings.blob_uri:
        raise RuntimeError("the capture worker needs EDGEWISE_DATABASE_URL and EDGEWISE_BLOB_URI")
    url = settings.database_url.replace("postgresql+psycopg://", "postgresql://", 1)
    log.info("capture.ready", live=allow_live)
    last_probe = float("-inf")
    while not stop_requested():
        request = claim(url)
        if request is not None:
            handle(settings, request, allow_live=allow_live, log=log, stop_requested=stop_requested)
            continue
        # Revision 2.14 row 9: between sessions, and only when the venues may be called at all.
        if allow_live and time.monotonic() - last_probe >= probe_every:
            last_probe = time.monotonic()
            try:
                for result in probe_all(url):
                    log.info(
                        "capture.venue_probe",
                        venue=result.venue,
                        reachable=result.reachable,
                        failure=result.failure,
                    )
            except Exception as exc:  # noqa: BLE001 - a failed probe never stops the worker
                log.info("capture.venue_probe_failed", error=type(exc).__name__)
        deadline = time.monotonic() + poll_seconds
        while not stop_requested() and time.monotonic() < deadline:
            time.sleep(0.2)
