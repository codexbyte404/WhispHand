"""Voice gateway (voice-engine spec). Validates speech events from the dashboard and hands finals to the router.

- Only the dashboard role may send voice events; typed text never comes this way (X19).
- Finals are forwarded only inside a wake session (WAKE_IDLE_MS = 8000, inclusive); everything else is dropped.
- `speech_cloud` events are dropped unless consent cloud_speech AND speech_mode cloud_allowed.
- No transcript is ever logged or persisted. Partials are echoed only to the UI.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Any

from pydantic import ValidationError

from backend.core import event_bus as eb
from backend.fusion.models import VoiceEvent

WAKE_IDLE_S = 8.0


class VoiceGateway:
    def __init__(self, bus: eb.EventBus, submit_voice: Callable[[VoiceEvent], Awaitable[Any]], settings, consent, estop,
                 echo: Callable[[str, dict[str, Any]], Awaitable[None]], clock: Callable[[], float] = time.monotonic,
                 pointer: Callable[[str], Awaitable[bool]] | None = None) -> None:
        self._bus, self._submit, self._settings, self._consent, self._estop = bus, submit_voice, settings, consent, estop
        self._echo, self._clock, self._pointer = echo, clock, pointer
        self._last_wake: float | None = None
        self._timer: asyncio.TimerHandle | None = None
        self.dropped: dict[str, int] = {}

    def wake_active(self) -> bool:
        return self._last_wake is not None and self._clock() - self._last_wake <= WAKE_IDLE_S

    def _drop(self, reason: str) -> str:
        self.dropped[reason] = self.dropped.get(reason, 0) + 1
        return reason

    async def control(self, action: str) -> None:
        if action == "wake":
            self._last_wake = self._clock()
            self._arm_timer()
            await self._bus.publish(eb.EVT_VOICE_CONTROL, {"signal": "wake"})
        elif action == "dismiss":
            self._last_wake = None
            if self._timer:
                self._timer.cancel()
            await self._bus.publish(eb.EVT_VOICE_CONTROL, {"signal": "dismiss"})

    def end_session(self) -> None:
        """The command of this wake session has finished: later speech needs "Hey Whisp" again (matches the ghost)."""
        self._last_wake = None
        if self._timer:
            self._timer.cancel()
            self._timer = None

    def _arm_timer(self) -> None:
        if self._timer:
            self._timer.cancel()
        try:
            self._timer = asyncio.get_running_loop().call_later(WAKE_IDLE_S + 0.05, lambda: asyncio.ensure_future(self._expire()))
        except RuntimeError:
            self._timer = None

    async def _expire(self) -> None:
        if self._last_wake is not None and not self.wake_active():
            self._last_wake = None
            await self._bus.publish(eb.EVT_VOICE_CONTROL, {"signal": "wake_timeout"})

    async def on_voice_event(self, payload: dict[str, Any], role: str) -> str:
        if role != "dashboard":
            return self._drop("role")
        try:
            ev = VoiceEvent(**{**payload, "session_id": None})  # local owner key is None (X17); client value ignored
        except (ValidationError, TypeError):
            return self._drop("schema")
        if ev.source == "typed":
            return self._drop("typed_not_allowed")
        if not self._settings.get("mic_enabled"):
            return self._drop("mic_disabled")
        if self._estop.engaged:
            return self._drop("estop")
        if ev.source == "speech_cloud" and not (self._consent.get("cloud_speech") and self._settings.get("speech_mode") == "cloud_allowed"):
            return self._drop("cloud_without_consent")
        if not self.wake_active():
            return self._drop("no_wake_session")
        if not ev.is_final:
            self._last_wake = self._clock()   # the user is still speaking: do not time out mid-sentence
            self._arm_timer()
            await self._echo("voice_event", {"transcript": ev.transcript[:500], "is_final": False})
            return "relayed"
        if not ev.transcript.strip() or len(ev.transcript) > 500:
            return self._drop("empty_or_long")
        self._last_wake = self._clock()  # activity extends the wake session
        self._arm_timer()
        await self._echo("voice_event", {"transcript": ev.transcript[:500], "is_final": True})
        if self._pointer is not None and await self._pointer(ev.transcript):
            return "pointer"   # spoken mouse control ("scroll down"): handled, never sent to Gemini
        await self._submit(ev)
        return "forwarded"
