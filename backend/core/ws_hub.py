"""Authenticated per-session WebSocket hub (plan 7.4, X16, X22). The only sender of /ws/events messages."""

from __future__ import annotations

import logging
import secrets
import time
from collections.abc import Callable
from typing import Any

from fastapi import WebSocket

from backend.config import Settings
from backend.core import event_bus as eb
from backend.security.audit import strip_grant_keys

log = logging.getLogger("whisphand.hub")

_ROUTES = {
    eb.EVT_TASK_UPDATE: "task_update",
    eb.EVT_ACTIVITY: "activity",
    eb.EVT_CONFIRMATION_REQUESTED: "permission_request",
    eb.EVT_CONFIRMATION_RESOLVED: "confirmation_resolved",
}


def envelope(type_: str, payload: dict[str, Any], correlation_id: str | None = None) -> dict[str, Any]:
    return {"v": 1, "type": type_, "id": secrets.token_hex(16), "ts": time.time(), "correlation_id": correlation_id, "payload": payload}


class WsHub:
    def __init__(self, s: Settings, bus: eb.EventBus, status_fn: Callable[[str | None], dict[str, Any]],
                 pending_fn: Callable[[str | None], list[dict[str, Any]]]) -> None:
        self._s, self._status, self._pending = s, status_fn, pending_fn
        self._socks: dict[str | None, set[WebSocket]] = {}
        self._latest: dict[str | None, dict[str, Any]] = {}  # latest task_update per session (replay on hello)
        self.dropped = 0
        for topic, type_ in _ROUTES.items():
            bus.subscribe(topic, self._make(type_))

    def _make(self, type_: str):
        async def handler(p: dict[str, Any]) -> None:
            await self._route(type_, p)

        return handler

    def _key(self, p: dict[str, Any]) -> tuple[bool, str | None]:
        sid = p.get("session_id")
        if self._s.is_demo and sid is None:
            return False, None  # demo payloads must carry a session id: drop and count
        return True, (sid if self._s.is_demo else None)

    async def _route(self, type_: str, p: dict[str, Any]) -> None:
        ok, key = self._key(p)
        if not ok:
            self.dropped += 1
            return
        clean = strip_grant_keys({k: v for k, v in p.items() if k != "session_id"})
        corr = clean.get("correlation_id")
        if type_ == "task_update":
            self._latest[key] = clean
        await self.send_to_session(key, type_, clean, corr)

    async def send_to_session(self, session_id: str | None, type_: str, payload: dict[str, Any], correlation_id: str | None = None) -> None:
        msg = envelope(type_, strip_grant_keys(payload), correlation_id)
        for ws in list(self._socks.get(session_id, ())):
            try:
                await ws.send_json(msg)
            except Exception:
                self.disconnect(ws, session_id)

    # -- connections ---------------------------------------------------------------------------
    def connect(self, ws: WebSocket, session_id: str | None) -> bool:
        socks = self._socks.setdefault(session_id, set())
        if self._s.is_demo and len(socks) >= self._s.demo_max_ws_per_session:
            return False
        socks.add(ws)
        return True

    def disconnect(self, ws: WebSocket, session_id: str | None) -> None:
        socks = self._socks.get(session_id)
        if socks is not None:
            socks.discard(ws)
            if not socks:
                del self._socks[session_id]

    def purge(self, session_id: str) -> None:
        self._latest.pop(session_id, None)

    async def replay(self, ws: WebSocket, session_id: str | None) -> None:
        """After hello: system_status, the latest task_update, and any pending permission_request."""
        await ws.send_json(envelope("system_status", self._status(session_id)))
        if (latest := self._latest.get(session_id)) is not None:
            await ws.send_json(envelope("task_update", latest, latest.get("correlation_id")))
        for pending in self._pending(session_id):
            await ws.send_json(envelope("permission_request", pending, pending.get("correlation_id")))
