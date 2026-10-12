"""Settings loaded from the environment (EDGEWISE_ prefix); fails fast outside development."""

from __future__ import annotations

from typing import Literal

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="EDGEWISE_", env_file=".env", extra="ignore")

    environment: str = "development"
    database_url: str | None = None
    redis_url: str | None = None
    ready_deadline_ms: int = 500  # whole /ready endpoint, not per probe
    log_level: str = "INFO"
    git_sha: str = "unknown"
    cors_origins: str = ""  # comma-separated
    blob_uri: str | None = None  # content-addressed store for raw provider payloads
    odds_api_key: SecretStr | None = None

    # Authentication boundary (Wave 1 record 2.4). Fail-closed by default: with no verifier
    # configured a protected route answers 501, never 200. `disabled` serves the routes
    # anonymously, is for local development only, and is refused outside development.
    auth_mode: Literal["required", "disabled"] = "required"
    # Which identity /api/me and the data routes see when auth is disabled (development only).
    dev_identity: Literal["analyst", "privileged", "pending"] = "analyst"

    # Readers are chosen by configuration, never by environment: an environment check is how a
    # stub reaches production. Wave 2 adds the Postgres discrepancy reader.
    discrepancy_reader: Literal["fixture", "postgres"] = "fixture"
    feed_health_reader: Literal["fixture", "postgres"] = "fixture"  # Wave 3 §4.8
    health_policy_path: str | None = None  # defaults to config/wave3/health-policy-v1.json
    session_reader: Literal["fixture", "postgres"] = "fixture"
    fixtures_dir: str | None = None  # defaults to docs/api/fixtures in the repository

    @model_validator(mode="after")
    def _postgres_reader_needs_a_database(self) -> Settings:
        if self.session_reader == "postgres" and not self.database_url:
            raise ValueError("EDGEWISE_SESSION_READER=postgres needs EDGEWISE_DATABASE_URL")
        return self

    @model_validator(mode="after")
    def _postgres_discrepancy_reader_needs_a_database(self) -> Settings:
        if self.discrepancy_reader == "postgres" and not self.database_url:
            raise ValueError("EDGEWISE_DISCREPANCY_READER=postgres needs EDGEWISE_DATABASE_URL")
        return self

    @model_validator(mode="after")
    def _postgres_health_reader_needs_a_database(self) -> Settings:
        if self.feed_health_reader == "postgres" and not self.database_url:
            raise ValueError("EDGEWISE_FEED_HEALTH_READER=postgres needs EDGEWISE_DATABASE_URL")
        return self

    @model_validator(mode="after")
    def _refuse_disabled_auth_outside_development(self) -> Settings:
        if self.auth_mode == "disabled" and self.environment != "development":
            raise ValueError(
                "EDGEWISE_AUTH_MODE=disabled is for local development only; refusing to start "
                f"with EDGEWISE_ENVIRONMENT={self.environment!r}"
            )
        return self

    @model_validator(mode="after")
    def _require_services_outside_development(self) -> Settings:
        if self.environment != "development":
            missing = [
                f"EDGEWISE_{name.upper()}"
                for name in ("database_url", "redis_url")
                if not getattr(self, name)
            ]
            if missing:
                raise ValueError(f"missing required settings: {', '.join(missing)}")
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


def load_settings() -> Settings:
    return Settings()
