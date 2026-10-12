"""Settings loaded from the environment (EDGEWISE_ prefix); fails fast outside development."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, SecretStr, model_validator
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
    evaluation_reader: Literal["fixture", "postgres"] = "fixture"  # Wave 4 MR-C
    fixtures_dir: str | None = None  # defaults to docs/api/fixtures in the repository

    # Wave 4 MR-A, B20 (WAVE-04-ACCEPTANCE §4.5–§4.7): Groq through its OpenAI-compatible API,
    # strict JSON Schema, no provider-hosted tools. Disabled until D5; see _llm_needs_its_gate.
    llm_provider: Literal["groq"] = "groq"
    llm_url: str = "https://api.groq.com/openai/v1"
    llm_model: str = "openai/gpt-oss-120b"
    # Configured, NOT yet enforced across workers: MR-A is serial by construction (only G5a calls the
    # model, one call at a time). MR-D enforces one in-flight explanation (record §4.5).
    llm_max_concurrency: int = Field(default=1, ge=1)
    llm_max_tokens: int = Field(default=4096, gt=0)
    llm_input_margin_tokens: int = Field(default=256, ge=0)
    llm_price_ref: str | None = None  # an llm_prices row recorded under D5
    llm_tokenizer_ref: str | None = None
    llm_daily_calls: int = Field(default=25, ge=0)
    escalation_band: str | None = None  # reserved for B10; unused until it is approved
    budget_cents_total: int | None = Field(default=None, ge=0)
    llm_enabled: bool = False
    # The one provider secret (B20). No EDGEWISE_ prefix, by the record's decision.
    groq_api_key: SecretStr | None = Field(default=None, validation_alias="GROQ_API_KEY")

    @model_validator(mode="after")
    def _llm_needs_its_gate(self) -> Settings:
        """A-9: enabling the model needs every input of the reservation bound and the key."""
        if self.llm_enabled:
            missing = [
                name
                for name, value in (
                    ("EDGEWISE_BUDGET_CENTS_TOTAL", self.budget_cents_total),
                    ("EDGEWISE_LLM_PRICE_REF", self.llm_price_ref),
                    ("EDGEWISE_LLM_TOKENIZER_REF", self.llm_tokenizer_ref),
                    ("GROQ_API_KEY", self.groq_api_key),
                )
                if not value
            ]
            if missing:
                raise ValueError(
                    "EDGEWISE_LLM_ENABLED=true needs the spend cap, price, tokenizer and key "
                    f"(D5); missing: {', '.join(missing)}"
                )
        return self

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
