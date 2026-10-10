from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.ingest.capture_config import load_capture_config
from app.ingest.capture_worker import (
    LiveCaptureDisabled,
    _retry_delay,
    run_scheduled_session,
)
from app.ingest.protocol import RawResponse

FIXTURE = Path(__file__).parents[1] / "fixtures" / "wave2" / "feed_config.synthetic.json"


def test_default_schedule_refuses_to_start_before_transport_is_called():
    class NeverCalledTransport:
        calls = 0

        def send(self, request):
            self.calls += 1
            raise AssertionError("disabled worker reached its transport")

    transport = NeverCalledTransport()
    with pytest.raises(LiveCaptureDisabled, match="disabled"):
        run_scheduled_session(
            None,
            None,
            session_id=1,
            config=load_capture_config(FIXTURE),
            runtimes=(),
            transport=transport,
        )
    assert transport.calls == 0


def test_retry_delay_obeys_provider_retry_after_and_configured_floor():
    now = datetime(2026, 10, 10, tzinfo=UTC)
    response = RawResponse(
        status=429,
        received_at=now,
        response_url="https://synthetic.invalid",
        headers={"Retry-After": "5"},
        body=b"",
    )
    assert _retry_delay(response, 2, now) == 5
    assert _retry_delay(response, 8, now) == 8
