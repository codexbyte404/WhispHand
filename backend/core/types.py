"""Shared types created in P1 (plan 7.2). Data-only plus tiny protocols; no module here imports hardware."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field

ErrorCode = Literal[
    "target_resolution_failed",
    "ambiguous_target",
    "stale_target",
    "unsupported_target",
    "coordinate_mapping_unavailable",
    "login_required",
    "browser_unavailable",
    "email_inaccessible",
    "missing_information",
    "consent_required",
    "approval_required",
    "approval_rejected",
    "approval_expired",
    "denied_forbidden",
    "denied_unknown_tool",
    "denied_grant_invalid",
    "cancelled",
    "estop",
    "busy",
    "tool_exception",
    "llm_unavailable",
    "llm_invalid_output",
    "plan_invalid",
    "calls_exhausted",
]


class ErrorInfo(BaseModel):
    code: ErrorCode
    message: str
    retryable: bool = False


class ToolInvocation(BaseModel):
    task_id: str
    step_index: int
    tool: str
    parameters: dict[str, Any] = Field(default_factory=dict)
    grant_id: str | None = None
    # Set ONLY by the Executor, ONLY for request_confirmation (plan 7.2, X1).
    for_step_tool: str | None = None
    for_step_parameters: dict[str, Any] | None = None
    for_step_context: dict[str, Any] | None = None


class ToolResult(BaseModel):
    ok: bool
    data: dict[str, Any] = Field(default_factory=dict)
    error: ErrorInfo | None = None


def ok(data: dict[str, Any] | None = None) -> ToolResult:
    return ToolResult(ok=True, data=data or {})


def err(code: ErrorCode, message: str, retryable: bool = False) -> ToolResult:
    return ToolResult(ok=False, error=ErrorInfo(code=code, message=message, retryable=retryable))


class ModuleStatus(BaseModel):
    state: Literal["off", "starting", "ready", "degraded", "error", "locked"]
    detail: str | None = None
    since: float = Field(default_factory=time.time)


class BrowserStatus(BaseModel):
    state: Literal["not_initialized", "needs_login", "ready", "launching", "crashed", "closed"]
    detail: str | None = None
    since: float = Field(default_factory=time.time)
    restart_count: int = 0


class ConsentState(BaseModel):
    transcripts_to_llm: bool = False
    email_content_to_llm: bool = False
    screenshot_crops_to_llm: bool = False
    cloud_speech: bool = False


class CancellationToken:
    """One per task. cancel() is idempotent and set by the TaskManager only."""

    def __init__(self) -> None:
        self._event = asyncio.Event()
        self.reason: Literal["cancel", "estop"] | None = None

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def cancel(self, reason: Literal["cancel", "estop"] = "cancel") -> None:
        if not self._event.is_set():
            self.reason = reason
            self._event.set()

    async def wait(self, timeout_s: float) -> bool:
        """True if cancelled during the wait."""
        try:
            await asyncio.wait_for(self._event.wait(), timeout_s)
            return True
        except TimeoutError:
            return False


class TaskOwners(Protocol):
    def register(self, task_id: str, session_id: str | None) -> None: ...
    def owner_of(self, task_id: str) -> str | None: ...
    def forget(self, task_id: str) -> None: ...


SessionPurgeHook = Callable[[str], None]
