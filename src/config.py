from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings.

    Note: API and Worker MUST load separate env sets in deployment:
    - API MUST NOT receive Dagster URLs or OPENAI_API_KEY.
    - Worker receives Dagster/LLM settings and a DB role without Approval write privileges.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Shared App
    app_name: str = "Pipeline RCA Agent"
    app_env: Literal["development", "production", "test"] = "development"
    app_port: int = Field(default=8000, ge=1, le=65535)
    app_host: str = "0.0.0.0"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    cors_origins: str = "http://localhost:3000"
    policy_dir: str = "policy"

    # Database (supports PostgreSQL+psycopg and SQLite)
    database_url: str = "sqlite:///./data/app.db"

    # Auth / Security (API only)
    session_cookie_name: str = "vsf_session"
    session_cookie_secure: bool = False
    session_ttl_hours: int = Field(default=24, ge=1, le=168)
    allowed_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    login_rate_limit_per_minute: int = Field(default=15, ge=1)
    decision_rate_limit_per_minute: int = Field(default=30, ge=1)

    # Worker / LLM / Actions (Worker only)
    openai_api_key: str = ""
    model_name: str = "gpt-4o-mini"
    use_fake_llm: bool = True
    actions_enabled: bool = True
    worker_id: str = "worker-local-1"
    worker_poll_interval_seconds: int = Field(default=15, ge=1, le=300)
    worker_lease_seconds: int = Field(default=120, ge=10, le=600)
    worker_heartbeat_stale_seconds: int = Field(default=60, ge=10, le=600)


@lru_cache
def get_settings() -> Settings:
    return Settings()
