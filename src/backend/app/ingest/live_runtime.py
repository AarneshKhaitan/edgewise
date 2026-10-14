"""Explicit one-session real raw capture runtime; imports never initiate network access."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from pathlib import Path

import httpx
import psycopg

from app.core.config import Settings
from app.health.evaluator import evaluate_all, load_health_policy
from app.ingest.capture_config import (
    CaptureConfig,
    CaptureConfigError,
    load_capture_config,
    validate_live_credentials,
)
from app.ingest.capture_worker import VenueRuntime
from app.ingest.controlled_mapping import load_controlled_mapping
from app.ingest.http_transport import AsyncHttpTransport
from app.ingest.live_capture import SyncTransport, run_concurrent_live_session
from app.ingest.payload_store import PayloadStore
from app.ingest.protocol import AdapterContext, RawResponse, RequestSpec
from app.ingest.providers import KalshiAdapter, OddsApiAdapter, PolymarketAdapter


class _OneRequestTransport:
    """Bridge the synchronous DB session loop to one injected bounded async HTTP request."""

    def __init__(self, odds_key: str | None):
        self._odds_key = odds_key

    def send(self, request: RequestSpec) -> RawResponse:
        async def do_send() -> RawResponse:
            async with httpx.AsyncClient(follow_redirects=False) as client:
                result = await AsyncHttpTransport(client).send(request, odds_api_key=self._odds_key)
                return result.response

        return asyncio.run(do_send())


def _live_config(settings: Settings, path: str | Path | None = None) -> CaptureConfig:
    if settings.environment != "development":
        raise CaptureConfigError("live provider capture is restricted to development")
    if not settings.database_url or not settings.blob_uri:
        raise CaptureConfigError(
            "live capture requires EDGEWISE_DATABASE_URL and EDGEWISE_BLOB_URI"
        )
    config = load_capture_config(path)
    if not config.live_enabled:
        raise CaptureConfigError("feed configuration must explicitly set live_enabled=true")
    if config.active_session_id is None:
        raise CaptureConfigError("live configuration requires an active session identifier")
    if any(not ref.strip() for _, ref in config.gate_references):
        raise CaptureConfigError("G1/B1/B11/B13 references must be non-blank")
    if any(not schedule.retry_backoff_seconds for schedule in config.schedules):
        raise CaptureConfigError("live providers require positive retry-backoff")
    supported = {"polymarket", "kalshi", "the-odds-api"}
    if any(schedule.provider_slug not in supported for schedule in config.schedules):
        raise CaptureConfigError("live feed contains an unsupported provider")
    validate_live_credentials(config, _credential_environment(settings))
    return config


def _credential_environment(settings: Settings) -> Mapping[str, str]:
    """Presence-only view for validation; secret material is not returned to callers/logging."""
    if settings.odds_api_key is None or not settings.odds_api_key.get_secret_value():
        return {}
    return {"EDGEWISE_ODDS_API_KEY": "configured"}


def _provider_runtimes(database_url: str, config: CaptureConfig) -> tuple[VenueRuntime, ...]:
    mapping = load_controlled_mapping(config.mapping_artefact) if config.mapping_artefact else None
    runtimes: list[VenueRuntime] = []
    with psycopg.connect(database_url, autocommit=True) as conn:
        for schedule in config.schedules:
            row = conn.execute(
                "SELECT p.id, v.id FROM providers p JOIN venues v ON v.provider_id=p.id "
                "WHERE p.slug=%s AND v.slug=%s",
                (schedule.provider_slug, schedule.venue_slug),
            ).fetchone()
            if row is None:
                raise CaptureConfigError(
                    "configured provider/venue is not present in controlled DB scope"
                )
            provider_id, venue_id = row
            instruments: tuple[tuple[str, ...], ...] = ()
            if mapping is not None and schedule.provider_slug in {"polymarket", "kalshi"}:
                instruments = mapping.instruments(schedule.provider_slug)
                if not instruments:
                    raise CaptureConfigError("approved mapping lists no instruments for a venue")
            context = AdapterContext(
                schedule.sport or "",
                schedule.competition or "",
                schedule.event_id,
                instruments=instruments,
            )
            if schedule.provider_slug == "polymarket":
                adapter = PolymarketAdapter()
            elif schedule.provider_slug == "kalshi":
                adapter = KalshiAdapter()
            elif schedule.provider_slug == "the-odds-api":
                adapter = OddsApiAdapter(sport=schedule.sport or "", region="us", market="h2h")
            else:  # closed by supported-provider validation
                raise CaptureConfigError("unsupported provider")
            runtimes.append(VenueRuntime(schedule, provider_id, venue_id, adapter, context))
    return tuple(runtimes)


def run_live_session(
    settings: Settings,
    *,
    config_path: str | Path | None = None,
    stop_requested=None,
    transport: SyncTransport | None = None,
) -> None:
    """Run exactly the configured existing planned session; no loop creates/restarts sessions.

    `transport` replaces the venues' public APIs only for a demo session (revision 2.14 row 6)."""
    config = _live_config(settings, config_path)
    assert settings.database_url and settings.blob_uri and config.active_session_id
    runtimes = _provider_runtimes(settings.database_url, config)
    if transport is None:
        odds_key = settings.odds_api_key.get_secret_value() if settings.odds_api_key else None
        transport = _OneRequestTransport(odds_key)
    health_hook = None
    if config.health_policy_artefact:
        policy = load_health_policy(config.health_policy_artefact)
        database_url = settings.database_url

        def health_hook(point: str, at) -> None:
            with psycopg.connect(database_url, autocommit=True) as conn:
                evaluate_all(conn, at, policy)

    run_concurrent_live_session(
        settings.database_url,
        PayloadStore.from_uri(settings.blob_uri),
        config=config,
        runtimes=runtimes,
        transport=transport,
        environ=_credential_environment(settings),
        stop_requested=stop_requested or (lambda: False),
        health_hook=health_hook,
    )
