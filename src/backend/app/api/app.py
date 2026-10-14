from __future__ import annotations

import time
import uuid

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api.deps import Dependencies, build_dependencies
from app.api.errors import register_error_handlers
from app.api.probes import Probe, default_probes
from app.api.routers import (
    capture,
    contract_only,
    discrepancies,
    evaluation,
    feeds,
    health,
    me,
    sessions,
)
from app.core.config import Settings, load_settings
from app.core.logging import configure_logging, correlation_id
from app.core.privilege import assert_at_startup


def create_app(
    settings: Settings | None = None,
    probes: list[Probe] | None = None,
    dependencies: Dependencies | None = None,
) -> FastAPI:
    # Settings refuse EDGEWISE_AUTH_MODE=disabled outside development, before a port is bound.
    settings = settings or load_settings()
    assert_at_startup(settings)  # outside development: refuse a connection holding too many rights
    log = configure_logging("api", settings.log_level)

    app = FastAPI(title="EDGEWISE API", version="0.1.0")
    app.state.settings = settings
    app.state.probes = probes if probes is not None else default_probes(settings)
    # Readers, verifier and clock are chosen here and nowhere else (app/api/deps.py).
    app.state.deps = dependencies or build_dependencies(settings)
    register_error_handlers(app)

    if settings.cors_origin_list:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origin_list,
            allow_methods=["GET", "POST"],  # Wave 4: the three evaluation writes
            allow_headers=["X-Request-Id", "Authorization", "Content-Type"],
        )

    @app.middleware("http")
    async def request_id(request: Request, call_next):  # type: ignore[no-untyped-def]
        rid = request.headers.get("X-Request-Id") or uuid.uuid4().hex
        token = correlation_id.set(rid)
        start = time.perf_counter()
        try:
            response = await call_next(request)
            response.headers["X-Request-Id"] = rid
            log.info(
                "request",
                method=request.method,
                path=request.url.path,
                status=response.status_code,
                duration_ms=round((time.perf_counter() - start) * 1000, 3),
            )
            return response
        finally:
            correlation_id.reset(token)

    app.include_router(health.router)  # /health and /ready: unauthenticated by design
    for router in (discrepancies, feeds, sessions, me, contract_only):
        app.include_router(router.router)
    app.include_router(evaluation.runs)
    app.include_router(evaluation.datasets)
    app.include_router(capture.router)
    return app
