"""Interpretation and compose steps (plan 2.1, 8.6, 9). Email content reaches only the compose call."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from backend.core.types import CancellationToken, ErrorCode
from backend.execution.email_content import sanitize_text
from backend.fusion.models import MultimodalInput, ScreenTarget
from backend.llm.gemini_client import CallBudget, GeminiClient, GeminiError
from backend.llm.models import LlmInterpretation, LlmStep
from backend.orchestrator import prompts
from backend.orchestrator.grammar import PlanInvalid, build_plan_steps, check_refs_safe, clean_address, with_confirmation
from backend.orchestrator.state import PlannedStep, TaskPlan

_RE_PREFIX = re.compile(r"^\s*(re|aw|fwd?)\s*:\s*", re.I)


class TaskFailure(Exception):
    def __init__(self, code: ErrorCode, message: str, retryable: bool = False) -> None:
        super().__init__(code)
        self.code, self.message, self.retryable = code, message, retryable


@dataclass
class TaskCtx:
    task_id: str
    owner: str | None
    mi: MultimodalInput
    plan: TaskPlan
    token: CancellationToken
    budget: CallBudget
    target: ScreenTarget | None = None
    grants: dict[int, str] = field(default_factory=dict)  # in memory only; never in a plan, log or event
    read_result: dict[str, Any] | None = None


_OPEN = re.compile(r"^(?:please |hey |can you |could you )*open (?:up )?(?:the |my )?"
                   r"(google chrome|chrome|chrome browser|the browser|browser|gmail|g mail|my email|email|mail|inbox)(?: please)?$")
_APP_OF = {"google chrome": "chrome", "chrome": "chrome", "chrome browser": "chrome", "the browser": "chrome", "browser": "chrome",
           "gmail": "gmail", "g mail": "gmail", "my email": "gmail", "email": "gmail", "mail": "gmail", "inbox": "gmail"}


def local_interpretation(transcript: str) -> LlmInterpretation | None:
    """Exact "open chrome" / "open gmail" requests are planned without a Gemini call: they need no language model,
    and they then still work while the AI service is unavailable (observed: repeated HTTP 503). The result goes
    through the same grammar, executor and safety gate as a Gemini plan. Anything else returns None."""
    t = re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", (transcript or "").lower())).strip()
    m = _OPEN.match(t)
    if not m:
        return None
    app = _APP_OF[m.group(1)]
    title = "Chrome" if app == "chrome" else "Gmail"
    return LlmInterpretation(intent="open_app", goal=f"Open {title}",
                             steps=[LlmStep(action=f"Open {title}", tool="open_application", name=app)])


def _gemini_failure(e: GeminiError) -> TaskFailure:
    return TaskFailure(e.code, e.message, e.retryable)


async def interpret(ctx: TaskCtx, gemini: GeminiClient) -> tuple[str, str, list[PlannedStep]]:
    """ONE interpretation call. Returns (intent, goal, steps with confirmations inserted by code)."""
    meta = None
    if ctx.target is not None:
        meta = {"app": ctx.target.app, "role": ctx.target.element_role, "text": (ctx.target.element_text or "")[:200]}
    interp = local_interpretation(ctx.mi.voice.transcript) if ctx.target is None else None
    if interp is None:
        try:
            interp = await gemini.interpret(
                prompts.INTERPRET_SYSTEM, prompts.interpret_user(ctx.mi.voice.transcript, meta),
                ctx.owner, ctx.budget, with_target=meta is not None,
            )
        except GeminiError as e:
            raise _gemini_failure(e) from None
    if interp.intent == "unknown":
        msg = sanitize_text(interp.clarification or "I did not understand that request.")[:200]
        raise TaskFailure("missing_information", msg)
    try:
        steps = build_plan_steps(interp)
        for s in steps:
            check_refs_safe(s.parameters)
    except PlanInvalid as e:
        if str(e) == "open_application name":   # e.g. "open notepad": say what IS supported instead of a vague failure
            raise TaskFailure("plan_invalid", "I can only open Chrome or Gmail.") from None
        raise TaskFailure("plan_invalid", "I could not make a safe plan for that request") from None
    if interp.intent == "reply_email" and (ctx.target is None or ctx.target.email_ref is None):
        raise TaskFailure("missing_information", "Select an email first, then ask me to reply.")
    return interp.intent, sanitize_text(interp.goal)[:200] or "Help with email", with_confirmation(steps)


def derive_recipient(read: dict[str, Any]) -> str:
    """to = sender of the latest message not sent by the user, computed in code (plan 8.6 item 4)."""
    me = (read.get("user_address") or "").strip().lower()
    if not me:
        return ""
    for m in reversed(read.get("messages", [])):
        sender = str(m.get("sender", "")).strip().lower()
        if sender and sender != me:
            return clean_address(sender)
    return ""


def derive_subject(subject: str) -> str:
    s = sanitize_text(subject or "").strip()
    while _RE_PREFIX.match(s):
        s = _RE_PREFIX.sub("", s, count=1)
    return ("Re: " + s)[:300]


async def compose_continuation(ctx: TaskCtx, gemini: GeminiClient) -> list[PlannedStep]:
    read = ctx.read_result or {}
    to = derive_recipient(read)
    if not to:
        raise TaskFailure("missing_information", "I could not find who to reply to.")
    try:
        reply = await gemini.compose_reply(
            prompts.COMPOSE_SYSTEM,
            prompts.compose_user(ctx.mi.voice.transcript, read.get("subject", ""), read.get("from_address") or "", read.get("messages", [])),
            ctx.owner, ctx.budget,
        )
    except GeminiError as e:
        raise _gemini_failure(e) from None
    body = sanitize_text(reply.body).strip()[:4000]
    if not body:
        raise TaskFailure("llm_invalid_output", "The AI response could not be used")
    idx = len(ctx.plan.steps)
    params = {"to": to, "subject": derive_subject(read.get("subject", "")), "body": body, "reply_to_thread_id": read.get("thread_id")}
    return [
        PlannedStep(action="Ask for your approval", tool="request_confirmation", parameters={"for_step": idx + 1, "reason": "Review the reply before saving a draft"}),
        PlannedStep(action="Save the reply as a draft", tool="create_email_draft", parameters=params, requires_confirmation=True),
    ]


def reply_context(read: dict[str, Any]) -> dict[str, Any]:
    ident = {"sender": str(read.get("from_name") or read.get("from_address") or "")[:200], "subject": str(read.get("subject", ""))[:200]}
    return {"identified_email": ident, "in_reply_to": ident, "suspicious": bool((read.get("flags") or {}).get("suspicious"))}
