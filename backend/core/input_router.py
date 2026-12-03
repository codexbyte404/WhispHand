"""The single entry for final voice/typed events (plan 2.4, X9, X19).

INPUT_PATH=direct: the router builds the MultimodalInput itself and publishes EVT_MULTIMODAL_INPUT then
EVT_FUSION_HOLD{emitted}. INPUT_PATH=fusion: the router publishes EVT_VOICE (and, for typed text in local mode, the
implicit wake first); Fusion decides, including the 2 s deictic hold.
"""

from __future__ import annotations

import re
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass

from backend.config import Settings
from backend.core import event_bus as eb
from backend.demo.adapter import Mailbox, UnknownEmailId, pointing_event
from backend.fusion.input_resolver import build_input, is_deictic
from backend.fusion.models import MultimodalInput, VoiceEvent
from backend.security.estop import EmergencyStop

_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2060\ufeff]")


class InputRejected(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason  # "estop_engaged" | "invalid_text" | "unknown_email" | "selection_not_allowed"


@dataclass
class SubmitResult:
    accepted: bool
    correlation_id: str | None = None
    utterance_id: str | None = None
    reason: str | None = None


class InputRouter:
    def __init__(self, s: Settings, bus: eb.EventBus, estop: EmergencyStop, mailbox: Mailbox | None,
                 clock: Callable[[], float] = time.time) -> None:
        self._s, self._bus, self._estop, self._mailbox, self._clock = s, bus, estop, mailbox, clock

    def clean_text(self, text: str) -> str:
        t = _CONTROL.sub("", text or "").strip()
        if not t or len(t) > self._s.input_limit:
            raise InputRejected("invalid_text")
        return t

    async def submit_voice(self, ev: VoiceEvent) -> SubmitResult:
        """Speech finals from voice_gateway (already validated there)."""
        if self._estop.engaged:
            return SubmitResult(False, reason="estop_engaged")
        if self._s.input_path == "fusion":
            await self._bus.publish(eb.EVT_VOICE, {"event": ev})
            return SubmitResult(True, None, ev.utterance_id)
        mi = build_input(ev, None, self._clock(), target_unresolved=is_deictic(ev.transcript))
        await self.publish(mi)
        return SubmitResult(True, mi.correlation_id, ev.utterance_id)

    def validate_typed(self, text: str, selected_email_id: str | None = None) -> str:
        """Stateless checks only (no events, no quota). Raises InputRejected; returns the cleaned text."""
        if selected_email_id is not None and not self._s.is_demo:
            raise InputRejected("selection_not_allowed")  # strictly demo-only (decision 5)
        clean = self.clean_text(text)
        if selected_email_id is not None:
            if not isinstance(selected_email_id, str) or not re.fullmatch(r"e[1-9]\d{0,2}", selected_email_id) or self._mailbox is None:
                raise InputRejected("unknown_email")
            try:
                pointing_event(self._mailbox, selected_email_id, None, self._clock())
            except UnknownEmailId:
                raise InputRejected("unknown_email") from None
        return clean

    async def submit_typed(self, text: str, session_id: str | None, selected_email_id: str | None = None) -> SubmitResult:
        if self._estop.engaged:
            raise InputRejected("estop_engaged")
        clean = self.validate_typed(text, selected_email_id)
        now = self._clock()
        gesture = None
        if selected_email_id is not None:
            try:
                gesture = pointing_event(self._mailbox, selected_email_id, session_id, now)
            except UnknownEmailId:
                raise InputRejected("unknown_email") from None
        voice = VoiceEvent(
            utterance_id=secrets.token_hex(16), transcript=clean, confidence=1.0, is_final=True,
            started_at=now, timestamp=now, source="typed", session_id=session_id,
        )
        if self._s.input_path == "fusion":
            if not self._s.is_demo:
                await self._bus.publish(eb.EVT_VOICE_CONTROL, {"signal": "wake"})  # implicit wake: router only
            if gesture is not None:
                await self._bus.publish(eb.EVT_GESTURE, {"event": gesture})
            await self._bus.publish(eb.EVT_VOICE, {"event": voice})
            return SubmitResult(True, None, voice.utterance_id)
        if not self._s.is_demo:
            await self._bus.publish(eb.EVT_VOICE_CONTROL, {"signal": "wake"})
        mi: MultimodalInput = build_input(voice, gesture, now, target_unresolved=gesture is None and is_deictic(clean))
        await self.publish(mi)
        return SubmitResult(True, mi.correlation_id, voice.utterance_id)

    async def publish(self, mi: MultimodalInput) -> None:
        await self._bus.publish(eb.EVT_MULTIMODAL_INPUT, {"input": mi})
        await self._bus.publish(eb.EVT_FUSION_HOLD, {"state": "emitted"})
