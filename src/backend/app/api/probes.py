"""Dependency probes for /ready. Each returns "up" or "down"; none retries."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import psycopg
from redis.asyncio import from_url

from app.core.config import Settings
from app.core.logging import get_logger

log = get_logger("api.ready")


@dataclass(frozen=True)
class Probe:
    name: str
    required: bool
    check: Callable[[], Awaitable[str]]


# Bounded in the driver, not only in asyncio. Cancelling the readiness task when the
# deadline expires does NOT stop this thread, so an unbounded query would keep a worker
# thread alive after /ready has already answered; repeated stalls would accumulate them.
# connect_timeout bounds the handshake and statement_timeout bounds the query, so the
# thread cannot outlive the deadline by more than a round of each.
_PROBE_CONNECT_TIMEOUT_S = 1
_PROBE_STATEMENT_TIMEOUT_MS = 1000


def _postgres_sync(url: str) -> None:
    with psycopg.connect(
        url.replace("postgresql+psycopg", "postgresql"),
        connect_timeout=_PROBE_CONNECT_TIMEOUT_S,
        options=f"-c statement_timeout={_PROBE_STATEMENT_TIMEOUT_MS}",
    ) as conn:
        conn.execute("SELECT 1")


async def _postgres(url: str | None) -> str:
    if not url:
        return "down"
    try:
        # psycopg's async mode needs a selector loop, which Windows' default lacks.
        await asyncio.to_thread(_postgres_sync, url)
        return "up"
    except Exception as exc:  # noqa: BLE001 - detail goes to the log, never the response body
        log.warning("ready.probe_failed", dependency="postgres", error_type=type(exc).__name__)
        return "down"


async def _redis(url: str | None) -> str:
    if not url:
        return "down"
    try:
        client = from_url(url, socket_connect_timeout=1, socket_timeout=1)
        try:
            await client.ping()
        finally:
            await client.aclose()
        return "up"
    except Exception as exc:  # noqa: BLE001
        log.warning("ready.probe_failed", dependency="redis", error_type=type(exc).__name__)
        return "down"


def default_probes(settings: Settings) -> list[Probe]:
    return [
        Probe("postgres", True, lambda: _postgres(settings.database_url)),
        Probe("redis", False, lambda: _redis(settings.redis_url)),
    ]
