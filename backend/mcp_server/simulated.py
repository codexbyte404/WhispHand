"""The seven simulated tool handlers (demo-mode spec, plan 7.5 "Tool mode").

Imports only params.py, execution/email_content.py and pure models: no network, no subprocess, no files.
Return shapes and error codes match the live handlers. There is no send or delete handler.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from backend.core.types import TaskOwners, ToolInvocation, ToolResult, err, ok
from backend.demo.adapter import WINDOW, Mailbox, row_at, row_rect
from backend.demo.store import DemoStore, DraftLimit
from backend.execution.email_content import build_email_content
from backend.fusion.models import EmailRef, ScreenTarget
from backend.mcp_server.params import apply_url_policy
from backend.security.confirmation import ConfirmationRegistry

Handler = Callable[[BaseModel, ToolInvocation], Awaitable[ToolResult]]


@dataclass
class SimulatedDeps:
    store: DemoStore
    mailbox: Mailbox
    registry: ConfirmationRegistry
    task_owners: TaskOwners
    search_url_template: str


def _norm(s: str | None) -> str:
    return " ".join((s or "").lower().split())


def build_simulated_handlers(d: SimulatedDeps) -> dict[str, Handler]:
    def owner(inv: ToolInvocation) -> str | None:
        sid = d.task_owners.owner_of(inv.task_id)
        return sid if sid and d.store.has(sid) else None

    async def get_active_window(p: Any, inv: ToolInvocation) -> ToolResult:
        return ok({"title": "Inbox (simulated)", "process_name": "demo", "bounds": list(WINDOW)})

    async def open_application(p: Any, inv: ToolInvocation) -> ToolResult:
        sid = owner(inv)
        if sid is None:
            return err("tool_exception", "task_unknown")
        d.store.set_app_open(sid, p.name)
        return ok({"opened": True, "window_title": "Gmail (simulated)" if p.name == "gmail" else "Chrome (simulated)"})

    async def search_browser(p: Any, inv: ToolInvocation) -> ToolResult:
        try:
            url, is_url = apply_url_policy(p.query, d.search_url_template)
        except ValueError:
            return err("tool_exception", "invalid_parameters")
        return ok({"url": url, "title": "Page (simulated)" if is_url else "Search results (simulated)"})

    async def get_screen_context(p: Any, inv: ToolInvocation) -> ToolResult:
        kind, i = row_at(p.x, p.y)
        if kind == "outside":
            return err("unsupported_target", "Not on the demo inbox")
        if kind == "none":
            return err("target_resolution_failed", "Nothing was found there")
        if kind == "boundary":
            return err("ambiguous_target", "Please point again")
        e = d.mailbox.emails[i]
        text = f"{e.from_name} - {e.subject}"[:200]
        target = ScreenTarget(
            app="demo", target_kind="email_row", element_role="row", element_text=text, bounds=row_rect(i),
            method="dom", confidence=1.0, ambiguous=False, untrusted=True,
            email_ref=EmailRef(list_view="inbox", row_index=i, thread_id=e.thread_id, sender_text=e.from_name, subject_text=e.subject),
        )
        return ok({"target": target.model_dump()})

    async def read_email(p: Any, inv: ToolInvocation) -> ToolResult:
        ref = p.email_ref
        if ref.list_view != "inbox":
            return err("unsupported_target", "Not on the demo inbox")
        e = d.mailbox.find(ref.row_index, ref.thread_id)
        if e is None:
            return err("email_inaccessible", "That email could not be opened")
        if _norm(ref.sender_text) not in _norm(e["from_name"]) or _norm(ref.subject_text) not in _norm(e["subject"]):
            return err("stale_target", "Please point again")
        return ok(build_email_content(e, d.mailbox.user_address).model_dump())

    async def create_email_draft(p: Any, inv: ToolInvocation) -> ToolResult:
        if not p.approval_grant_id.strip():
            return err("denied_grant_invalid", "Approval is missing or invalid")
        sid = owner(inv)
        if sid is None:
            return err("tool_exception", "task_unknown")
        if p.reply_to_thread_id and not d.mailbox.has_thread(p.reply_to_thread_id):
            return err("email_inaccessible", "That email could not be opened")
        try:
            d.store.add_draft(sid, {"to": p.to, "subject": p.subject, "body": p.body, "thread_id": p.reply_to_thread_id})
        except DraftLimit:
            return err("tool_exception", "draft_limit")
        return ok({"draft_state": "saved_unsent", "thread_id": p.reply_to_thread_id})

    async def request_confirmation(p: Any, inv: ToolInvocation) -> ToolResult:
        if inv.for_step_tool is None or inv.for_step_parameters is None:
            return err("tool_exception", "invalid_parameters")
        pending = await d.registry.request(inv.task_id, p.for_step, inv.for_step_tool, inv.for_step_parameters, inv.for_step_context)
        out = await d.registry.await_outcome(pending.confirmation_id)
        return ok({"confirmation_id": pending.confirmation_id, "outcome": out.outcome, "grant_id": out.grant_id})

    def flagged(fn):
        """Successful simulated results say so, so the UI never presents them as real actions (nothing was opened)."""
        async def run(p: Any, inv: ToolInvocation) -> ToolResult:
            r = await fn(p, inv)
            if r.ok:
                r.data = {**r.data, "simulated": True}
            return r
        return run

    return {
        "get_active_window": flagged(get_active_window),
        "get_screen_context": flagged(get_screen_context),
        "open_application": flagged(open_application),
        "search_browser": flagged(search_browser),
        "read_email": flagged(read_email),
        "create_email_draft": flagged(create_email_draft),
        "request_confirmation": request_confirmation,   # the approval itself is real in every mode
    }
