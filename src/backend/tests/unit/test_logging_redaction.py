import io
import json

import pytest

from app.core.config import Settings
from app.core.logging import configure_logging, correlation_id

SECRET = "sk-test-SHOULDNOTAPPEAR"


pytestmark = pytest.mark.req("OPS-01", "SEC-07", level="foundation")


def _capture(fn):
    buf = io.StringIO()
    log = configure_logging("test", "INFO", stream=buf)
    fn(log)
    return buf.getvalue()


def test_secret_setting_never_appears_in_log_line(monkeypatch):
    monkeypatch.setenv("EDGEWISE_LLM_API_KEY", SECRET)
    settings = Settings(_env_file=None)
    out = _capture(
        lambda log: log.info(
            "settings.loaded",
            **settings.model_dump(),
            llm_api_key=SECRET,
            nested={"password": SECRET},
        )
    )
    assert SECRET not in out
    assert "[redacted]" in out


def test_each_deny_listed_fragment_is_redacted():
    keys = [
        "api_key",
        "client_secret",
        "access_token",
        "password",
        "authorization",
        "credential",
        "dsn",
        "database_url",
    ]
    out = _capture(lambda log: log.info("x", **{k: SECRET for k in keys}))
    line = json.loads(out)
    assert SECRET not in out
    assert all(line[k] == "[redacted]" for k in keys)


def test_line_contract_and_correlation_id():
    token = correlation_id.set("req-123")
    try:
        out = _capture(lambda log: log.info("thing.happened", run_id="r1", count=2))
    finally:
        correlation_id.reset(token)
    line = json.loads(out)
    assert list(line)[:5] == ["ts", "level", "component", "event", "correlation_id"]
    assert line["correlation_id"] == "req-123"
    assert line["run_id"] == "r1" and line["count"] == 2
    assert line["ts"].endswith("Z") and len(line["ts"].split(".")[1]) == 7
