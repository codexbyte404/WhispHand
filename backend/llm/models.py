"""LLM-facing data models (plan X11). Flat fields only: Gemini structured output handles flat schemas best."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class VisionResult(BaseModel):
    description: str
    role: str | None = None
    text: str | None = Field(default=None, max_length=200)
    confidence: float = Field(default=0.0, ge=0, le=1)


class LlmStep(BaseModel):
    action: str
    tool: Literal["open_application", "search_browser", "read_email", "create_email_draft"]
    name: str | None = None
    query: str | None = None
    to: str | None = None
    subject: str | None = None
    body: str | None = None


class LlmInterpretation(BaseModel):
    """What the single interpretation call returns (trusted transcript in, plan out)."""

    intent: Literal["compose_email", "reply_email", "open_app", "search_browser", "unknown"]
    goal: str
    steps: list[LlmStep] = Field(default_factory=list)
    clarification: str | None = None


class LlmReply(BaseModel):
    """What the compose call returns: ONLY the reply body (plan 8.6 item 3)."""

    body: str
