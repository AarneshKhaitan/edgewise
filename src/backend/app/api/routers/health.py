from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app import __version__
from app.api.probes import Probe

router = APIRouter()


@router.get("/health")
async def health(request: Request) -> dict[str, str]:
    """Liveness: touches no dependency."""
    settings = request.app.state.settings
    return {
        "status": "ok",
        "service": "edgewise-api",
        "version": __version__,
        "environment": settings.environment,
        "git_sha": settings.git_sha,
    }


async def _run_probes(probes: list[Probe], deadline_s: float) -> dict[str, str]:
    """Dispatch every probe together and await them under one shared deadline."""
    if not probes:
        return {}  # asyncio.wait rejects an empty set; no dependencies means nothing to be down
    tasks = {p.name: asyncio.ensure_future(p.check()) for p in probes}
    await asyncio.wait(tasks.values(), timeout=deadline_s)
    states: dict[str, str] = {}
    cancelled = []
    for name, task in tasks.items():
        if task.done() and not task.cancelled():
            states[name] = task.result() if task.exception() is None else "down"
        else:
            task.cancel()
            cancelled.append(task)
            states[name] = "timeout"
    # Cancelling only requests cancellation. Without awaiting, the event loop reports
    # "Task was destroyed but it is pending" and the CancelledError surfaces as an
    # unretrieved exception -- noise that would eventually mask a real probe failure.
    if cancelled:
        await asyncio.gather(*cancelled, return_exceptions=True)
    return states


@router.get("/ready")
async def ready(request: Request) -> JSONResponse:
    """Readiness. Body carries state only: no host, port, driver or error text."""
    settings = request.app.state.settings
    probes: list[Probe] = request.app.state.probes
    states = await _run_probes(probes, settings.ready_deadline_ms / 1000)

    down = {p.name: states[p.name] != "up" for p in probes}
    if any(down[p.name] for p in probes if p.required):
        status, code = "unavailable", 503
    elif any(down.values()):
        status, code = "degraded", 200
    else:
        status, code = "ok", 200

    body = {
        "status": status,
        "dependencies": {
            p.name: {"class": "required" if p.required else "optional", "state": states[p.name]}
            for p in probes
        },
        "checked_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
    }
    return JSONResponse(body, status_code=code)
