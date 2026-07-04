"""Per-user token-bucket rate limiting for the expensive endpoints (query, AI chat).

In-process by design (ADR-002: single backend instance in DuckDB mode). With N replicas in
ClickHouse mode the effective limit is N x the configured rate — acceptable; a Redis-backed
limiter is the upgrade path if that ever matters. A limit of 0 disables the check.
"""

from __future__ import annotations

import math
import threading
import time
from collections.abc import Callable

from fastapi import Depends, HTTPException, status

from upm_backend.config import Settings, get_settings
from upm_backend.deps import UserContext, get_user_context


class TokenBucket:
    """Starts full; refills at rate/60 tokens per second up to `rate`."""

    __slots__ = ("tokens", "rate", "updated")

    def __init__(self, rate: int) -> None:
        self.rate = float(rate)
        self.tokens = float(rate)
        self.updated = time.monotonic()

    def acquire(self, rate: int) -> float:
        """Take one token. Returns 0.0 on success, else seconds until one is available."""
        now = time.monotonic()
        if rate != self.rate:  # config changed at runtime (tests) — resize
            self.rate = float(rate)
            self.tokens = min(self.tokens, self.rate)
        self.tokens = min(self.rate, self.tokens + (now - self.updated) * self.rate / 60.0)
        self.updated = now
        if self.tokens >= 1.0:
            self.tokens -= 1.0
            return 0.0
        return (1.0 - self.tokens) * 60.0 / self.rate


_buckets: dict[tuple[str, int], TokenBucket] = {}
_lock = threading.Lock()


def _acquire(bucket: str, user_id: int, rate: int) -> float:
    with _lock:
        tb = _buckets.get((bucket, user_id))
        if tb is None:
            tb = _buckets[(bucket, user_id)] = TokenBucket(rate)
        return tb.acquire(rate)


def reset_buckets() -> None:
    """Test hook: forget all bucket state."""
    with _lock:
        _buckets.clear()


def rate_limited(bucket: str, per_min: Callable[[Settings], int]):
    """Dependency factory: 429 + Retry-After when the caller exhausts their bucket."""

    def _dep(
        ctx: UserContext = Depends(get_user_context),
        settings: Settings = Depends(get_settings),
    ) -> None:
        limit = per_min(settings)
        if limit <= 0:
            return
        wait = _acquire(bucket, ctx.user.id, limit)
        if wait > 0:
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "rate limit exceeded",
                headers={"Retry-After": str(math.ceil(wait))},
            )

    return _dep
