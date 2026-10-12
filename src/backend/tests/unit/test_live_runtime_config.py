"""Explicit live-worker configuration is fail-closed; import/config never sends requests."""

import json

import pytest

from app.core.config import Settings
from app.ingest.capture_config import CaptureConfigError
from app.ingest.live_runtime import _live_config


def _settings(**overrides):
    values = {
        "environment": "development",
        "database_url": "postgresql://localhost/edgewise",
        "blob_uri": "file:///tmp/edgewise-payloads",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def _feed(**overrides):
    value = {
        "live_enabled": True,
        "active_session_id": 7,
        "gate_references": {"G1": "pending", "B1": "pending", "B11": "pending", "B13": "pending"},
        "max_attempts_per_session": 5,
        "max_retries_per_request": 1,
        "venues": [
            {
                "provider_slug": "polymarket",
                "venue_slug": "polymarket",
                "cadence_seconds": 30,
                "retry_backoff_seconds": 2,
                "event_id": "token-safe",
            }
        ],
    }
    value.update(overrides)
    return value


def test_live_worker_configuration_requires_explicit_live_feed(tmp_path):
    path = tmp_path / "feed.json"
    path.write_text(json.dumps(_feed(live_enabled=False)), encoding="utf-8")
    with pytest.raises(CaptureConfigError, match="live_enabled=true"):
        _live_config(_settings(), path)


def test_live_worker_refuses_missing_services_and_non_development(tmp_path):
    path = tmp_path / "feed.json"
    path.write_text(json.dumps(_feed()), encoding="utf-8")
    with pytest.raises(CaptureConfigError, match="development"):
        _live_config(_settings(environment="production", redis_url="redis://localhost/0"), path)
    with pytest.raises(CaptureConfigError, match="DATABASE_URL and EDGEWISE_BLOB_URI"):
        _live_config(_settings(database_url=None), path)


def test_odds_key_is_required_only_for_odds_adapter_and_never_exposed(tmp_path):
    path = tmp_path / "feed.json"
    odds = _feed(
        venues=[
            {
                "provider_slug": "the-odds-api",
                "venue_slug": "odds-api",
                "sport": "soccer_epl",
                "cadence_seconds": 30,
                "retry_backoff_seconds": 2,
                "credential_env": "EDGEWISE_ODDS_API_KEY",
            }
        ]
    )
    path.write_text(json.dumps(odds), encoding="utf-8")
    with pytest.raises(CaptureConfigError, match="EDGEWISE_ODDS_API_KEY"):
        _live_config(_settings(), path)
    configured = _settings(odds_api_key="not-a-real-test-secret")
    assert _live_config(configured, path).active_session_id == 7


def test_run_live_session_without_a_stop_hook_passes_a_callable(monkeypatch, tmp_path):
    """Regression: a direct (non-worker) caller omits stop_requested; capture must get a callable."""
    from app.ingest import live_runtime

    seen = {}
    monkeypatch.setattr(live_runtime, "_live_config", lambda settings, path: _FakeConfig())
    monkeypatch.setattr(live_runtime, "_provider_runtimes", lambda url, config: ())
    monkeypatch.setattr(
        live_runtime,
        "run_concurrent_live_session",
        lambda *args, **kwargs: seen.update(stop=kwargs["stop_requested"]),
    )

    class _Settings:
        database_url = "postgresql://unused"
        blob_uri = str(tmp_path)
        odds_api_key = None

    live_runtime.run_live_session(_Settings())
    assert callable(seen["stop"]) and seen["stop"]() is False


class _FakeConfig:
    active_session_id = 1
    health_policy_artefact = None
