"""Live tool handlers (execution-layer spec). Registered only when TOOL_MODE=live (local mode).

Same seven tools, parameter models, return shapes and error codes as the simulated handlers. They never call the
gate (McpServer does), never echo a grant id, never send email, and run behind the McpServer timeout + token.
"""

from __future__ import annotations

import ctypes
import logging
import sys
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from backend.core import event_bus as eb
from backend.core.types import TaskOwners, ToolInvocation, ToolResult, err, ok
from backend.execution.browser import GMAIL, BrowserSession, BrowserUnavailable, LoginRequired
from backend.execution.coordinates import MapError, map_point
from backend.execution.email_content import build_email_content
from backend.execution.gmail import ROW_SELECTOR, SENDER_ADDRESS_ATTR, GmailError, GmailPage
from backend.fusion.models import EmailRef, ScreenTarget
from backend.mcp_server.params import apply_url_policy
from backend.security.confirmation import ConfirmationRegistry

log = logging.getLogger("whisphand.tools")
BOUNDARY_PX = 6


@dataclass
class LiveDeps:
    browser: BrowserSession
    registry: ConfirmationRegistry
    task_owners: TaskOwners
    bus: eb.EventBus
    search_url_template: str
    gmail_url: str = GMAIL


def _foreground() -> dict[str, Any]:
    if sys.platform != "win32":
        return {"title": "", "process_name": "", "bounds": [0, 0, 0, 0]}
    from ctypes import wintypes

    u = ctypes.windll.user32
    h = u.GetForegroundWindow()
    buf = ctypes.create_unicode_buffer(512)
    u.GetWindowTextW(h, buf, 512)
    r = wintypes.RECT()
    u.GetWindowRect(h, ctypes.byref(r))
    pid = wintypes.DWORD()
    u.GetWindowThreadProcessId(h, ctypes.byref(pid))
    name = ""
    try:
        k = ctypes.windll.kernel32
        hp = k.OpenProcess(0x1000, False, pid.value)
        size = wintypes.DWORD(260)
        nb = ctypes.create_unicode_buffer(260)
        if hp and k.QueryFullProcessImageNameW(hp, 0, nb, ctypes.byref(size)):
            name = nb.value.rsplit("\\", 1)[-1]
        if hp:
            k.CloseHandle(hp)
    except Exception:
        pass
    return {"title": buf.value[:200], "process_name": name, "bounds": [r.left, r.top, r.right - r.left, r.bottom - r.top]}


