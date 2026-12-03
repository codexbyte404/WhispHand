"""Per-session in-memory state for demo mode (plan 7.11, 8.7). No disk access, no content logging."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from backend.config import Settings

DRAFT_MAX_BYTES = 8192


@dataclass
class SessionData:
    created: float
    last_seen: float
    app_open: str | None = None
    drafts: list[dict[str, Any]] = field(default_factory=list)


class DraftLimit(Exception):
    pass


class DemoStore:
    def __init__(self, settings: Settings, clock: Callable[[], float] = time.time) -> None:
        self._s, self._clock = settings, clock
        self._sessions: dict[str, SessionData] = {}

    def open_session(self, session_id: str) -> None:
        now = self._clock()
        self._sessions[session_id] = SessionData(created=now, last_seen=now)

    def has(self, session_id: str | None) -> bool:
        return session_id in self._sessions

    def touch(self, session_id: str) -> None:
        d = self._sessions.get(session_id)
        if d:
            d.last_seen = self._clock()

    def set_app_open(self, session_id: str, name: str) -> None:
        if (d := self._sessions.get(session_id)) is not None:
            d.app_open = name

    def add_draft(self, session_id: str, draft: dict[str, Any]) -> None:
        d = self._sessions.get(session_id)
        if d is None:
            raise DraftLimit("session")
        size = sum(len(str(draft.get(k) or "").encode("utf-8")) for k in ("to", "subject", "body"))
        if len(d.drafts) >= self._s.demo_max_drafts_per_session or size > DRAFT_MAX_BYTES:
            raise DraftLimit("draft_limit")
        d.drafts.append({**draft, "state": "saved_unsent"})

    def drafts(self, session_id: str) -> list[dict[str, Any]]:
        d = self._sessions.get(session_id)
        return [dict(x) for x in d.drafts] if d else []

    def purge(self, session_id: str) -> None:
        self._sessions.pop(session_id, None)

    def count(self) -> int:
        return len(self._sessions)
