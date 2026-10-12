"""The detector process uses one durable consumer, with live mode explicitly fail-closed."""

import asyncio
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.workers import _runner


class _Shutdown:
    requested = False

    def install(self):
        return None

    async def wait(self):
        return None


def _patch_worker(monkeypatch, settings):
    monkeypatch.setattr(_runner, "load_settings", lambda: settings)
    monkeypatch.setattr(_runner, "assert_at_startup", lambda _settings: None)
    monkeypatch.setattr(_runner, "configure_logging", lambda *_args: Mock())
    monkeypatch.setattr(_runner, "ShutdownSignal", _Shutdown)


@pytest.mark.req("DET-05", level="foundation")
def test_live_detector_worker_invokes_durable_consumer_with_explicit_scope(monkeypatch):
    settings = SimpleNamespace(
        environment="development", database_url="postgresql://local", log_level="INFO"
    )
    _patch_worker(monkeypatch, settings)
    monkeypatch.setenv("EDGEWISE_DETECT_MODE", "live")
    monkeypatch.setenv("EDGEWISE_DETECT_DERIVATION_ID", "42")
    monkeypatch.setenv("EDGEWISE_DETECT_SCOPE", "manual-live-session-42")
    monkeypatch.setenv("EDGEWISE_DETECT_THRESHOLD", "0.07")
    monkeypatch.setenv("EDGEWISE_DETECT_THRESHOLD_REF", "provisional-measured-candidate-v1")
    consume = Mock(return_value={"claimed": 2, "last_seq": 2})
    monkeypatch.setattr("app.detector.worker.consume_batch", consume)

    assert asyncio.run(_runner._run("detect")) == 0
    consume.assert_called_once()
    config = consume.call_args.args[1]
    assert config.derivation_id == 42
    assert config.scope_key == "manual-live-session-42"
    assert str(config.threshold) == "0.07"
    assert config.threshold_ref == "provisional-measured-candidate-v1"
    assert config.expected_derivation_mode == "live"


@pytest.mark.req("DET-05", level="foundation")
def test_live_detector_worker_refuses_production_before_consumer(monkeypatch):
    settings = SimpleNamespace(
        environment="production", database_url="postgresql://local", log_level="INFO"
    )
    _patch_worker(monkeypatch, settings)
    monkeypatch.setenv("EDGEWISE_DETECT_MODE", "live")
    consume = Mock()
    monkeypatch.setattr("app.detector.worker.consume_batch", consume)

    with pytest.raises(RuntimeError, match="restricted to development"):
        asyncio.run(_runner._run("detect"))
    consume.assert_not_called()


@pytest.mark.req("DET-05", level="foundation")
def test_disabled_detector_worker_waits_without_consuming_live_inputs(monkeypatch):
    settings = SimpleNamespace(
        environment="development", database_url="postgresql://local", log_level="INFO"
    )
    _patch_worker(monkeypatch, settings)
    monkeypatch.setenv("EDGEWISE_DETECT_MODE", "disabled")
    consume = Mock()
    monkeypatch.setattr("app.detector.worker.consume_batch", consume)

    assert asyncio.run(_runner._run("detect")) == 0
    consume.assert_not_called()


@pytest.mark.req("DET-05", level="foundation")
def test_live_detector_requires_provisional_threshold_reference(monkeypatch):
    settings = SimpleNamespace(
        environment="development", database_url="postgresql://local", log_level="INFO"
    )
    _patch_worker(monkeypatch, settings)
    monkeypatch.setenv("EDGEWISE_DETECT_MODE", "live")
    monkeypatch.setenv("EDGEWISE_DETECT_DERIVATION_ID", "42")
    monkeypatch.setenv("EDGEWISE_DETECT_SCOPE", "manual-live-session-42")
    monkeypatch.setenv("EDGEWISE_DETECT_THRESHOLD", "0.07")
    monkeypatch.delenv("EDGEWISE_DETECT_THRESHOLD_REF", raising=False)
    consume = Mock()
    monkeypatch.setattr("app.detector.worker.consume_batch", consume)

    with pytest.raises(RuntimeError, match="provisional"):
        asyncio.run(_runner._run("detect"))
    consume.assert_not_called()
