"""Pure helpers of Fusion delivered in P3 because the input router needs them (plan X9)."""

from __future__ import annotations

import re
import secrets

from backend.fusion.models import GestureEvent, MultimodalInput, ScreenTargetRequest, VoiceEvent

DEICTIC_PATTERNS = [
    r"\b(reply|respond|answer)\s+to\s+(this|that|these|those|it)\b",
    r"\b(open|read|summari[sz]e|explain|show|select|click|check|look\s+at)\s+(this|that|these|those|it)\b",
    r"\b(what|who)\s+(is|are|s)\s+(this|that|these|those)\b",
]
_DEICTIC_RE = re.compile("|".join(DEICTIC_PATTERNS))


def normalize(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())


def is_deictic(text: str) -> bool:
    return bool(_DEICTIC_RE.search(normalize(text)))


def build_input(
    voice: VoiceEvent, gesture: GestureEvent | None, now: float, target_unresolved: bool = False
) -> MultimodalInput:
    """combined when a pointing gesture is supplied, otherwise voice_only (plan 2.2). fused_intent and
    screen_target are always None here; the orchestrator sets them."""
    request = None
    if gesture is not None and gesture.position is not None:
        request = ScreenTargetRequest(
            x=gesture.position[0], y=gesture.position[1], source_event_id=gesture.event_id,
            source="click" if gesture.type == "click" else "point", captured_at=gesture.timestamp,
        )
    return MultimodalInput(
        correlation_id=secrets.token_hex(16),
        timestamp=now,
        mode="combined" if request is not None else "voice_only",
        session_id=voice.session_id,
        voice=voice,
        gesture=gesture if request is not None else None,
        screen_target_request=request,
        target_unresolved=bool(target_unresolved and request is None),
    )
