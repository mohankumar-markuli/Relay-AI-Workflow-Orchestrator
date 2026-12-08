"""Unit tests for TokenBucketRateLimiter and FastAPI 429 middleware."""

from __future__ import annotations

from fastapi.testclient import TestClient

from src.core.rate_limiter import TokenBucketRateLimiter


def test_token_bucket_allows_and_blocks() -> None:
    limiter = TokenBucketRateLimiter(requests_per_minute=60, burst=2)
    d1 = limiter.check("client-a")
    d2 = limiter.check("client-a")
    d3 = limiter.check("client-a")

    assert d1.allowed is True
    assert d1.remaining == 1
    assert d2.allowed is True
    assert d2.remaining == 0
    assert d3.allowed is False
    assert d3.reset_after_seconds > 0

    # Different key has its own bucket
    assert limiter.check("client-b").allowed is True


def test_api_returns_429_when_rate_limit_exceeded(client: TestClient, auth_headers: dict[str, str]) -> None:
    import src.api.deps as deps_mod

    deps_mod._api_limiter = TokenBucketRateLimiter(requests_per_minute=2, burst=2)

    r1 = client.get("/workflows", headers=auth_headers)
    r2 = client.get("/workflows", headers=auth_headers)
    r3 = client.get("/workflows", headers=auth_headers)

    assert r1.status_code == 200
    assert "X-RateLimit-Limit" in r1.headers
    assert r2.status_code == 200
    assert r3.status_code == 429
    assert r3.json()["error"]["code"] == "rate_limit_exceeded"
    assert "Retry-After" in r3.headers
