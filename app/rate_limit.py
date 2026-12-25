"""In-memory per-user sliding-window rate limiter."""

from __future__ import annotations

import time
from collections import defaultdict, deque
from threading import Lock
from typing import Callable


class RateLimiter:
    def __init__(self, max_requests: int, window_seconds: float, clock: Callable[[], float] = time.monotonic):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._clock = clock
        self._hits: dict[int, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def _prune(self, user_id: int, now: float) -> deque[float]:
        hits = self._hits[user_id]
        while hits and now - hits[0] >= self.window_seconds:
            hits.popleft()
        return hits

    def check(self, user_id: int) -> float:
        """Register a hit. Returns 0 if allowed, otherwise seconds until the next slot."""
        with self._lock:
            now = self._clock()
            hits = self._prune(user_id, now)
            if len(hits) >= self.max_requests:
                return max(0.0, self.window_seconds - (now - hits[0]))
            hits.append(now)
            return 0.0

    def reset(self, user_id: int) -> None:
        with self._lock:
            self._hits.pop(user_id, None)
