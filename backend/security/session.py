"""Anonymous demo sessions (plan 7.3, 8.1, 8.7): cookie + CSRF, Origin/Host allowlists, optional access code."""

from __future__ import annotations

import hmac
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass

from backend.config import Settings
from backend.core.types import SessionPurgeHook
from backend.demo.limits import DemoLimiter, Limited
from backend.security.audit import audit


@dataclass
class Session:
    id: str
    csrf: str
    role: str
    created: float
    last_seen: float
    ip: str


class AccessDenied(Exception):
    pass


class LimitedError(Exception):
    def __init__(self, limited: Limited) -> None:
        super().__init__(limited.code)
        self.limited = limited


def client_ip(forwarded_for: str | None, peer: str | None, hops: int) -> str:
    """Plan 7.6 rule 7: take the entry hops-from-the-end of X-Forwarded-For; never a client-chosen position."""
    if forwarded_for and hops > 0:
        parts = [p.strip() for p in forwarded_for.split(",") if p.strip()]
        if len(parts) >= hops:
            return parts[-hops]
    return peer or "unknown"


class SessionManager:
    def __init__(self, s: Settings, limiter: DemoLimiter, clock: Callable[[], float] = time.time) -> None:
        self._s, self._limiter, self._clock = s, limiter, clock
        self._sessions: dict[str, Session] = {}
        self._hooks: list[SessionPurgeHook] = []

    def register_purge_hook(self, fn: SessionPurgeHook) -> None:
        self._hooks.append(fn)

    # -- host / origin -------------------------------------------------------------------------
    def host_allowed(self, host: str | None) -> bool:
        return bool(host) and host in self._s.hosts

    def origin_allowed(self, origin: str | None) -> bool:
        return bool(origin) and origin in self._s.origins

    # -- lifecycle ----------------------------------------------------------------------------
    def issue_demo_session(self, origin: str | None, ip: str, access_code: str | None = None) -> Session:
        if not self.origin_allowed(origin):
            raise AccessDenied("origin")
        if (lim := self._limiter.check_session_issue(ip)) is not None:
            raise LimitedError(lim)
        required = self._s.access_code_value
        if required and not hmac.compare_digest((access_code or "").encode(), required.encode()):
            raise AccessDenied("access_code")
        self.sweep()
        while len(self._sessions) >= self._s.demo_max_sessions:  # evict the oldest idle session
            oldest = min(self._sessions.values(), key=lambda x: x.last_seen)
            self.end(oldest.id)
        now = self._clock()
        sess = Session(secrets.token_urlsafe(32), secrets.token_urlsafe(24), "demo", now, now, ip)
        self._sessions[sess.id] = sess
        audit("session_issued", session=sess.id[:8])
        return sess

    def get(self, session_id: str | None) -> Session | None:
        sess = self._sessions.get(session_id or "")
        if sess is None:
            return None
        now = self._clock()
        if now - sess.last_seen > self._s.demo_session_idle_min * 60 or now - sess.created > self._s.demo_session_max_min * 60:
            self.end(sess.id)
            return None
        sess.last_seen = now
        return sess

    def csrf_ok(self, sess: Session, token: str | None) -> bool:
        return bool(token) and hmac.compare_digest(sess.csrf.encode(), (token or "").encode())

    def end(self, session_id: str) -> None:
        if self._sessions.pop(session_id, None) is not None:
            for hook in self._hooks:
                try:
                    hook(session_id)
                except Exception:  # a failing hook must not keep the session alive
                    pass
            audit("session_ended", session=session_id[:8])

    def sweep(self) -> None:
        now = self._clock()
        for sess in list(self._sessions.values()):
            if now - sess.last_seen > self._s.demo_session_idle_min * 60 or now - sess.created > self._s.demo_session_max_min * 60:
                self.end(sess.id)

    def count(self) -> int:
        return len(self._sessions)
