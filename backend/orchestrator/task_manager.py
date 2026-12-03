"""Task lifecycle: ownership, single active task per owner, cancellation, task_update publishing (plan 3.4, 8.4, X1, X3, X17).

Implements the TaskOwners protocol. Owner key = session id in demo mode, None in local mode.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from typing import Any

from backend.config import Settings
from backend.core import event_bus as eb
from backend.core.types import CancellationToken, ErrorInfo, ToolInvocation
from backend.fusion.models import MultimodalInput, ScreenTarget
from backend.llm.gemini_client import CallBudget, GeminiClient
from backend.mcp_server.server import McpServer
from backend.orchestrator import planner
from backend.orchestrator.executor import Executor
from backend.orchestrator.planner import TaskCtx, TaskFailure
from backend.orchestrator.state import TaskPlan, TaskStep
from backend.security.audit import audit, strip_grant_keys
from backend.security.confirmation import ConfirmationRegistry
from backend.security.permissions import SafetyGate
from backend.security.privacy import ConsentStore

log = logging.getLogger("whisphand.tasks")
TERMINAL = {"completed", "failed", "cancelled"}


class TaskManager:
    def __init__(self, s: Settings, bus: eb.EventBus, mcp_factory: Callable[["TaskManager"], McpServer], gate: SafetyGate,
                 registry: ConfirmationRegistry, gemini: GeminiClient, consent: ConsentStore,
                 on_terminal: Callable[[], None] | None = None, clock: Callable[[], float] = time.time) -> None:
        self._s, self._bus, self._registry, self._gemini = s, bus, registry, gemini
        self._consent, self._on_terminal, self._clock = consent, on_terminal, clock
        self._owners: dict[str, str | None] = {}
        self._plans: dict[str, TaskPlan] = {}
        self._tokens: dict[str, CancellationToken] = {}
        self._jobs: dict[str, asyncio.Task] = {}
        self._active: dict[str | None, str] = {}
        self._finished_at: dict[str, float] = {}
        self._mcp = mcp_factory(self)
        self._executor = Executor(self._mcp, gate, gemini, self._publish)
        bus.subscribe(eb.EVT_MULTIMODAL_INPUT, self._on_input)
        bus.subscribe(eb.EVT_TASK_CANCEL, self._on_cancel_event)

    # -- TaskOwners -----------------------------------------------------------------------------
    def register(self, task_id: str, session_id: str | None) -> None:
        self._owners[task_id] = session_id

    def owner_of(self, task_id: str) -> str | None:
        return self._owners.get(task_id)

    def forget(self, task_id: str) -> None:
        for d in (self._owners, self._plans, self._tokens, self._finished_at, self._jobs):
            d.pop(task_id, None)  # type: ignore[arg-type]

    def owner_key(self, session_id: str | None) -> str | None:
        return session_id if self._s.is_demo else None  # X17

    def token_for(self, task_id: str) -> CancellationToken:
        return self._tokens.setdefault(task_id, CancellationToken())

    # -- queries --------------------------------------------------------------------------------
    def owns(self, task_id: str, session_id: str | None) -> bool:
        return task_id in self._plans and self._owners.get(task_id) == self.owner_key(session_id)

    def get_plan(self, task_id: str) -> TaskPlan | None:
        self._sweep()
        return self._plans.get(task_id)

    def latest_plan_for(self, session_id: str | None) -> TaskPlan | None:
        ids = [t for t, o in self._owners.items() if o == self.owner_key(session_id) and t in self._plans]
        return self._plans[ids[-1]] if ids else None

    def is_busy(self, session_id: str | None) -> bool:
        tid = self._active.get(self.owner_key(session_id))
        return tid is not None and self._plans.get(tid) is not None and self._plans[tid].status not in TERMINAL

    def active_count(self) -> int:
        return sum(1 for p in self._plans.values() if p.status not in TERMINAL)

    # -- input ----------------------------------------------------------------------------------
    async def _on_input(self, payload: dict[str, Any]) -> None:
        mi: MultimodalInput = payload["input"]
        owner = self.owner_key(mi.session_id)
        self._sweep()
        if self.is_busy(mi.session_id):  # one active task per owner; extra inputs are dropped with a notice
            await self._bus.publish(eb.EVT_ACTIVITY, {"kind": "system", "level": "warn", "message": "busy", "data": {"code": "busy"},
                                                       "correlation_id": mi.correlation_id, "session_id": owner})
            if self._on_terminal:
                self._on_terminal()
            return
        tid = mi.correlation_id
        plan = TaskPlan(task_id=tid, goal="")
        self.register(tid, owner)
        self._plans[tid] = plan
        self._active[owner] = tid
        token = self.token_for(tid)
        ctx = TaskCtx(tid, owner, mi, plan, token, CallBudget(self._s.max_llm_calls_per_task))
        self._jobs[tid] = asyncio.create_task(self._run(ctx))

    async def _run(self, ctx: TaskCtx) -> None:
        plan = ctx.plan
        try:
            await self._publish(ctx)
            if not self._consent.get("transcripts_to_llm", ctx.owner):
                raise TaskFailure("consent_required", "Permission is needed before text can be sent to the AI service.")
            if ctx.mi.screen_target_request is not None:
                await self._resolve_target(ctx)
            elif ctx.mi.target_unresolved:
                raise TaskFailure("missing_information", "Select an email first, then ask me to reply.")
            _intent, goal, steps = await planner.interpret(ctx, self._gemini)
            plan.goal = goal
            plan.steps = Executor._to_task_steps(steps)
            await self._executor.run(ctx)
        except TaskFailure as f:
            plan.status, plan.error = "failed", ErrorInfo(code=f.code, message=f.message, retryable=f.retryable)
            await self._publish(ctx)
        except asyncio.CancelledError:
            Executor.mark_cancelled(ctx, plan.current_step)
            await self._publish(ctx)
        except Exception:
            log.exception("task failed")
            plan.status, plan.error = "failed", ErrorInfo(code="tool_exception", message="The task failed")
            await self._publish(ctx)
        finally:
            self._finish(ctx)

    async def _resolve_target(self, ctx: TaskCtx) -> None:
        req = ctx.mi.screen_target_request
        assert req is not None
        res = await self._mcp.call_tool(ToolInvocation(
            task_id=ctx.task_id, step_index=0, tool="get_screen_context",
            parameters={"x": req.x, "y": req.y, "source_event_id": req.source_event_id, "captured_at": req.captured_at}))
        if not res.ok:
            e = res.error
            raise TaskFailure(e.code if e else "target_resolution_failed", e.message if e else "Please point again")  # type: ignore[arg-type]
        ctx.target = ScreenTarget(**res.data["target"])
        if ctx.target.ambiguous:
            raise TaskFailure("ambiguous_target", "Please point again")

    def _finish(self, ctx: TaskCtx) -> None:
        self._finished_at[ctx.task_id] = self._clock()
        if self._active.get(ctx.owner) == ctx.task_id:
            del self._active[ctx.owner]
        if self._on_terminal:
            self._on_terminal()
        audit("task_finished", task=ctx.task_id, status=ctx.plan.status)

    # -- cancel ---------------------------------------------------------------------------------
    async def cancel(self, task_id: str) -> None:
        self.token_for(task_id).cancel("cancel")
        await self._registry.cancel_for_task(task_id)
        job = self._jobs.get(task_id)
        if job and not job.done():
            job.cancel()
            try:
                await job
            except (asyncio.CancelledError, Exception):
                pass

    async def cancel_for_owner(self, session_id: str | None) -> None:
        tid = self._active.get(self.owner_key(session_id))
        if tid:
            await self.cancel(tid)

    async def cancel_all(self) -> None:
        for tid in list(self._active.values()):
            await self.cancel(tid)

    async def _on_cancel_event(self, p: dict[str, Any]) -> None:
        if p.get("all"):
            await self.cancel_all()
        elif p.get("task_id"):
            await self.cancel(p["task_id"])
        else:
            await self.cancel_for_owner(p.get("session_id"))

    def purge_session(self, session_id: str) -> None:
        """Session end: cancel its work and forget its tasks (hook registered with the SessionManager)."""
        ids = [t for t, o in self._owners.items() if o == session_id]
        for tid in ids:
            self.token_for(tid).cancel("cancel")
            job = self._jobs.get(tid)
            if job and not job.done():
                job.cancel()
            self.forget(tid)
        self._active.pop(session_id, None)

    # -- publishing -----------------------------------------------------------------------------
    async def _publish(self, ctx: TaskCtx) -> None:
        await self._bus.publish(
            eb.EVT_TASK_UPDATE,
            strip_grant_keys({"correlation_id": ctx.task_id, "session_id": ctx.owner, "plan": ctx.plan.model_dump(mode="json")}),
        )

    def _sweep(self) -> None:
        cutoff = self._clock() - self._s.demo_task_ttl_min * 60
        for tid in [t for t, ts in self._finished_at.items() if ts < cutoff]:
            self.forget(tid)
