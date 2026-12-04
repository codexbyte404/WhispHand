"""Local-mode sessions (plan 8.1): one-time launch tokens for `dashboard` and `overlay`, cookie + CSRF, loopback only."""

from __future__ import annotations

import hmac
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass

from backend.security.audit import audit

TOKEN_TTL_S = 60.0
ABSOLUTE_S, IDLE_S = 12 * 3600.0, 2 * 3600.0


@dataclass
class LocalSession:
    id: str
    csrf: str
    role: str
    created: float
    last_seen: float


class LocalSessionManager:
    def __init__(self, port: int, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self._tokens: dict[str, tuple[str, float]] = {}
        self._sessions: dict[str, LocalSession] = {}
        self.hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        self.origins = {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}

    def issue_launch_token(self, role: str) -> str:
        if role not in ("dashboard", "overlay"):
            raise ValueError("role")
        tok = secrets.token_urlsafe(32)
        self._tokens[tok] = (role, self._clock() + TOKEN_TTL_S)
        return tok

    def exchange(self, token: str | None, origin: str | None) -> LocalSession | None:
        if not self.origin_allowed(origin) or not token:
            return None
        entry = self._tokens.pop(token, None)  # single use
        if entry is None or self._clock() > entry[1]:
            return None
        now = self._clock()
        s = LocalSession(secrets.token_urlsafe(32), secrets.token_urlsafe(24), entry[0], now, now)
        self._sessions[s.id] = s
        audit("session_issued", role=s.role)
        return s

    def host_allowed(self, host: str | None) -> bool:
        return bool(host) and host in self.hosts

    def origin_allowed(self, origin: str | None) -> bool:
        return bool(origin) and origin in self.origins

    def get(self, sid: str | None) -> LocalSession | None:
        s = self._sessions.get(sid or "")
        if s is None:
            return None
        now = self._clock()
        if now - s.created > ABSOLUTE_S or now - s.last_seen > IDLE_S:
            self.end(s.id)
            return None
        s.last_seen = now
        return s

    def has_role(self, role: str) -> bool:
        """True while a signed-in session with this role exists (the launcher uses it to confirm the dashboard opened)."""
        return any(s.role == role for s in self._sessions.values())

    def csrf_ok(self, s: LocalSession, token: str | None) -> bool:
        return bool(token) and hmac.compare_digest(s.csrf.encode(), (token or "").encode())

    def end(self, sid: str) -> None:
        self._sessions.pop(sid, None)
