"""Pytest fixtures for isolated database, FastAPI TestClient, and mocked AI."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.api.app import create_app
from src.core.config import get_settings
from src.db.database import db_session, init_db
from src.db.seed import seed_workflows


@pytest.fixture()
def test_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    db_file = tmp_path / "test_relay.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("RELAY_API_TOKEN", "test-token")
    monkeypatch.setenv("AI_PROVIDER_MODE", "mock")
    monkeypatch.setenv("WORKER_EMBEDDED", "false")
    monkeypatch.setenv("RATE_LIMIT_REQUESTS_PER_MINUTE", "1000")
    get_settings.cache_clear()

    # Reset singleton rate limiter
    import src.api.deps as deps_mod

    deps_mod._api_limiter = None

    init_db(f"sqlite:///{db_file.as_posix()}")
    with db_session() as session:
        seed_workflows(session)
    return db_file


@pytest.fixture()
def client(test_env: Path) -> Generator[TestClient, None, None]:
    app = create_app()
    with TestClient(app) as tc:
        yield tc


@pytest.fixture()
def auth_headers() -> dict[str, str]:
    return {"Authorization": "Bearer test-token"}
