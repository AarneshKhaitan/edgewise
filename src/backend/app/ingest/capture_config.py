"""Validated, transport-independent raw-capture schedules.

Cadence values are per venue and must be sourced from the controlled G1/B13/B1 record before a
live worker is allowed to use them. This module never performs network I/O.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any


class CaptureConfigError(ValueError):
    """The capture schedule is incomplete, ambiguous, or unsafe."""


@dataclass(frozen=True)
class VenueSchedule:
    provider_slug: str
    venue_slug: str
    cadence_seconds: int
    retry_backoff_seconds: int
    credential_env: str | None = None
    sport: str | None = None
    competition: str | None = None
    event_id: str | None = None


@dataclass(frozen=True)
class CaptureConfig:
    live_enabled: bool
    schedules: tuple[VenueSchedule, ...]
    max_attempts_per_session: int
    max_retries_per_request: int
    gate_references: tuple[tuple[str, str], ...]
    active_session_id: int | None = None
    # Approved mapping artefact; when set, venues capture only its instruments.
    mapping_artefact: str | None = None
    # Versioned health policy (Wave 3 §4); when set, capture evaluates feed health.
    health_policy_artefact: str | None = None

    def due(self, now: datetime, last_attempt_at: dict[str, datetime]) -> tuple[VenueSchedule, ...]:
        """Return venues due according to their own cadence; there is no global poll interval."""
        return tuple(
            schedule
            for schedule in self.schedules
            if schedule.venue_slug not in last_attempt_at
            or (now - last_attempt_at[schedule.venue_slug]).total_seconds()
            >= schedule.cadence_seconds
        )


def parse_capture_config(raw: dict[str, Any]) -> CaptureConfig:
    if not isinstance(raw, dict):
        raise CaptureConfigError("capture config must be an object")
    live_enabled = raw.get("live_enabled", False)
    if not isinstance(live_enabled, bool):
        raise CaptureConfigError("live_enabled must be a boolean")
    session_ceiling = raw.get("max_attempts_per_session")
    if (
        isinstance(session_ceiling, bool)
        or not isinstance(session_ceiling, int)
        or session_ceiling <= 0
    ):
        raise CaptureConfigError("max_attempts_per_session must be a positive integer")
    max_retries = raw.get("max_retries_per_request", 0)
    if isinstance(max_retries, bool) or not isinstance(max_retries, int) or max_retries < 0:
        raise CaptureConfigError("max_retries_per_request must be a non-negative integer")
    schedules_raw = raw.get("venues")
    if not isinstance(schedules_raw, list) or not schedules_raw:
        raise CaptureConfigError("venues must be a non-empty list")
    active_session_id = raw.get("active_session_id")
    if live_enabled and (
        isinstance(active_session_id, bool)
        or not isinstance(active_session_id, int)
        or active_session_id <= 0
    ):
        raise CaptureConfigError("live capture requires a positive active_session_id")

    schedules: list[VenueSchedule] = []
    identities: set[tuple[str, str]] = set()
    slugs: set[str] = set()
    for index, item in enumerate(schedules_raw):
        if not isinstance(item, dict):
            raise CaptureConfigError(f"venues[{index}] must be an object")
        provider = item.get("provider_slug")
        venue = item.get("venue_slug")
        if not isinstance(provider, str) or not provider.strip():
            raise CaptureConfigError(f"venues[{index}].provider_slug is required")
        if not isinstance(venue, str) or not venue.strip():
            raise CaptureConfigError(f"venues[{index}].venue_slug is required")
        identity = (provider, venue)
        if identity in identities or venue in slugs:
            raise CaptureConfigError("provider/venue identities and venue slugs must be unique")
        identities.add(identity)
        slugs.add(venue)
        cadence = item.get("cadence_seconds")
        retry_backoff = item.get("retry_backoff_seconds", 0)
        credential_env = item.get("credential_env")
        sport = item.get("sport")
        competition = item.get("competition")
        event_id = item.get("event_id")
        if isinstance(cadence, bool) or not isinstance(cadence, int) or cadence <= 0:
            raise CaptureConfigError(f"venues[{index}].cadence_seconds must be a positive integer")
        if (
            isinstance(retry_backoff, bool)
            or not isinstance(retry_backoff, int)
            or retry_backoff < 0
        ):
            raise CaptureConfigError(
                f"venues[{index}].retry_backoff_seconds must be a non-negative integer"
            )
        if credential_env is not None and (
            not isinstance(credential_env, str)
            or credential_env not in {"EDGEWISE_ODDS_API_KEY"}
            and not credential_env.startswith("EDGEWISE_PROVIDER_")
        ):
            raise CaptureConfigError(
                f"venues[{index}].credential_env must name an approved provider variable"
            )
        if live_enabled and retry_backoff <= 0:
            raise CaptureConfigError(
                f"venues[{index}].retry_backoff_seconds must be positive for live capture"
            )
        for key, value in (("sport", sport), ("competition", competition), ("event_id", event_id)):
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise CaptureConfigError(f"venues[{index}].{key} must be a non-empty string")
        if (
            live_enabled
            and provider == "the-odds-api"
            and credential_env != "EDGEWISE_ODDS_API_KEY"
        ):
            raise CaptureConfigError("The Odds API requires credential_env=EDGEWISE_ODDS_API_KEY")
        if live_enabled and provider in {"polymarket", "kalshi"} and credential_env is not None:
            raise CaptureConfigError("public read-only providers must not configure credentials")
        if live_enabled and provider == "the-odds-api" and not sport:
            raise CaptureConfigError("The Odds API live scope requires an explicit sport")
        schedules.append(
            VenueSchedule(
                provider,
                venue,
                cadence,
                retry_backoff,
                credential_env,
                sport,
                competition,
                event_id,
            )
        )

    gates = raw.get("gate_references", [])
    required_gates = {"G1", "B1", "B11", "B13"}
    if not isinstance(gates, dict) or any(
        not isinstance(gate, str) or not isinstance(ref, str) or not ref.strip()
        for gate, ref in gates.items()
    ):
        raise CaptureConfigError(
            "gate_references must map gate IDs to non-empty evidence references"
        )
    if live_enabled and not required_gates <= set(gates):
        raise CaptureConfigError("live capture requires G1, B1, B11, and B13 evidence references")
    mapping_artefact = raw.get("mapping_artefact")
    if mapping_artefact is not None and (
        not isinstance(mapping_artefact, str) or not mapping_artefact.strip()
    ):
        raise CaptureConfigError("mapping_artefact must be a non-empty path")
    health_policy = raw.get("health_policy_artefact")
    if health_policy is not None and (
        not isinstance(health_policy, str) or not health_policy.strip()
    ):
        raise CaptureConfigError("health_policy_artefact must be a non-empty path")
    return CaptureConfig(
        live_enabled,
        tuple(schedules),
        session_ceiling,
        max_retries,
        tuple(sorted(gates.items())),
        active_session_id,
        mapping_artefact,
        health_policy,
    )


def validate_live_credentials(
    config: CaptureConfig, environ: Mapping[str, str] | None = None
) -> None:
    """Check credential presence without reading, logging, or returning credential values."""
    if not config.live_enabled:
        return
    environment = os.environ if environ is None else environ
    missing = sorted(
        {
            schedule.credential_env
            for schedule in config.schedules
            if schedule.credential_env and not environment.get(schedule.credential_env)
        }
    )
    if missing:
        raise CaptureConfigError(
            "live capture credentials are missing for environment variable(s): "
            + ", ".join(missing)
        )


def load_capture_config(path: str | Path | None = None) -> CaptureConfig:
    if path is None:
        path = os.environ.get("EDGEWISE_FEED_CONFIG_PATH") or os.environ.get("FEED_CONFIG_PATH")
        if not path:
            raise CaptureConfigError("FEED_CONFIG_PATH is not set")
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CaptureConfigError(f"cannot load capture config {path}: {exc}") from exc
    return parse_capture_config(raw)
