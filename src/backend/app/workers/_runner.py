"""Shared lifecycle for the five non-API workers: start, idle until shutdown, stop, exit 0."""

from __future__ import annotations

import asyncio
import os
from decimal import Decimal, InvalidOperation

from app.core.config import load_settings
from app.core.logging import configure_logging
from app.core.privilege import assert_at_startup
from app.core.shutdown import ShutdownSignal


async def _run(component: str) -> int:
    settings = load_settings()  # fails fast
    assert_at_startup(settings)
    log = configure_logging(component, settings.log_level)
    shutdown = ShutdownSignal()
    shutdown.install()
    log.info("worker.start")
    mode = os.environ.get(f"EDGEWISE_{component.upper()}_MODE", "disabled")
    if component == "ingest" and mode == "synthetic":
        if settings.environment != "development":
            raise RuntimeError("synthetic ingestion is restricted to development")
        if not settings.database_url or not settings.blob_uri:
            raise RuntimeError(
                "synthetic ingestion requires EDGEWISE_DATABASE_URL and EDGEWISE_BLOB_URI"
            )
        from app.ingest.synthetic_pipeline import run_synthetic_plan

        derivation_id = await asyncio.to_thread(
            run_synthetic_plan,
            settings.database_url,
            settings.blob_uri,
            os.environ["EDGEWISE_SYNTHETIC_PLAN"],
        )
        log.info("worker.synthetic_derivation_complete", derivation_id=derivation_id)
    elif component == "detect" and mode == "synthetic":
        if settings.environment != "development":
            raise RuntimeError("synthetic detection is restricted to development")
        if not settings.database_url:
            raise RuntimeError("synthetic detection requires EDGEWISE_DATABASE_URL")
        from app.detector.worker import DetectorConfig, consume_batch

        derivation_id = int(os.environ["EDGEWISE_DETECT_DERIVATION_ID"])
        result = await asyncio.to_thread(
            consume_batch,
            settings.database_url,
            DetectorConfig(
                scope_key=os.environ.get("EDGEWISE_DETECT_SCOPE") or f"synthetic-{derivation_id}",
                derivation_id=derivation_id,
                batch_size=int(os.environ.get("EDGEWISE_DETECT_BATCH_SIZE", "100")),
                threshold=Decimal(os.environ.get("EDGEWISE_DETECT_THRESHOLD", "0.05")),
                threshold_ref=os.environ.get(
                    "EDGEWISE_DETECT_THRESHOLD_REF", "synthetic-provisional-v1"
                ),
            ),
        )
        log.info("worker.detector_batch_complete", **result)
    elif component == "detect" and mode == "live":
        if settings.environment != "development":
            raise RuntimeError("live detection is restricted to development")
        if not settings.database_url:
            raise RuntimeError("live detection requires EDGEWISE_DATABASE_URL")
        derivation_value = os.environ.get("EDGEWISE_DETECT_DERIVATION_ID", "").strip()
        scope_key = os.environ.get("EDGEWISE_DETECT_SCOPE", "").strip()
        threshold_ref = os.environ.get("EDGEWISE_DETECT_THRESHOLD_REF", "").strip()
        threshold_value = os.environ.get("EDGEWISE_DETECT_THRESHOLD", "").strip()
        if not derivation_value.isdecimal() or int(derivation_value) <= 0:
            raise RuntimeError("live detection requires a positive EDGEWISE_DETECT_DERIVATION_ID")
        if not scope_key:
            raise RuntimeError("live detection requires an explicit EDGEWISE_DETECT_SCOPE")
        if not threshold_ref or "provisional" not in threshold_ref.casefold():
            raise RuntimeError(
                "live detection requires an explicitly provisional threshold reference"
            )
        if not threshold_value:
            raise RuntimeError("live detection requires an explicit EDGEWISE_DETECT_THRESHOLD")
        try:
            threshold = Decimal(threshold_value)
            batch_size = int(os.environ.get("EDGEWISE_DETECT_BATCH_SIZE", "100"))
        except (InvalidOperation, ValueError):
            raise RuntimeError("live detector threshold and batch size must be numeric") from None
        if not threshold.is_finite() or threshold < 0 or batch_size < 1:
            raise RuntimeError("live detector threshold and batch size are outside valid bounds")
        from app.detector.worker import DetectorConfig, consume_batch
        from app.explain.worker import detector_explain_refs

        result = await asyncio.to_thread(
            consume_batch,
            settings.database_url,
            DetectorConfig(
                scope_key=scope_key,
                derivation_id=int(derivation_value),
                batch_size=batch_size,
                threshold=threshold,
                threshold_ref=threshold_ref,
                expected_derivation_mode="live",
                explain=detector_explain_refs(settings),
            ),
        )
        log.info("worker.detector_batch_complete", **result)
    elif component == "ingest" and mode == "live":
        if settings.environment != "development":
            raise RuntimeError("live raw capture is restricted to development")
        from app.ingest.live_runtime import run_live_session

        await asyncio.to_thread(
            run_live_session,
            settings,
            config_path=os.environ.get("EDGEWISE_FEED_CONFIG_PATH")
            or os.environ.get("FEED_CONFIG_PATH"),
            stop_requested=lambda: shutdown.requested,
        )
        log.info("worker.live_capture_session_finished")
    elif component == "ingest" and mode == "requests":
        if settings.environment != "development":
            raise RuntimeError("dashboard-requested capture is restricted to development")
        from app.ingest.capture_requests import run_capture_requests

        await asyncio.to_thread(
            run_capture_requests,
            settings,
            allow_live=os.environ.get("EDGEWISE_CAPTURE_ALLOW_LIVE", "").strip() == "1",
            stop_requested=lambda: shutdown.requested,
            log=log,
        )
    elif component == "explain" and mode == "live":
        if settings.environment != "development":
            raise RuntimeError("the explanation worker is restricted to development")
        from app.explain.worker import pace_seconds_from, run_explain_worker

        cap = os.environ.get("EDGEWISE_EXPLAIN_MAX_CALLS", "").strip()
        await asyncio.to_thread(
            run_explain_worker,
            settings,
            max_calls=int(cap) if cap.isdecimal() else None,
            pace_seconds=pace_seconds_from(os.environ.get("EDGEWISE_EXPLAIN_PACE_SECONDS")),
            stop_requested=lambda: shutdown.requested,
            log=log,
        )
    elif mode != "disabled":
        raise RuntimeError(f"unsupported {component} worker mode {mode!r}; live mode is not wired")
    else:
        await shutdown.wait()
    log.info("worker.stop")
    return 0


def run_worker(component: str) -> int:
    return asyncio.run(_run(component))
