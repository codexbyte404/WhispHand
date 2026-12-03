"""SafetyGate: allowlist, risk classes, forbidden names, grant verification (plan 7.5, 7.6)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from backend.core.types import ErrorCode, ToolInvocation
from backend.security.audit import audit
from backend.security.confirmation import ConfirmationRegistry, action_hash
from backend.security.estop import EmergencyStop


@dataclass(frozen=True)
class ActionPolicy:
    risk: Literal["read", "write"]
    approval_required: bool = False


POLICY: dict[str, ActionPolicy] = {
    "get_active_window": ActionPolicy("read"),
    "get_screen_context": ActionPolicy("read"),
    "open_application": ActionPolicy("write"),
    "search_browser": ActionPolicy("write"),
    "read_email": ActionPolicy("read"),
    "create_email_draft": ActionPolicy("write", approval_required=True),
    "request_confirmation": ActionPolicy("read"),
}
_FORBIDDEN = re.compile(r"send|delete", re.I)


def is_forbidden_name(tool: str) -> bool:
    return bool(_FORBIDDEN.search(re.sub(r"[^a-z0-9]", "", tool.lower())))


@dataclass(frozen=True)
class Execute:
    pass


@dataclass(frozen=True)
class NeedApproval:
    reason: str = "approval_required"


@dataclass(frozen=True)
class Deny:
    code: ErrorCode
    message: str


Decision = Execute | NeedApproval | Deny


class SafetyGate:
    def __init__(self, registry: ConfirmationRegistry, estop: EmergencyStop) -> None:
        self._registry, self._estop = registry, estop

    def _basic(self, inv: ToolInvocation) -> Deny | None:
        if self._estop.engaged:
            return Deny("estop", "Emergency stop is engaged")
        if is_forbidden_name(inv.tool):
            audit("gate_deny", tool=inv.tool, code="denied_forbidden", task=inv.task_id)
            return Deny("denied_forbidden", "This action is not allowed")
        if inv.tool not in POLICY:
            audit("gate_deny", tool=inv.tool, code="denied_unknown_tool", task=inv.task_id)
            return Deny("denied_unknown_tool", "Unknown tool")
        return None

    def preflight(self, inv: ToolInvocation) -> Decision:
        """Pure: no side effects, no grant consumption."""
        try:
            denied = self._basic(inv)
            if denied:
                return denied
            return NeedApproval() if POLICY[inv.tool].approval_required else Execute()
        except Exception:
            return Deny("denied_forbidden", "The safety check failed")

    def evaluate(self, inv: ToolInvocation) -> Decision:
        """Final authority, called only by McpServer.call_tool. Consumes the grant."""
        try:
            denied = self._basic(inv)
            if denied:
                return denied
            if POLICY[inv.tool].approval_required:
                supplied = inv.parameters.get("approval_grant_id")
                if not inv.grant_id or not supplied or supplied != inv.grant_id:
                    audit("gate_deny", tool=inv.tool, code="denied_grant_invalid", task=inv.task_id)
                    return Deny("denied_grant_invalid", "Approval is missing or invalid")
                if not self._registry.consume_grant(inv.grant_id, inv.task_id, inv.step_index, action_hash(inv.parameters)):
                    audit("gate_deny", tool=inv.tool, code="denied_grant_invalid", task=inv.task_id)
                    return Deny("denied_grant_invalid", "Approval is missing or invalid")
            return Execute()
        except Exception:
            return Deny("denied_forbidden", "The safety check failed")
