"""Rate limiting, daily investigation cap, and concurrency guard."""

import asyncio
import math
import time
from collections import defaultdict, deque
from datetime import datetime, timezone

from fastapi import HTTPException


class RateLimiter:
    """In-memory per-IP sliding window rate limiter (requests per 60 seconds)."""

    def __init__(self, max_per_minute: int, time_fn=time.monotonic):
        self.max_per_minute = max_per_minute
        self.time_fn = time_fn
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, client_ip: str) -> None:
        now = self.time_fn()
        window_start = now - 60.0
        timestamps = self._hits[client_ip]

        while timestamps and timestamps[0] <= window_start:
            timestamps.popleft()

        if len(timestamps) >= self.max_per_minute:
            retry_after = max(1, math.ceil(60.0 - (now - timestamps[0])))
            raise HTTPException(
                status_code=429,
                detail="Rate limit exceeded. Try again shortly.",
                headers={"Retry-After": str(retry_after)},
            )

        timestamps.append(now)


class DailyQuotaCounter:
    """Caps real agent runs per UTC day, resetting automatically at midnight UTC."""

    def __init__(self, daily_limit: int, date_fn=None):
        self.daily_limit = daily_limit
        self.date_fn = date_fn or (lambda: datetime.now(timezone.utc).date())
        self._current_date = self.date_fn()
        self._count = 0

    def _roll_if_new_day(self) -> None:
        today = self.date_fn()
        if today != self._current_date:
            self._current_date = today
            self._count = 0

    def check(self) -> None:
        self._roll_if_new_day()
        if self._count >= self.daily_limit:
            raise HTTPException(
                status_code=429,
                detail=(
                    f"Daily investigation limit ({self.daily_limit}) reached. "
                    "Try again after midnight UTC."
                ),
            )

    def increment(self) -> None:
        self._roll_if_new_day()
        self._count += 1


async def acquire_or_503(semaphore: asyncio.Semaphore) -> None:
    """Acquire a single-slot semaphore immediately, or fail fast with HTTP 503."""
    if semaphore.locked():
        raise HTTPException(
            status_code=503,
            detail="Another investigation is running, try again shortly",
        )
    await semaphore.acquire()
