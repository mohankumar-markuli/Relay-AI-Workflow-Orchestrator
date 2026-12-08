"""Thread-safe Token Bucket rate limiter for inbound API and outbound AI/HTTP calls."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass


@dataclass
class RateLimitDecision:
    """Result of a rate-limit check."""

    allowed: bool
    limit: int
    remaining: int
    reset_after_seconds: float


@dataclass
class _Bucket:
    tokens: float
    last_refill: float


class TokenBucketRateLimiter:
    """In-memory per-key Token Bucket rate limiter.

    Supports both non-blocking checks (for API middleware) and blocking waits
    (for outbound AI provider / HTTP calls).
    """

    def __init__(self, requests_per_minute: int, burst: int | None = None) -> None:
        self.limit = max(1, requests_per_minute)
        self.capacity = float(burst if burst is not None else self.limit)
        self.refill_rate = self.limit / 60.0  # tokens per second
        self._buckets: dict[str, _Bucket] = {}
        self._lock = threading.Lock()

    def _refill(self, bucket: _Bucket, now: float) -> None:
        elapsed = max(0.0, now - bucket.last_refill)
        bucket.tokens = min(self.capacity, bucket.tokens + elapsed * self.refill_rate)
        bucket.last_refill = now

    def check(self, key: str = "global", cost: float = 1.0) -> RateLimitDecision:
        """Attempt to consume `cost` tokens without blocking."""
        now = time.monotonic()
        with self._lock:
            bucket = self._buckets.get(key)
            if bucket is None:
                bucket = _Bucket(tokens=self.capacity, last_refill=now)
                self._buckets[key] = bucket
            self._refill(bucket, now)

            if bucket.tokens >= cost:
                bucket.tokens -= cost
                remaining = int(bucket.tokens)
                deficit = self.capacity - bucket.tokens
                reset_after = deficit / self.refill_rate if self.refill_rate > 0 else 0.0
                return RateLimitDecision(
                    allowed=True,
                    limit=self.limit,
                    remaining=remaining,
                    reset_after_seconds=round(reset_after, 2),
                )

            needed = cost - bucket.tokens
            wait_seconds = needed / self.refill_rate if self.refill_rate > 0 else 60.0
            return RateLimitDecision(
                allowed=False,
                limit=self.limit,
                remaining=0,
                reset_after_seconds=round(wait_seconds, 2),
            )

    def acquire(self, key: str = "global", cost: float = 1.0, timeout: float = 10.0) -> bool:
        """Block until tokens are available or timeout expires."""
        deadline = time.monotonic() + timeout
        while True:
            decision = self.check(key=key, cost=cost)
            if decision.allowed:
                return True
            remaining_wait = deadline - time.monotonic()
            if remaining_wait <= 0:
                return False
            time.sleep(min(decision.reset_after_seconds, remaining_wait, 0.25))
