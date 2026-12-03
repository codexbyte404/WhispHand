"""Security models (plan 7.2). Data only."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class ConfirmationPreview(BaseModel):
    kind: Literal["email_draft", "generic"]
    title: str
    fields: dict[str, Any] = Field(default_factory=dict)
    identified_email: dict[str, str] | None = None
    warnings: list[str] = Field(default_factory=list)


class PendingConfirmation(BaseModel):
    confirmation_id: str
    task_id: str
    step_index: int
    tool: str
    action_hash: str
    preview: ConfirmationPreview
    created_at: float
    expires_at: float
    status: Literal["pending", "approved", "rejected", "expired", "cancelled"] = "pending"


class ConfirmationOutcome(BaseModel):
    outcome: Literal["approved", "rejected", "expired", "cancelled"]
    grant_id: str | None = None
