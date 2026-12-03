"""DemoLimiter: independent rate limits and quotas for the public demo (plan 7.11, 8.7, X2).

Sliding-window logs: an event at time t0 stops counting at t0 + window (strict). A denied check records nothing.
Imports neither llm.rate_limiter nor google-genai.
"""

from __future__ import annotations

import math
import time
from collections import OrderedDict, deque
from collections.abc import Callable
from dataclasses import dataclass

from backend.config import Settings

HOUR, DAY, TEN_MIN = 3600.0, 86400.0, 600.0


@dataclass(frozen=True)
class Limited:
    status: int  # 429 rate_limited | 503 unavailable
    code: str
    retry_after_s: int | None = None


class _Log:
    def __init__(self) -> None:
        self.d: deque[float] = deque()

    def count(self, now: float, window: float) -> int:
        while self.d and self.d[0] <= now - window:
            self.d.popleft()
        return len(self.d)

    def add(self, now: float) -> None:
        self.d.append(now)

    def retry_after(self, now: float, window: float) -> int:
        return max(1, math.ceil(self.d[0] + window - now)) if self.d else 1


class DemoLimiter:
    def __init__(self, s: Settings, clock: Callable[[], float] = time.monotonic) -> None:
        self._s, self._clock = s, clock
        self._issue: OrderedDict[str, _Log] = OrderedDict()
        self._by_session: dict[str, _Log] = {}
        self._by_ip: dict[str, _Log] = {}
        self._hour, self._day, self._gemini = _Log(), _Log(), _Log()
        self._active = 0

    # -- sessions ---------------------------------------------------------------------------
    def check_session_issue(self, ip: str) -> Limited | None:
        now = self._clock()
        log = self._issue.get(ip) or _Log()
        if log.count(now, HOUR) >= self._s.demo_sessions_per_ip_per_hour:
            return Limited(429, "rate_limited", log.retry_after(now, HOUR))
        log.add(now)
        self._issue[ip] = log
        self._issue.move_to_end(ip)
        while len(self._issue) > 4 * self._s.demo_max_sessions:  # bound our own memory (LRU)
            self._issue.popitem(last=False)
        return None

    # -- tasks ------------------------------------------------------------------------------
    def check_task(self, session_id: str, ip: str) -> Limited | None:
        s, now = self._s, self._clock()
        if (lim := self.check_gemini_budget()) is not None:
            return lim
        if self._day.count(now, DAY) >= s.demo_global_tasks_per_day:
            return Limited(503, "unavailable", self._day.retry_after(now, DAY))
        sl, il = self._by_session.get(session_id) or _Log(), self._by_ip.get(ip) or _Log()
        if sl.count(now, TEN_MIN) >= s.demo_tasks_per_session_per_10min:
            return Limited(429, "rate_limited", sl.retry_after(now, TEN_MIN))
        if il.count(now, TEN_MIN) >= s.demo_tasks_per_ip_per_10min:
            return Limited(429, "rate_limited", il.retry_after(now, TEN_MIN))
        if self._hour.count(now, HOUR) >= s.demo_global_tasks_per_hour:
            return Limited(429, "rate_limited", self._hour.retry_after(now, HOUR))
        if self._active >= s.demo_max_active_tasks_global:
            return Limited(503, "unavailable", None)
        for log in (sl, il, self._hour, self._day):  # all records written together on success
            log.add(now)
        self._by_session[session_id], self._by_ip[ip] = sl, il
        self._active += 1
        for table in (self._by_ip,):  # drop empty keys so the table cannot outgrow the hourly limit
            for k in [k for k, v in table.items() if v.count(now, TEN_MIN) == 0]:
                del table[k]
        return None

    def release_slot(self) -> None:
        self._active = max(0, self._active - 1)

    def forget_session(self, session_id: str) -> None:
        self._by_session.pop(session_id, None)

    # -- Gemini spend ceiling ---------------------------------------------------------------
    def check_gemini_budget(self) -> Limited | None:
        now = self._clock()
        if self._gemini.count(now, DAY) >= self._s.demo_global_gemini_calls_per_day:
            return Limited(503, "unavailable", self._gemini.retry_after(now, DAY))
        return None

    def record_gemini_call(self) -> None:
        """Called by GeminiClient once per outbound request, retries included."""
        now = self._clock()
        self._gemini.add(now)
        while len(self._gemini.d) > 2 * self._s.demo_global_gemini_calls_per_day:
            self._gemini.d.popleft()
