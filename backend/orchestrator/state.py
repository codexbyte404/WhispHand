"""Plan and result models (plan 7.2)."""

from __future__ import annotations

import time
from typing import Any, Literal

from pydantic import BaseModel, Field

from backend.core.types import ErrorInfo
from backend.voice.command_schema import ParsedIntent

StepStatus = Literal["pending", "running", "awaiting_confirmation", "done", "failed", "denied", "cancelled"]
PlanStatus = Literal["planning", "confirming", "executing", "completed", "failed", "cancelled"]


class PlannedStep(BaseModel):
    action: str
    tool: str
    parameters: dict[str, Any] = Field(default_factory=dict)
    requires_confirmation: bool = False
    replan_after: bool = False


class InterpretationResult(BaseModel):
    intent: ParsedIntent
    goal: str
    steps: list[PlannedStep] = Field(default_factory=list)
    clarification: str | None = None


class StepResult(BaseModel):
    status: Literal["ok", "error", "denied", "cancelled"]
    data: dict[str, Any] = Field(default_factory=dict)
    error: ErrorInfo | None = None
    started_at: float = Field(default_factory=time.time)
    finished_at: float = Field(default_factory=time.time)


class TaskStep(BaseModel):
    action: str
    tool: str
    parameters: dict[str, Any] = Field(default_factory=dict)
    requires_confirmation: bool = False
    status: StepStatus = "pending"
    replan_after: bool = False
    result: StepResult | None = None


class TaskPlan(BaseModel):
    task_id: str
    goal: str = ""
    steps: list[TaskStep] = Field(default_factory=list)
    current_step: int = 0
    status: PlanStatus = "planning"
    revision: int = 0
    error: ErrorInfo | None = None
