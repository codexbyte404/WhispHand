"""Event and target models (plan 7.2). Data only in P1. session_id is a SERVER-SIDE annotation (never sent to clients)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field

if TYPE_CHECKING:
    from backend.voice.command_schema import ParsedIntent


class GestureEvent(BaseModel):
    event_id: str
    type: Literal["move", "click", "scroll", "pause", "activate"]
    position: tuple[int, int] | None = None
    confidence: float = Field(ge=0, le=1)
    timestamp: float
    dwell_ms: int | None = None
    hand_landmarks: list | None = None
    session_id: str | None = None


class VoiceEvent(BaseModel):
    utterance_id: str
    transcript: str
    confidence: float = Field(ge=0, le=1)
    is_final: bool
    started_at: float
    timestamp: float
    source: Literal["speech_local", "speech_cloud", "typed"]
    session_id: str | None = None


class ScreenTargetRequest(BaseModel):
    x: int
    y: int
    source_event_id: str
    source: Literal["point", "click"]
    captured_at: float


class EmailRef(BaseModel):
    list_view: Literal["inbox", "thread", "other"]
    row_index: int | None = None
    thread_id: str | None = None
    sender_text: str | None = None
    subject_text: str | None = None


class ScreenTarget(BaseModel):
    app: str | None = None
    target_kind: Literal["email_row", "open_thread", "unknown"] = "unknown"
    element_role: str | None = None
    element_text: str | None = Field(default=None, max_length=200)
    bounds: tuple[int, int, int, int] | None = None
    method: Literal["dom", "a11y", "vision"] = "dom"
    confidence: float = Field(default=1.0, ge=0, le=1)
    ambiguous: bool = False
    email_ref: EmailRef | None = None
    untrusted: bool = True


class MultimodalInput(BaseModel):
    correlation_id: str
    timestamp: float
    mode: Literal["combined", "voice_only"]
    session_id: str | None = None
    voice: VoiceEvent
    gesture: GestureEvent | None = None
    screen_target_request: ScreenTargetRequest | None = None
    target_unresolved: bool = False
    screen_target: ScreenTarget | None = None
    fused_intent: ParsedIntent | None = None


def _rebuild() -> None:
    from backend.voice.command_schema import ParsedIntent

    MultimodalInput.model_rebuild(_types_namespace={"ParsedIntent": ParsedIntent})


_rebuild()
