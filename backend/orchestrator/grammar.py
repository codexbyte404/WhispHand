"""Per-intent step grammar (plan 8.6 item 2). Anything outside the grammar is `plan_invalid`; no guessing."""

from __future__ import annotations

import re
from typing import Any

from backend.llm.models import LlmInterpretation, LlmStep
from backend.orchestrator.state import PlannedStep

_EMAIL = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$")
APP_NAMES = {"gmail", "chrome"}


class PlanInvalid(Exception):
    pass


def clean_address(value: str | None) -> str:
    """A recipient is kept only if it is a single plausible address; otherwise it is blank (preview warns)."""
    v = (value or "").strip()
    return v if _EMAIL.match(v) and len(v) <= 320 else ""


def _open_app(step: LlmStep) -> PlannedStep:
    name = (step.name or "").strip().lower()
    if name not in APP_NAMES:
        raise PlanInvalid("open_application name")
    return PlannedStep(action=step.action or f"Open {name}", tool="open_application", parameters={"name": name})


def build_plan_steps(interp: LlmInterpretation) -> list[PlannedStep]:
    """Validate the interpretation against the intent grammar and return code-built steps.

    The LLM never supplies tool parameters other than the allowed free-text fields, never supplies
    request_confirmation, grant ids or email_ref; code adds those.
    """
    steps, intent = interp.steps, interp.intent
    tools = [s.tool for s in steps]
    if intent == "unknown":
        if steps:
            raise PlanInvalid("unknown intent has steps")
        return []
    if intent == "open_app":
        if tools != ["open_application"]:
            raise PlanInvalid("open_app grammar")
        return [_open_app(steps[0])]
    if intent == "search_browser":
        q = (steps[0].query or "").strip() if tools == ["search_browser"] else ""
        if not q:
            raise PlanInvalid("search_browser grammar")
        return [PlannedStep(action=steps[0].action or "Search", tool="search_browser", parameters={"query": q[:500]})]
    if intent == "reply_email":
        if tools != ["read_email"]:
            raise PlanInvalid("reply_email grammar")
        return [PlannedStep(action="Read the selected email", tool="read_email", parameters={}, replan_after=True)]
    if intent == "compose_email":
        if tools not in (["create_email_draft"], ["open_application", "create_email_draft"]):
            raise PlanInvalid("compose_email grammar")
        out: list[PlannedStep] = []
        if tools[0] == "open_application":
            first = _open_app(steps[0])
            if first.parameters["name"] != "gmail":
                raise PlanInvalid("compose_email opens gmail")
            out.append(first)
        d = steps[-1]
        subject, body = (d.subject or "").strip(), (d.body or "").strip()
        if not subject or not body:
            raise PlanInvalid("draft needs subject and body")
        params = {"to": clean_address(d.to), "subject": subject[:300], "body": body[:4000], "reply_to_thread_id": None}
        out.append(PlannedStep(action="Create the draft", tool="create_email_draft", parameters=params, requires_confirmation=True))
        return out
    raise PlanInvalid("unknown intent")


def with_confirmation(steps: list[PlannedStep]) -> list[PlannedStep]:
    """Insert request_confirmation(for_step=N) before every approval-required step (code, never the LLM)."""
    from backend.security.permissions import POLICY

    out: list[PlannedStep] = []
    for s in steps:
        if POLICY.get(s.tool) and POLICY[s.tool].approval_required:
            out.append(
                PlannedStep(action="Ask for your approval", tool="request_confirmation",
                            parameters={"for_step": len(out) + 1, "reason": "Review before saving a draft"})
            )
        out.append(s)
    return out


def check_refs_safe(params: dict[str, Any]) -> None:
    """The MVP never binds step results into parameters, so any `$ref` in LLM-free data is rejected."""
    for v in params.values():
        if isinstance(v, dict) and "$ref" in v:
            raise PlanInvalid("$ref is not allowed")
