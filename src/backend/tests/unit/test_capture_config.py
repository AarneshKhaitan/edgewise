from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.ingest.capture_config import (
    CaptureConfigError,
    load_capture_config,
    parse_capture_config,
    validate_live_credentials,
)

FIXTURE = Path(__file__).parents[1] / "fixtures" / "wave2" / "feed_config.synthetic.json"


def test_synthetic_schedule_uses_independent_venue_cadences_and_is_disabled():
    config = load_capture_config(FIXTURE)
    assert config.live_enabled is False
    assert [schedule.cadence_seconds for schedule in config.schedules] == [11, 23]
    now = datetime(2026, 10, 10, tzinfo=UTC)
    last = {
        "alpha-main": now - timedelta(seconds=12),
        "beta-main": now - timedelta(seconds=12),
    }
    assert [schedule.venue_slug for schedule in config.due(now, last)] == ["alpha-main"]
    validate_live_credentials(config, {})


def test_live_schedule_requires_all_pending_gate_evidence_references():
    raw = {
        "live_enabled": True,
        "gate_references": {"G1": "g1-record"},
        "venues": [
            {
                "provider_slug": "provider-a",
                "venue_slug": "venue-a",
                "cadence_seconds": 17,
                "max_attempts_per_session": 5,
                "credential_env": "EDGEWISE_PROVIDER_A_TOKEN",
            }
        ],
    }
    with pytest.raises(CaptureConfigError, match="G1, B1, B11, and B13"):
        parse_capture_config(raw)


def test_live_schedule_requires_credentials_without_exposing_them():
    raw = {
        "live_enabled": True,
        "gate_references": {
            "G1": "evidence/g1",
            "B1": "decision/B1",
            "B11": "decision/B11",
            "B13": "decision/B13",
        },
        "venues": [
            {
                "provider_slug": "provider-a",
                "venue_slug": "venue-a",
                "cadence_seconds": 17,
                "max_attempts_per_session": 5,
                "credential_env": "EDGEWISE_PROVIDER_A_TOKEN",
            }
        ],
    }
    config = parse_capture_config(raw)
    with pytest.raises(CaptureConfigError, match="EDGEWISE_PROVIDER_A_TOKEN"):
        validate_live_credentials(config, {})
    validate_live_credentials(config, {"EDGEWISE_PROVIDER_A_TOKEN": "not-logged"})


@pytest.mark.parametrize(
    "field,value",
    [
        ("cadence_seconds", 0),
        ("cadence_seconds", True),
        ("max_attempts_per_session", -1),
        ("venue_slug", ""),
    ],
)
def test_invalid_schedule_values_are_refused(field, value):
    schedule = {
        "provider_slug": "provider-a",
        "venue_slug": "venue-a",
        "cadence_seconds": 10,
        "max_attempts_per_session": 3,
    }
    schedule[field] = value
    with pytest.raises(CaptureConfigError):
        parse_capture_config({"venues": [schedule]})
