from __future__ import annotations

import time
import uuid

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api.probes import Probe, default_probes
from app.api.routers import health
from app.core.config import Settings, load_settings
from app.core.logging import configure_logging, correlation_id
from app.core.privilege import assert_at_startup


def create_app(settings: Settings | None = None, probes: list[Probe] | None = None) -> FastAPI:
    settings = settings or load_settings()  # fails fast, before a port is bound
    assert_at_startup(settings)  # outside development: refuse a connection holding too many rights
    log = configure_logging("api", settings.log_level)

    app = FastAPI(title="EDGEWISE API", version="0.1.0")
    app.state.settings = settings
    app.state.probes = probes if probes is not None else default_probes(settings)

    if settings.cors_origin_list:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origin_list,
            allow_methods=["GET"],
            allow_headers=["X-Request-Id"],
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

    app.include_router(health.router)
    return app
