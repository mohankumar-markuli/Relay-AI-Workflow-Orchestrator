"""Application configuration loaded from environment variables."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# relay/src/core/config.py -> parents[2] == relay/
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"


class Settings(BaseSettings):
    """Typed runtime settings for the Relay API, worker, AI provider and rate limits."""

    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    relay_env: str = "development"
    relay_host: str = "0.0.0.0"
    relay_port: int = 8080
    relay_api_token: str = "relay-demo-token"

    # MongoDB. Use "mongomock://" for in-memory tests only (single process).
    mongodb_uri: str = "mongodb://localhost:27017"
    mongodb_db: str = "relay"
    mongodb_timeout_ms: int = 5000

    mock_world_url: str = "http://localhost:9210"

    # OpenRouter / AI provider
    openrouter_api_key: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_model: str = "google/gemini-2.0-flash-001"
    ai_provider_mode: str = "openrouter"  # "openrouter" | "mock"

    # Rate limiting, timeouts and retries
    rate_limit_requests_per_minute: int = 120
    ai_rate_limit_rpm: int = 30
    default_http_timeout_seconds: float = 10.0
    ai_timeout_seconds: float = 30.0
    max_node_retries: int = 3
    retry_base_delay_seconds: float = 1.0

    # Worker
    worker_poll_interval_seconds: float = 0.5
    worker_lease_seconds: int = 30
    worker_embedded: bool = False

    # Data files shipped with the capstone pack
    catalog_path: Path = DATA_DIR / "node_catalog.json"
    seed_workflows_path: Path = DATA_DIR / "seed_workflows.json"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
