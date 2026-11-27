"""Application configuration, loaded from environment variables / a git-ignored `.env`."""
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "Enterprise Multi-Agent Platform"
    # demo: no login, loopback clients only. production: X-API-Key per role (operator / approver / admin).
    app_mode: Literal["demo", "production"] = "demo"
    demo_allow_remote: bool = False
    operator_api_key: SecretStr | None = None
    approver_api_key: SecretStr | None = None
    admin_api_key: SecretStr | None = None

    database_url: str = "postgresql+psycopg://agents:agents_local_dev@localhost:5433/agents"

    # Router: rules (deterministic, default) | openai-compatible (optional; output validated, falls back to rules)
    router_provider: Literal["rules", "openai-compatible"] = "rules"
    llm_base_url: str = "https://api.openai.com/v1"
    llm_model: str = "gpt-4o-mini"
    llm_api_key: SecretStr | None = None
    llm_timeout_seconds: float = 20.0

    # Orchestration limits
    worker_threads: int = Field(default=4, ge=1, le=32)
    tool_max_attempts: int = Field(default=3, ge=1, le=6)
    tool_backoff_seconds: float = Field(default=0.05, ge=0, le=5)
    tool_timeout_seconds: float = Field(default=1.0, gt=0, le=60)
    default_max_tool_calls: int = Field(default=24, ge=1, le=500)
    default_max_cost_usd: float = Field(default=0.08, gt=0, le=100)
    default_max_seconds: float = Field(default=60, gt=0, le=3600)
    credit_limit_usd: float = Field(default=1000, ge=0)
    stale_after_seconds: float = Field(default=30, ge=1)
    recover_on_startup: bool = True

    rate_limit_per_minute: int = Field(default=240, ge=1)
    max_request_bytes: int = Field(default=200_000, ge=1024)
    cors_origins: str = "http://localhost:5430,http://127.0.0.1:5430"
    sample_data_dir: str = "../sample-data"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def psycopg_url(self) -> str:
        return self.database_url.replace("postgresql+psycopg://", "postgresql://", 1)


@lru_cache
def get_settings() -> Settings:
    return Settings()
