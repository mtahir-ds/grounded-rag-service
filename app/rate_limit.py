"""Sliding window rate limiter (per process)."""

import time
from collections import defaultdict, deque

from app.errors import RateLimitedError

WINDOW_SECONDS = 60.0
MAX_TRACKED_KEYS = 10_000


class RateLimiter:
    """Allow ``limit`` calls per key in any 60 second window."""

    def __init__(self) -> None:
        self._hits: defaultdict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str, limit: int) -> None:
        """Record a call, raising ``RateLimitedError`` when over the limit."""
        now = time.monotonic()
        if len(self._hits) > MAX_TRACKED_KEYS:
            self._hits.clear()  # bound memory use
        hits = self._hits[key]
        while hits and now - hits[0] > WINDOW_SECONDS:
            hits.popleft()
        if len(hits) >= limit:
            raise RateLimitedError()
        hits.append(now)
