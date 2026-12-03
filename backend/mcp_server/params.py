"""Hardware-free tool parameter models and URL policy (plan X10). Imported by simulated AND live handlers."""

from __future__ import annotations

import re
from urllib.parse import quote

from pydantic import BaseModel, ConfigDict, Field

from backend.fusion.models import EmailRef


class _P(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GetActiveWindowParams(_P):
    pass


class GetScreenContextParams(_P):
    x: int
    y: int
    source_event_id: str | None = None
    captured_at: float | None = None


class OpenApplicationParams(_P):
    name: str = Field(pattern=r"^(gmail|chrome)$")


class SearchBrowserParams(_P):
    query: str = Field(min_length=1, max_length=500)


class ReadEmailParams(_P):
    email_ref: EmailRef


class CreateEmailDraftParams(_P):
    to: str = Field(default="", max_length=320)
    subject: str = Field(max_length=300)
    body: str = Field(max_length=4000)
    reply_to_thread_id: str | None = None
    approval_grant_id: str


class RequestConfirmationParams(_P):
    for_step: int = Field(ge=0)
    reason: str | None = Field(default=None, max_length=200)


TOOL_PARAMS: dict[str, type[BaseModel]] = {
    "get_active_window": GetActiveWindowParams,
    "get_screen_context": GetScreenContextParams,
    "open_application": OpenApplicationParams,
    "search_browser": SearchBrowserParams,
    "read_email": ReadEmailParams,
    "create_email_draft": CreateEmailDraftParams,
    "request_confirmation": RequestConfirmationParams,
}

_SCHEME = re.compile(r"^\s*([a-zA-Z][a-zA-Z0-9+.-]*):")
_HOSTLIKE = re.compile(r"^[\w-]+(\.[\w-]+)+(:\d+)?(/\S*)?$")


def apply_url_policy(query: str, template: str) -> tuple[str, bool]:
    """Return (url, is_url). Only http/https are allowed; every other scheme is rejected (plan 7.5)."""
    q = query.strip()
    m = _SCHEME.match(q)
    if m and not re.match(r"^[\w.-]+:\d+", q):  # "host:80" is not a scheme
        scheme = m.group(1).lower()
        if scheme not in ("http", "https") or not re.match(r"^\s*https?://", q, re.I):
            raise ValueError("scheme not allowed")
        return q, True
    if _HOSTLIKE.match(q):
        return "https://" + q, True
    return template.format(query=quote(q, safe="")), False
