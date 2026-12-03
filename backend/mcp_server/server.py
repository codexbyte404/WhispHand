"""McpServer: the single door to every tool (plan 7.8 rules 3-4).

FastMCP is not used in the MVP; this class implements the same contract directly (progress-status.md).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable

from pydantic import ValidationError

from backend.core.types import CancellationToken, ToolInvocation, ToolResult, err
from backend.mcp_server.params import TOOL_PARAMS
from backend.mcp_server.simulated import Handler
from backend.security.permissions import Deny, Execute, SafetyGate

log = logging.getLogger("whisphand.mcp")
TOOL_TIMEOUT_S = 10.0
NO_CAP = {"request_confirmation"}  # bounded by CONFIRMATION_TIMEOUT_S in the registry


class McpServer:
    def __init__(
        self, gate: SafetyGate, handlers: dict[str, Handler], token_provider: Callable[[str], CancellationToken]
    ) -> None:
        self._gate, self._handlers, self._tokens = gate, handlers, token_provider

    async def call_tool(self, inv: ToolInvocation) -> ToolResult:
        decision = self._gate.evaluate(inv)
        if isinstance(decision, Deny):
            return err(decision.code, decision.message)
        if not isinstance(decision, Execute):  # NeedApproval must never reach a handler
            return err("approval_required", "Approval is required")
        handler = self._handlers.get(inv.tool)
        model = TOOL_PARAMS.get(inv.tool)
        if handler is None or model is None:
            return err("denied_unknown_tool", "Unknown tool")
        try:
            params = model.model_validate(inv.parameters)
        except ValidationError:
            return err("tool_exception", "invalid_parameters")
        token = self._tokens(inv.task_id)
        if token.cancelled:
            return err("cancelled", "The task was cancelled")
        work = asyncio.ensure_future(handler(params, inv))
        cancel = asyncio.ensure_future(token.wait(3600))
        timeout = None if inv.tool in NO_CAP else TOOL_TIMEOUT_S
        try:
            done, _ = await asyncio.wait({work, cancel}, timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
            if work in done:
                return work.result()
            work.cancel()
            if cancel in done:
                return err("cancelled", "The task was cancelled")
            return err("tool_exception", "timeout", retryable=True)
        except Exception:  # never leak exception text (may contain content)
            log.exception("tool %s failed", inv.tool)
            return err("tool_exception", "The tool failed")
        finally:
            cancel.cancel()
            if not work.done():
                work.cancel()
