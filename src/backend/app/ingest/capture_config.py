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
    max_attempts_per_session: int
    credential_env: str | None = None


@dataclass(frozen=True)
class CaptureConfig:
    live_enabled: bool
    schedules: tuple[VenueSchedule, ...]
    gate_references: tuple[tuple[str, str], ...]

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
    schedules_raw = raw.get("venues")
    if not isinstance(schedules_raw, list) or not schedules_raw:
        raise CaptureConfigError("venues must be a non-empty list")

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
        ceiling = item.get("max_attempts_per_session")
        credential_env = item.get("credential_env")
        if isinstance(cadence, bool) or not isinstance(cadence, int) or cadence <= 0:
            raise CaptureConfigError(f"venues[{index}].cadence_seconds must be a positive integer")
        if isinstance(ceiling, bool) or not isinstance(ceiling, int) or ceiling <= 0:
            raise CaptureConfigError(
                f"venues[{index}].max_attempts_per_session must be a positive integer"
            )
        if live_enabled and (
            not isinstance(credential_env, str)
            or not credential_env.startswith("EDGEWISE_PROVIDER_")
        ):
            raise CaptureConfigError(
                f"venues[{index}].credential_env must name an EDGEWISE_PROVIDER_* variable"
            )
        schedules.append(VenueSchedule(provider, venue, cadence, ceiling, credential_env))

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
    return CaptureConfig(live_enabled, tuple(schedules), tuple(sorted(gates.items())))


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


def load_capture_config(path: str | Path) -> CaptureConfig:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CaptureConfigError(f"cannot load capture config {path}: {exc}") from exc
    return parse_capture_config(raw)
