"""PresenceController: the ONLY owner of Whisp state (plan 7.8 rule 7). The ghost only renders `whisp_state`.

States: idle (hidden), listening, thinking, executing, confirming, success (2 s), error (4 s), blocked (e-stop).
Captions and hints are fixed strings; no email text or transcript ever appears in them.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Any

from backend.core import event_bus as eb

CAPTIONS = {
    "listening": "Listening…", "thinking": "Thinking…", "executing": "Working on it…",
    "confirming": "Needs your OK", "success": "Done", "blocked": "Stopped",
}
ERROR_CAPTIONS = {
    "ambiguous_target": "Point again", "stale_target": "Point again", "target_resolution_failed": "Couldn't find that",
    "unsupported_target": "Couldn't find that", "coordinate_mapping_unavailable": "Couldn't find that",
    "login_required": "Sign in to Gmail", "browser_unavailable": "Couldn't reach the page",
    "email_inaccessible": "Couldn't reach the page", "missing_information": "Missing details",
    "consent_required": "Permission needed", "llm_unavailable": "Can't plan that now", "llm_invalid_output": "Can't plan that now",
    "plan_invalid": "Can't plan that now", "calls_exhausted": "Can't plan that now", "busy": "Busy",
}
QUIET_FAILURES = {"approval_rejected", "approval_expired", "cancelled", "estop"}

Send = Callable[[dict[str, Any]], Awaitable[None]]


class PresenceController:
    def __init__(self, bus: eb.EventBus, send: Send) -> None:
        self._send = send
        self.state, self.hint, self.caption, self.since = "idle", None, None, time.time()
        self._timer: asyncio.TimerHandle | None = None
        self._pending: str | None = None
        self.rejected = 0
        bus.subscribe(eb.EVT_VOICE_CONTROL, self._on_voice)
        bus.subscribe(eb.EVT_FUSION_HOLD, self._on_hold)
        bus.subscribe(eb.EVT_TASK_UPDATE, self._on_task)
        bus.subscribe(eb.EVT_CONFIRMATION_REQUESTED, self._on_confirm_req)
        bus.subscribe(eb.EVT_CONFIRMATION_RESOLVED, self._on_confirm_res)
        bus.subscribe(eb.EVT_ESTOP, self._on_estop)
        bus.subscribe(eb.EVT_ACTIVITY, self._on_activity)

    def snapshot(self) -> dict[str, Any]:
        return {"state": self.state, "hint": self.hint, "caption": self.caption, "since": self.since}

    async def _go(self, state: str, hint: str | None = None, caption: str | None = None, after: tuple[float, str] | None = None) -> None:
        if self._timer:
            self._timer.cancel()
            self._timer = None
        self.state, self.hint = state, hint
        self.caption = caption if caption is not None else CAPTIONS.get(state)
        self.since = time.time()
        await self._send(self.snapshot())
        if after:
            delay, target = after
            loop = asyncio.get_running_loop()
            self._timer = loop.call_later(delay, lambda: asyncio.ensure_future(self._timeout(state, target)))

    async def _timeout(self, from_state: str, to: str) -> None:
        if self.state == from_state:  # stale timers never fire an action
            await self._go(to)

    async def _on_voice(self, p: dict[str, Any]) -> None:
        sig = p.get("signal")
        if self.state == "blocked":
            self.rejected += 1
            return
        if sig == "wake" and self.state in ("idle", "listening", "success", "error"):
            await self._go("listening")
        elif sig == "wake_timeout" and self.state == "listening":
            await self._go("idle")
        elif sig == "dismiss":
            if self.state in ("listening", "thinking", "executing", "success", "error"):
                await self._go("idle")
            # dismiss while confirming counts as reject: the gateway publishes the cancel, resolution moves us
        else:
            self.rejected += 1

    async def _on_hold(self, p: dict[str, Any]) -> None:
        if self.state == "blocked":
            return
        if p.get("state") == "started" and self.state == "listening":
            await self._go("listening", hint="point at it")
        elif p.get("state") == "emitted" and self.state in ("listening", "idle", "success", "error"):
            await self._go("thinking")

    async def _on_task(self, p: dict[str, Any]) -> None:
        if self.state == "blocked":
            return
        plan = p.get("plan") or {}
        st = plan.get("status")
        if st == "executing" and self.state == "thinking":
            await self._go("executing")
        elif st == "completed" and self.state in ("thinking", "executing"):
            await self._go("success", after=(2.0, "idle"))
        elif st == "failed" and self.state in ("thinking", "executing", "confirming"):
            code = (plan.get("error") or {}).get("code")
            if code in QUIET_FAILURES:
                await self._go("idle")
            else:
                await self._go("error", caption=ERROR_CAPTIONS.get(code or "", "Something went wrong"), after=(4.0, "idle"))
        elif st == "cancelled" and self.state != "idle":
            await self._go("idle")

    async def _on_confirm_req(self, p: dict[str, Any]) -> None:
        if self.state == "blocked":
            return
        self._pending = p.get("confirmation_id")
        await self._go("confirming")

    async def _on_confirm_res(self, p: dict[str, Any]) -> None:
        if self.state != "confirming" or p.get("confirmation_id") != self._pending:
            self.rejected += 1
            return
        self._pending = None
        await self._go("executing" if p.get("outcome") == "approved" else "idle")

    async def _on_estop(self, p: dict[str, Any]) -> None:
        if p.get("engaged"):
            self._pending = None
            await self._go("blocked")
        elif self.state == "blocked":
            await self._go("idle")

    async def _on_activity(self, p: dict[str, Any]) -> None:
        if (p.get("data") or {}).get("code") == "busy" and self.state not in ("idle", "blocked"):
            await self._go(self.state, hint="busy", caption=self.caption)
