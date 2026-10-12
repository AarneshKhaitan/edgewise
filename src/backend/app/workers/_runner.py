"""Shared lifecycle for the five non-API workers: start, idle until shutdown, stop, exit 0."""

from __future__ import annotations

import asyncio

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
    await shutdown.wait()  # no polling, timers or connections in Phase 1
    log.info("worker.stop")
    return 0


def run_worker(component: str) -> int:
    return asyncio.run(_run(component))
