"""Application configuration.

All configuration is environment-driven (12-factor). No secret ever has a usable
default: the only defaults present are safe local-development values, and
:meth:`Settings.validate_production` refuses to boot a production process with
placeholder secrets.
"""

from __future__ import annotations

import secrets
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[4]
API_ROOT = Path(__file__).resolve().parents[2]

LLMProvider = Literal["anthropic", "openai", "gemini", "heuristic"]
EmbeddingProvider = Literal["openai", "gemini", "hashing"]

_PLACEHOLDER_SECRETS = {
    "",
    "change-me",
    "change-me-in-production-use-a-long-random-string",
    "secret",
}


def _split_csv(value: str | list[str] | None) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [v.strip() for v in value if str(v).strip()]
    return [part.strip() for part in value.split(",") if part.strip()]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(REPO_ROOT / ".env", API_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # ---------- Core ----------
    app_env: Literal["development", "production", "test"] = "development"
    app_name: str = "JobPilot"
    log_level: str = "INFO"
    api_port: int = 8000
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:3000"]
    )

    # ---------- Database ----------
    database_url: str = "sqlite:///./jobpilot.db"

    # ---------- Redis / queue ----------
    redis_url: str = ""

    # ---------- Security ----------
    jwt_secret: str = "dev-only-insecure-secret-do-not-use-in-production"
    jwt_algorithm: str = "HS256"
    access_token_ttl_minutes: int = 60
    refresh_token_ttl_days: int = 30
    allow_registration: bool = True
    rate_limit_per_minute: int = 120

    # ---------- LLM ----------
    llm_provider: LLMProvider = "heuristic"
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    google_api_key: str = ""
    llm_fast_model: str = "claude-haiku-4-5-20251001"
    llm_strong_model: str = "claude-sonnet-5"
    llm_max_output_tokens: int = 4096
    llm_timeout_seconds: float = 90.0
    ai_monthly_budget_usd: float = 10.0

    # ---------- Embeddings ----------
    embedding_provider: EmbeddingProvider = "hashing"
    embedding_model: str = "text-embedding-3-small"
    embedding_dimensions: int = 768

    # ---------- Job sources ----------
    job_sources_enabled: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: [
            "remotive",
            "arbeitnow",
            "jobicy",
            "remoteok",
            "greenhouse",
            "lever",
            "ashby",
            "workday",
            "smartrecruiters",
            "adzuna",
        ]
    )
    # ATS company board tokens / slugs
    greenhouse_boards: Annotated[list[str], NoDecode] = Field(default_factory=list)
    lever_companies: Annotated[list[str], NoDecode] = Field(default_factory=list)
    ashby_orgs: Annotated[list[str], NoDecode] = Field(default_factory=list)
    # Extra Workday tenants beyond the built-in list, format: "tenant|instance|site"
    workday_tenants: Annotated[list[str], NoDecode] = Field(default_factory=list)
    # Extra SmartRecruiters company IDs beyond the built-in list
    smartrecruiters_companies: Annotated[list[str], NoDecode] = Field(default_factory=list)
    # Adzuna
    adzuna_app_id: str = ""
    adzuna_app_key: str = ""
    adzuna_country: str = "in"
    job_source_user_agent: str = "JobPilot/1.0 (personal job search assistant)"
    job_source_rate_limit_rps: float = 1.0
    ingestion_max_jobs_per_source: int = 200

    # ---------- Instant alerts (Telegram / Discord) ----------
    # Set TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID to get push notifications on any
    # new high-match job the moment it is ingested.
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    # Discord webhook URL — alternative to Telegram.
    discord_webhook_url: str = ""
    # Minimum match score (0–100) that triggers an instant push alert.
    alert_match_threshold: float = 70.0
    # How often Celery Beat / the scheduler re-runs discovery (minutes).
    alert_poll_minutes: int = 30

    # ---------- Files ----------
    storage_dir: str = "./storage"
    max_upload_mb: int = 10

    # ---------- Analytics ----------
    min_sample_size: int = 8

    # -------------------------------------------------- validators
    @field_validator(
        "cors_origins",
        "job_sources_enabled",
        "greenhouse_boards",
        "lever_companies",
        "ashby_orgs",
        "workday_tenants",
        "smartrecruiters_companies",
        mode="before",
    )
    @classmethod
    def _parse_csv(cls, value: object) -> list[str]:
        return _split_csv(value)  # type: ignore[arg-type]

    @field_validator("log_level")
    @classmethod
    def _upper(cls, value: str) -> str:
        return value.upper()

    # -------------------------------------------------- derived
    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    @property
    def queue_enabled(self) -> bool:
        """True when a Redis broker is configured (Celery path)."""
        return bool(self.redis_url)

    @property
    def storage_path(self) -> Path:
        path = Path(self.storage_dir)
        if not path.is_absolute():
            path = API_ROOT / path
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    def api_key_for_provider(self, provider: str) -> str:
        return {
            "anthropic": self.anthropic_api_key,
            "openai": self.openai_api_key,
            "gemini": self.google_api_key,
        }.get(provider, "")

    @property
    def effective_llm_provider(self) -> LLMProvider:
        """Fall back to the deterministic provider when the selected one has no key.

        This is what makes the product usable with no AI credentials at all.
        """
        if self.llm_provider == "heuristic":
            return "heuristic"
        return self.llm_provider if self.api_key_for_provider(self.llm_provider) else "heuristic"

    @property
    def effective_embedding_provider(self) -> EmbeddingProvider:
        if self.embedding_provider == "hashing":
            return "hashing"
        key = "openai" if self.embedding_provider == "openai" else "gemini"
        return self.embedding_provider if self.api_key_for_provider(key) else "hashing"

    def validate_production(self) -> list[str]:
        """Return a list of fatal configuration problems for production boots."""
        problems: list[str] = []
        if not self.is_production:
            return problems
        if self.jwt_secret in _PLACEHOLDER_SECRETS or self.jwt_secret.startswith("dev-only"):
            problems.append("JWT_SECRET must be set to a strong random value in production.")
        if len(self.jwt_secret) < 32:
            problems.append("JWT_SECRET must be at least 32 characters.")
        if self.is_sqlite:
            problems.append("DATABASE_URL must point at PostgreSQL in production.")
        if "*" in self.cors_origins:
            problems.append("CORS_ORIGINS must not be '*' in production.")
        return problems


@lru_cache
def get_settings() -> Settings:
    return Settings()


def generate_secret() -> str:
    return secrets.token_urlsafe(48)


settings = get_settings()
