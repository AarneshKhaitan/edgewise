"""Settings loaded from the environment (EDGEWISE_ prefix); fails fast outside development."""

from __future__ import annotations

from pydantic import model_validator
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