def build_live_handlers(d: LiveDeps) -> dict[str, Callable[[Any, ToolInvocation], Awaitable[ToolResult]]]:
    async def desktop(active: bool, inv: ToolInvocation) -> None:
        await d.bus.publish(eb.EVT_DESKTOP_ACTION, {"active": active, "task_id": inv.task_id})

    def gmail_err(e: Exception) -> ToolResult:
        if isinstance(e, LoginRequired):
            return err("login_required", "Sign in to Gmail in the WhispHand browser window", retryable=True)
        if isinstance(e, BrowserUnavailable):
            return err("browser_unavailable", "The WhispHand browser is not available")
        if isinstance(e, GmailError):
            msg = {"stale_target": "Please point again", "email_inaccessible": "That email could not be opened",
                   "unsupported_target": "Not a Gmail page", "login_required": "Sign in to Gmail"}.get(e.code, "The tool failed")
            return err(e.code, msg)  # type: ignore[arg-type]
        log.warning("tool error %s", type(e).__name__)
        return err("tool_exception", "The tool failed")

    async def get_active_window(p, inv):
        return ok(_foreground())

    async def open_application(p, inv):
        await desktop(True, inv)
        try:
            page = await d.browser.goto(d.gmail_url) if p.name == "gmail" else await d.browser.page()
            await page.bring_to_front()
            return ok({"opened": True, "window_title": (await page.title())[:200]})
        except Exception as e:
            return gmail_err(e)
        finally:
            await desktop(False, inv)

    async def search_browser(p, inv):
        try:
            url, _ = apply_url_policy(p.query, d.search_url_template)
        except ValueError:
            return err("tool_exception", "invalid_parameters")
        await desktop(True, inv)
        try:
            page = await d.browser.goto(url)
            return ok({"url": page.url, "title": (await page.title())[:200]})
        except Exception as e:
            return gmail_err(e)
        finally:
            await desktop(False, inv)

    async def get_screen_context(p, inv):
        try:
            page = await d.browser.page()
        except Exception as e:
            return gmail_err(e)
        try:
            px, py, scale, rect = await map_point(p.x, p.y, page)
        except MapError as e:
            return err(e.code, "Couldn't find that")  # type: ignore[arg-type]
        if p.captured_at is not None and await d.browser.scroll_time() > p.captured_at:
            return err("stale_target", "The page moved. Please point again")
        info = await page.evaluate(
            """([x, y, rowSel, addrAttr, edge]) => {
              const el = document.elementFromPoint(x, y);
              if (!el) return null;
              const row = el.closest('[role="row"]');
              if (!row) return null;
              const rows = Array.from(document.querySelectorAll(rowSel));
              const idx = rows.indexOf(row);
              if (idx < 0) return null;
              const r = row.getBoundingClientRect();
              const near = (y - r.top) < edge || (r.bottom - y) < edge;
              const s = row.querySelector('[' + addrAttr + ']');
              const sender = s ? (s.getAttribute('name') || s.textContent || '').trim() : '';
              const cells = (row.innerText || '').split('\\n').map(t => t.trim()).filter(Boolean);
              const subject = cells.find(t => t !== sender && t.length > 2) || '';
              return {idx, near, sender, subject, text: (row.innerText || '').slice(0, 200),
                      bounds: [r.left, r.top, r.width, r.height]};
            }""",
            [px, py, ROW_SELECTOR, SENDER_ADDRESS_ATTR, BOUNDARY_PX / scale],
        )
        if not info:
            return err("target_resolution_failed", "Couldn't find an email there")
        if info["near"]:
            return err("ambiguous_target", "Please point again")
        b = info["bounds"]
        target = ScreenTarget(
            app="chrome", target_kind="email_row", element_role="row", element_text=" ".join(info["text"].split())[:200],
            bounds=(int(rect.left + b[0] * scale), int(rect.top + b[1] * scale), int(b[2] * scale), int(b[3] * scale)),
            method="dom", confidence=0.9, ambiguous=False, untrusted=True,
            email_ref=EmailRef(list_view="inbox", row_index=int(info["idx"]), thread_id=None,
                               sender_text=info["sender"][:100] or None, subject_text=info["subject"][:100] or None),
        )
        return ok({"target": target.model_dump()})

    async def read_email(p, inv):
        ref = p.email_ref
        if ref.list_view != "inbox":
            return err("unsupported_target", "Not on the inbox")
        await desktop(True, inv)
        try:
            g = GmailPage(await d.browser.page())
            row = await g.locate_row(ref.row_index, ref.sender_text, ref.subject_text)
            await g.open_thread(row)
            data = await g.read_thread()
            last = data["messages"][-1]
            email = {
                "thread_id": data.get("thread_id"), "subject": data.get("subject") or ref.subject_text or "",
                "from_name": last.get("name") or None, "from_address": last.get("sender") or None,
                "messages": [{"sender": m["sender"], "sent_at": m.get("sent_at"), "text": m["text"]} for m in data["messages"]],
            }
            return ok(build_email_content(email, data.get("user_address") or None).model_dump())
        except Exception as e:
            return gmail_err(e)
        finally:
            await desktop(False, inv)

    async def create_email_draft(p, inv):
        if not p.approval_grant_id.strip():
            return err("denied_grant_invalid", "Approval is missing or invalid")
        await desktop(True, inv)
        try:
            g = GmailPage(await d.browser.page())
            if p.reply_to_thread_id is not None or p.subject.lower().startswith("re:"):
                await g.open_reply()  # we are in the thread opened by read_email
            else:
                await g.open_compose()
                if p.to:
                    await g.fill_to(p.to)
                await g.fill_subject(p.subject)
            await g.fill_body(p.body)
            saved = await g.wait_draft_saved()
            return ok({"draft_state": "saved_unsent" if saved else "unsaved", "thread_id": p.reply_to_thread_id})
        except Exception as e:
            return gmail_err(e)
        finally:
            await desktop(False, inv)

    async def request_confirmation(p, inv):
        if inv.for_step_tool is None or inv.for_step_parameters is None:
            return err("tool_exception", "invalid_parameters")
        pending = await d.registry.request(inv.task_id, p.for_step, inv.for_step_tool, inv.for_step_parameters, inv.for_step_context)
        out = await d.registry.await_outcome(pending.confirmation_id)
        return ok({"confirmation_id": pending.confirmation_id, "outcome": out.outcome, "grant_id": out.grant_id})

    return {
        "get_active_window": get_active_window, "get_screen_context": get_screen_context, "open_application": open_application,
        "search_browser": search_browser, "read_email": read_email, "create_email_draft": create_email_draft,
        "request_confirmation": request_confirmation,
    }
