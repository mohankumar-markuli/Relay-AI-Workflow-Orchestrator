"""Pytest fixtures: isolated in-memory MongoDB (mongomock), FastAPI TestClient, auth."""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient

from src.api.app import create_app
from src.core.config import get_settings
from src.db.mongo import init_db
from src.db.repositories import Repositories
from src.db.seed import seed_workflows


@pytest.fixture()
def repos(monkeypatch: pytest.MonkeyPatch) -> Repositories:
    monkeypatch.setenv("MONGODB_URI", "mongomock://")
    monkeypatch.setenv("MONGODB_DB", "relay_test")
    monkeypatch.setenv("RELAY_API_TOKEN", "test-token")
    monkeypatch.setenv("AI_PROVIDER_MODE", "mock")
    monkeypatch.setenv("WORKER_EMBEDDED", "false")
    monkeypatch.setenv("RATE_LIMIT_REQUESTS_PER_MINUTE", "1000")
    monkeypatch.setenv("RETRY_BASE_DELAY_SECONDS", "0.01")
    get_settings.cache_clear()

    import src.api.deps as deps_mod

    deps_mod._api_limiter = None

    db = init_db("mongomock://", "relay_test")  # fresh in-memory database per test
    r = Repositories(db)
    seed_workflows(r)
    return r


@pytest.fixture()
def client(repos: Repositories) -> Generator[TestClient, None, None]:
    with TestClient(create_app()) as tc:
        yield tc


@pytest.fixture()
def auth_headers() -> dict[str, str]:
    return {"Authorization": "Bearer test-token"}
