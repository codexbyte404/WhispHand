"""Step loop (plan 9, 9.2). Approval order: identify -> read -> compose -> full preview -> explicit approval -> draft.

The Executor never keeps confirmation state (Security owns it), never stores a grant id in the plan, and never
asks twice for the same step.
"""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable

from backend.core.types import ErrorCode, ErrorInfo, ToolInvocation, ToolResult
from backend.fusion.models import EmailRef
from backend.llm.gemini_client import GeminiClient
from backend.mcp_server.server import McpServer
from backend.orchestrator import planner
from backend.orchestrator.planner import TaskCtx, TaskFailure
from backend.orchestrator.state import StepResult
from backend.security.audit import audit
from backend.security.permissions import Deny, NeedApproval, SafetyGate

Publish = Callable[[TaskCtx], Awaitable[None]]


def _fail(ctx: TaskCtx, i: int | None, code: ErrorCode, message: str, status: str = "failed", retryable: bool = False) -> None:
    info = ErrorInfo(code=code, message=message, retryable=retryable)
    if i is not None and i < len(ctx.plan.steps):
        st = ctx.plan.steps[i]
        st.status = status  # type: ignore[assignment]
        st.result = StepResult(status="denied" if status == "denied" else "error", error=info)
    ctx.plan.status = "failed"
    ctx.plan.error = info


class Executor:
    def __init__(self, mcp: McpServer, gate: SafetyGate, gemini: GeminiClient, publish: Publish) -> None:
        self._mcp, self._gate, self._gemini, self._publish = mcp, gate, gemini, publish

    async def run(self, ctx: TaskCtx) -> None:
        plan = ctx.plan
        plan.status = "executing"
        await self._publish(ctx)
        i = 0
        while i < len(plan.steps):
            if ctx.token.cancelled:
                self.mark_cancelled(ctx, i)
                await self._publish(ctx)
                return
            step = plan.steps[i]
            plan.current_step = i
            try:
                inv = self._build(ctx, i)
            except TaskFailure as f:
                _fail(ctx, i, f.code, f.message)
                await self._publish(ctx)
                return
            decision = self._gate.preflight(inv)
            if isinstance(decision, Deny):
                _fail(ctx, i, decision.code, decision.message, status="denied")
                await self._publish(ctx)
                return
            if isinstance(decision, NeedApproval) and inv.grant_id is None:
                _fail(ctx, i, "approval_required", "Approval is required before this step")
                await self._publish(ctx)
                return
            waiting = step.tool == "request_confirmation"
            step.status = "awaiting_confirmation" if waiting else "running"
            plan.status = "confirming" if waiting else "executing"
            await self._publish(ctx)
            started = time.time()
            result = await self._mcp.call_tool(inv)
            plan.status = "executing"
            if ctx.token.cancelled and not result.ok and result.error and result.error.code == "cancelled":
                self.mark_cancelled(ctx, i)
                await self._publish(ctx)
                return
            failure = self._absorb(ctx, i, result, started)
            if failure is not None:
                await self._publish(ctx)
                return
            if step.replan_after:
                try:
                    new_steps = await planner.compose_continuation(ctx, self._gemini)
                except TaskFailure as f:
                    _fail(ctx, None, f.code, f.message, retryable=f.retryable)
                    await self._publish(ctx)
                    return
                plan.steps.extend(self._to_task_steps(new_steps))
                plan.revision += 1
            await self._publish(ctx)
            i += 1
        plan.status = "completed"
        plan.current_step = len(plan.steps)
        await self._publish(ctx)

    # -- helpers ------------------------------------------------------------------------------
    @staticmethod
    def _to_task_steps(planned):
        from backend.orchestrator.state import TaskStep

        return [TaskStep(**p.model_dump()) for p in planned]

    @staticmethod
    def mark_cancelled(ctx: TaskCtx, i: int) -> None:
        for st in ctx.plan.steps[i:]:
            if st.status in ("pending", "running", "awaiting_confirmation"):
                st.status = "cancelled"
        ctx.plan.status = "cancelled"

    def _build(self, ctx: TaskCtx, i: int) -> ToolInvocation:
        step = ctx.plan.steps[i]
        base = dict(task_id=ctx.task_id, step_index=i, tool=step.tool)
        if step.tool == "read_email":
            if ctx.target is None or ctx.target.email_ref is None:
                raise TaskFailure("missing_information", "Select an email first.")
            ref: EmailRef = ctx.target.email_ref  # filled by code from the resolved target, never by the LLM
            return ToolInvocation(**base, parameters={"email_ref": ref.model_dump()})
        if step.tool == "request_confirmation":
            n = int(step.parameters["for_step"])
            if not (0 <= n < len(ctx.plan.steps)):
                raise TaskFailure("plan_invalid", "Invalid plan")
            target = ctx.plan.steps[n]
            ctx_data = planner.reply_context(ctx.read_result) if ctx.read_result else None
            return ToolInvocation(
                **base, parameters={"for_step": n, "reason": step.parameters.get("reason")},
                for_step_tool=target.tool, for_step_parameters=dict(target.parameters), for_step_context=ctx_data,
            )
        if step.tool == "create_email_draft":
            grant = ctx.grants.pop(i, None)  # single use, in memory only
            params = dict(step.parameters)
            if grant is None:
                return ToolInvocation(**base, parameters=params)
            return ToolInvocation(**base, parameters={**params, "approval_grant_id": grant}, grant_id=grant)
        return ToolInvocation(**base, parameters=dict(step.parameters))

    def _absorb(self, ctx: TaskCtx, i: int, result: ToolResult, started: float) -> bool | None:
        """Record the result. Returns True when the plan must stop (already marked failed or cancelled)."""
        step = ctx.plan.steps[i]
        data = dict(result.data)
        grant = data.pop("grant_id", None)  # redact BEFORE the result is stored in the plan (plan 7.6 rule 6)
        if not result.ok:
            e = result.error
            assert e is not None
            _fail(ctx, i, e.code, e.message, status="denied" if e.code.startswith("denied") else "failed", retryable=e.retryable)
            return True
        if step.tool == "request_confirmation":
            outcome = data.get("outcome")
            n = int(step.parameters["for_step"])
            if outcome == "approved" and grant:
                ctx.grants[n] = grant
            else:
                code = {"rejected": "approval_rejected", "expired": "approval_expired", "cancelled": "cancelled"}.get(outcome or "", "approval_rejected")
                if code == "cancelled":
                    self.mark_cancelled(ctx, i)
                    step.result = StepResult(status="cancelled", started_at=started)
                else:
                    msg = {"approval_rejected": "You rejected the draft. Nothing was created.", "approval_expired": "The approval timed out. Nothing was created."}[code]
                    _fail(ctx, i, code, msg)  # type: ignore[arg-type]
                    step.status = "denied"
                return True
        if step.tool == "read_email":
            ctx.read_result = data
            data = {"subject": data.get("subject"), "from_name": data.get("from_name"), "message_count": data.get("message_count"),
                    "flags": data.get("flags"), **({"simulated": True} if data.get("simulated") else {})}
        step.status = "done"
        step.result = StepResult(status="ok", data=data, started_at=started)
        audit("step_done", task=ctx.task_id, step=i, tool=step.tool)
        return None
