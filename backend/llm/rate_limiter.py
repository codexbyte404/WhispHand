"""Client-side Gemini request limiter (plan 6): at most GEMINI_MAX_RPM requests in any 60 s window.

Independent of the DemoLimiter's spend ceiling (the second line). acquire() waits when the window is full.
"""

from __future__ import annotations

import asyncio
import time
from collections import deque
from collections.abc import Callable


class RateLimiter:
    def __init__(self, max_rpm: int, clock: Callable[[], float] = time.monotonic, sleep=asyncio.sleep) -> None:
        self._max, self._clock, self._sleep = max_rpm, clock, sleep
        self._log: deque[float] = deque()
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        async with self._lock:
            while True:
                now = self._clock()
                while self._log and self._log[0] <= now - 60.0:
                    self._log.popleft()
                if len(self._log) < self._max:
                    self._log.append(now)
                    return
                await self._sleep(max(0.05, self._log[0] + 60.0 - now))
