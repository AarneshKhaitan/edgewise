import pytest
from pydantic import ValidationError

from app.core.config import Settings

pytestmark = pytest.mark.req("SEC-07", level="foundation")


def test_development_defaults(monkeypatch):
    monkeypatch.delenv("EDGEWISE_ENVIRONMENT", raising=False)
    s = Settings(_env_file=None)
    assert s.environment == "development"
    assert s.ready_deadline_ms == 500
    assert s.log_level == "INFO"
    assert s.git_sha == "unknown"


def test_provider_key_setting_is_redacted_by_secret_type():
    secret = "provider-key-must-not-print"
    settings = Settings(_env_file=None, odds_api_key=secret)
    assert settings.odds_api_key.get_secret_value() == secret
    assert secret not in repr(settings)


def test_fails_fast_outside_development_when_required_missing(monkeypatch):
    monkeypatch.setenv("EDGEWISE_ENVIRONMENT", "production")
    monkeypatch.delenv("EDGEWISE_DATABASE_URL", raising=False)
    monkeypatch.delenv("EDGEWISE_REDIS_URL", raising=False)
    with pytest.raises(ValidationError) as err:
        Settings(_env_file=None)
    assert "EDGEWISE_DATABASE_URL" in str(err.value)
    assert "EDGEWISE_REDIS_URL" in str(err.value)


def test_outside_development_ok_when_configured(monkeypatch):
    monkeypatch.setenv("EDGEWISE_ENVIRONMENT", "production")
    monkeypatch.setenv("EDGEWISE_DATABASE_URL", "postgresql://u:p@db/x")
    monkeypatch.setenv("EDGEWISE_REDIS_URL", "redis://cache:6379/0")
    assert Settings(_env_file=None).environment == "production"


def test_the_postgres_session_reader_needs_a_database(monkeypatch):
    monkeypatch.delenv("EDGEWISE_DATABASE_URL", raising=False)  # the gate exports one
    with pytest.raises(ValidationError, match="EDGEWISE_SESSION_READER=postgres needs"):
        Settings(_env_file=None, session_reader="postgres")
    ok = Settings(_env_file=None, session_reader="postgres", database_url="postgresql://u:p@h/d")
    assert ok.session_reader == "postgres"


def test_the_postgres_discrepancy_reader_needs_a_database(monkeypatch):
    monkeypatch.delenv("EDGEWISE_DATABASE_URL", raising=False)
    with pytest.raises(ValidationError, match="EDGEWISE_DISCREPANCY_READER=postgres needs"):
        Settings(_env_file=None, discrepancy_reader="postgres")
    ok = Settings(
        _env_file=None,
        discrepancy_reader="postgres",
        database_url="postgresql://u:p@h/d",
    )
    assert ok.discrepancy_reader == "postgres"
