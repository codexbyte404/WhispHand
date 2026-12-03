"""The ONLY confirmation registry (plan 7.6). Previews are built here from real parameters, never by the LLM."""

from __future__ import annotations

import asyncio
import hashlib
import json
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from backend.config import Settings
from backend.core import event_bus as eb
from backend.core.types import TaskOwners
from backend.execution.email_content import suspicious_flags
from backend.security.audit import audit, strip_grant_keys
from backend.security.models import ConfirmationOutcome, ConfirmationPreview, PendingConfirmation

HASHED_FIELDS = ("to", "subject", "body", "reply_to_thread_id")


def action_hash(params: dict[str, Any]) -> str:
    """SHA-256 of canonical JSON (sorted keys, compact separators, UTF-8) of the draft fields (plan 7.6)."""
    canon = {k: params.get(k) if params.get(k) is not None else None for k in HASHED_FIELDS}
    canon["to"] = canon["to"] or ""
    raw = json.dumps(canon, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def build_preview(tool: str, params: dict[str, Any], context: dict[str, Any] | None) -> ConfirmationPreview:
    context = context or {}
    if tool != "create_email_draft":
        return ConfirmationPreview(kind="generic", title=f"Approve {tool}", fields={})
    warnings: list[str] = []
    if not (params.get("to") or "").strip():
        warnings.append("No recipient")
    if suspicious_flags(str(params.get("body", ""))) or context.get("suspicious"):
        warnings.append("suspicious_content")
    fields: dict[str, Any] = {
        "to": params.get("to") or "",
        "subject": params.get("subject", ""),
        "body": params.get("body", ""),
        "in_reply_to": context.get("in_reply_to"),
    }
    ident = context.get("identified_email")
    return ConfirmationPreview(
        kind="email_draft",
        title="Review this draft. It will be saved as a draft and never sent.",
        fields=fields,
        identified_email=ident if isinstance(ident, dict) else None,
        warnings=warnings,
    )


@dataclass
class _Pending:
    info: PendingConfirmation
    future: asyncio.Future
    session_id: str | None


@dataclass
class _Grant:
    task_id: str
    step_index: int
    hash: str
    expires_at: float


class ResolveResult:
    def __init__(self, kind: str, reason: str | None = None, outcome: str | None = None) -> None:
        self.kind = kind  # "resolved" | "not_found" | "conflict"
        self.reason = reason
        self.outcome = outcome


class ConfirmationRegistry:
    def __init__(
        self, settings: Settings, bus: eb.EventBus, owners: TaskOwners, clock: Callable[[], float] = time.time
    ) -> None:
        self._s, self._bus, self._owners, self._clock = settings, bus, owners, clock
        self._pending: dict[str, _Pending] = {}
        self._grants: dict[str, _Grant] = {}
        self._closed: dict[str, str] = {}  # confirmation_id -> final status, for 409 reasons

    # -- request / outcome -------------------------------------------------------------------
    async def request(
        self, task_id: str, step_index: int, tool: str, bound_params: dict[str, Any], context: dict[str, Any] | None = None
    ) -> PendingConfirmation:
        for p in self._pending.values():
            if p.info.task_id == task_id and p.info.step_index == step_index:
                raise ValueError("a confirmation is already pending for this step")
        now = self._clock()
        info = PendingConfirmation(
            confirmation_id=secrets.token_hex(16),
            task_id=task_id,
            step_index=step_index,
            tool=tool,
            action_hash=action_hash(bound_params),
            preview=build_preview(tool, bound_params, context),
            created_at=now,
            expires_at=now + self._s.confirmation_timeout_s,
        )
        owner = self._owners.owner_of(task_id)
        self._pending[info.confirmation_id] = _Pending(info, asyncio.get_running_loop().create_future(), owner)
        audit("confirmation_requested", confirmation_id=info.confirmation_id, task=task_id, step=step_index, action_hash=info.action_hash)
        await self._bus.publish(
            eb.EVT_CONFIRMATION_REQUESTED,
            strip_grant_keys(
                {
                    "correlation_id": task_id,
                    "session_id": owner,
                    "confirmation_id": info.confirmation_id,
                    "step_index": step_index,
                    "tool": tool,
                    "preview": info.preview.model_dump(),
                    "expires_at": info.expires_at,
                }
            ),
        )
        return info

    async def await_outcome(self, confirmation_id: str) -> ConfirmationOutcome:
        p = self._pending.get(confirmation_id)
        if p is None:
            return ConfirmationOutcome(outcome="cancelled")
        remaining = max(0.0, p.info.expires_at - self._clock())
        try:
            return await asyncio.wait_for(asyncio.shield(p.future), remaining)
        except TimeoutError:
            await self._finish(p, "expired")
            return ConfirmationOutcome(outcome="expired")

    async def _finish(self, p: _Pending, outcome: str, grant_id: str | None = None) -> ConfirmationOutcome:
        res = ConfirmationOutcome(outcome=outcome, grant_id=grant_id)  # type: ignore[arg-type]
        if p.info.confirmation_id in self._pending:
            del self._pending[p.info.confirmation_id]
            self._closed[p.info.confirmation_id] = outcome
            p.info.status = outcome  # type: ignore[assignment]
            if not p.future.done():
                p.future.set_result(res)
            audit("confirmation_resolved", confirmation_id=p.info.confirmation_id, outcome=outcome)
            await self._bus.publish(
                eb.EVT_CONFIRMATION_RESOLVED,
                {
                    "correlation_id": p.info.task_id,
                    "session_id": p.session_id,
                    "confirmation_id": p.info.confirmation_id,
                    "outcome": outcome,
                },
            )
        return res

    # -- resolve (called only by POST /api/task/confirm) ------------------------------------
    async def resolve(
        self, confirmation_id: str, task_id: str, step_index: int, approved: bool, session_id: str | None
    ) -> ResolveResult:
        p = self._pending.get(confirmation_id)
        if p is None:
            if confirmation_id in self._closed:
                return ResolveResult("conflict", reason=self._closed[confirmation_id] if self._closed[confirmation_id] in ("expired", "cancelled") else "already_resolved")
            return ResolveResult("not_found")
        if p.info.task_id != task_id or p.info.step_index != step_index or p.session_id != session_id:
            return ResolveResult("not_found")  # foreign or mismatched ids look like unknown ids (404)
        if self._clock() > p.info.expires_at:
            await self._finish(p, "expired")
            return ResolveResult("conflict", reason="expired")
        if approved:
            grant_id = secrets.token_hex(16)
            self._grants[grant_id] = _Grant(task_id, step_index, p.info.action_hash, self._clock() + self._s.grant_ttl_s)
            await self._finish(p, "approved", grant_id)
            return ResolveResult("resolved", outcome="approved")
        await self._finish(p, "rejected")
        return ResolveResult("resolved", outcome="rejected")

    # -- grants -----------------------------------------------------------------------------
    def consume_grant(self, grant_id: str | None, task_id: str, step_index: int, params_hash: str) -> bool:
        """Single use, bound to task, step and the exact action hash."""
        g = self._grants.pop(grant_id or "", None)
        if g is None:
            return False
        return g.task_id == task_id and g.step_index == step_index and g.hash == params_hash and self._clock() <= g.expires_at

    # -- cancel -----------------------------------------------------------------------------
    async def cancel_for_task(self, task_id: str) -> None:
        for p in [p for p in self._pending.values() if p.info.task_id == task_id]:
            await self._finish(p, "cancelled")
        for gid in [g for g, v in self._grants.items() if v.task_id == task_id]:
            del self._grants[gid]

    def purge_session(self, session_id: str) -> None:
        """Session end (sync purge hook): cancel that session's confirmations and drop their grants.
        No event is published: the session's sockets are gone."""
        tasks = set()
        for p in [p for p in self._pending.values() if p.session_id == session_id]:
            del self._pending[p.info.confirmation_id]
            self._closed[p.info.confirmation_id] = "cancelled"
            p.info.status = "cancelled"  # type: ignore[assignment]
            tasks.add(p.info.task_id)
            if not p.future.done():
                p.future.set_result(ConfirmationOutcome(outcome="cancelled"))
            audit("confirmation_resolved", confirmation_id=p.info.confirmation_id, outcome="cancelled")
        for gid in [g for g, v in self._grants.items() if v.task_id in tasks]:
            del self._grants[gid]

    async def cancel_all(self) -> None:
        for p in list(self._pending.values()):
            await self._finish(p, "cancelled")
        self._grants.clear()

    def pending_for_session(self, session_id: str | None) -> list[dict[str, Any]]:
        return [
            strip_grant_keys(
                {
                    "correlation_id": p.info.task_id,
                    "confirmation_id": p.info.confirmation_id,
                    "step_index": p.info.step_index,
                    "tool": p.info.tool,
                    "preview": p.info.preview.model_dump(),
                    "expires_at": p.info.expires_at,
                }
            )
            for p in self._pending.values()
            if p.session_id == session_id
        ]
