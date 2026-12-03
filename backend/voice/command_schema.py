"""Intent catalog (data only, plan 3.2). ParsedIntent is produced by the orchestrator, never by the voice engine."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

IntentName = Literal["compose_email", "reply_email", "open_app", "search_browser", "unknown"]

INTENT_CATALOG: dict[str, dict[str, Any]] = {
    "compose_email": {"description": "Draft a new email", "parameters": ["to", "subject", "body"]},
    "reply_email": {"description": "Draft a reply to the selected email", "parameters": []},
    "open_app": {"description": "Open Gmail or Chrome", "parameters": ["name"]},
    "search_browser": {"description": "Search the web or open a URL", "parameters": ["query"]},
    "unknown": {"description": "Unrecognized or unsupported request", "parameters": []},
}


class ParsedIntent(BaseModel):
    intent: IntentName
    application: str | None = None
    actions: list[str] = Field(default_factory=list)  # informational only, never executed
    parameters: dict[str, Any] = Field(default_factory=dict)
    requires_confirmation: bool = False  # informational only; the SafetyGate decides
    raw_transcript: str = ""
