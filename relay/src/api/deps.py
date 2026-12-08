"""FastAPI dependencies for authentication and rate limiting."""

from __future__ import annotations

import hmac

from fastapi import Header

from src.core.config import get_settings
from src.core.exceptions import UnauthorizedError
from src.core.rate_limiter import TokenBucketRateLimiter

_api_limiter: TokenBucketRateLimiter | None = None


def get_api_rate_limiter() -> TokenBucketRateLimiter:
    """Return singleton API inbound rate limiter."""
    global _api_limiter
    if _api_limiter is None:
        settings = get_settings()
        _api_limiter = TokenBucketRateLimiter(settings.rate_limit_requests_per_minute)
    return _api_limiter


def require_auth(authorization: str | None = Header(default=None)) -> str:
    """Validate Bearer token for platform endpoints and return the actor identity."""
    settings = get_settings()
    if not authorization or not authorization.startswith("Bearer "):
        raise UnauthorizedError("Missing or malformed Authorization Bearer token.", code="missing_token")
    token = authorization.removeprefix("Bearer ").strip()
    if not hmac.compare_digest(token, settings.relay_api_token):
        raise UnauthorizedError("Invalid API token.", code="invalid_token")
    return "demo-operator"
