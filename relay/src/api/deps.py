"""FastAPI dependencies: authentication, repositories and the inbound rate limiter."""

from __future__ import annotations

import hmac

from fastapi import Header

from src.core.config import get_settings
from src.core.exceptions import UnauthorizedError
from src.core.rate_limiter import TokenBucketRateLimiter
from src.db.repositories import Repositories

_api_limiter: TokenBucketRateLimiter | None = None


def get_api_rate_limiter() -> TokenBucketRateLimiter:
    """Return the process-wide inbound rate limiter."""
    global _api_limiter
    if _api_limiter is None:
        _api_limiter = TokenBucketRateLimiter(get_settings().rate_limit_requests_per_minute)
    return _api_limiter


def get_repos() -> Repositories:
    """Repositories over the shared MongoDB handle (cheap to construct)."""
    return Repositories()


def require_auth(authorization: str | None = Header(default=None)) -> str:
    """Validate the platform Bearer token and return the acting identity."""
    if not authorization or not authorization.startswith("Bearer "):
        raise UnauthorizedError("Missing or malformed Authorization Bearer token.", code="missing_token")
    token = authorization.removeprefix("Bearer ").strip()
    if not hmac.compare_digest(token.encode(), get_settings().relay_api_token.encode()):
        raise UnauthorizedError("Invalid API token.", code="invalid_token")
    return "demo-operator"
