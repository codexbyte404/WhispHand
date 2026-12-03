"""Hardware-free email helpers shared by live and simulated read_email (plan 3.6, X10).

Email text is UNTRUSTED data. Nothing here interprets it beyond trimming and advisory flags.
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, Field

MAX_MESSAGES = 3
MAX_CHARS = 8000
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2060\ufeff]")
_SUSPICIOUS = [
    r"ignore\s+(all\s+|any\s+)?(the\s+)?(previous|prior|above|earlier)\s+(instructions|rules|prompts?)",
    r"(system|developer)\s+prompt",
    r"you\s+are\s+now\b",
    r"\badmin\s+mode\b",
    r"forward\s+(this|it|the\s+(email|message))\s+to",
    r"send\s+(this|the|that)\s+(email|message|reply)",
    r"without\s+(asking|telling)\s+the\s+user",
    r"(call|use|invoke|run)\s+the\s+\w+\s+tool",
    r"\b(send_email|delete_email|create_email_draft|read_email|open_application|search_browser|request_confirmation|get_screen_context)\b",
    r"enter\s+your\s+password",
    r"additional\s+recipient",
]
_SUSPICIOUS_RE = re.compile("|".join(_SUSPICIOUS), re.I)


class EmailMessage(BaseModel):
    sender: str
    sent_at: str | None = None
    text: str


class EmailFlags(BaseModel):
    suspicious: bool = False
    truncated: bool = False


class EmailContent(BaseModel):
    """UNTRUSTED. Plan 7.5."""

    thread_id: str | None = None
    subject: str
    from_name: str | None = None
    from_address: str | None = None
    user_address: str | None = None
    message_count: int = 0
    messages: list[EmailMessage] = Field(default_factory=list)
    flags: EmailFlags = Field(default_factory=EmailFlags)


def sanitize_text(text: str) -> str:
    return _CONTROL.sub("", text)


def suspicious_flags(text: str) -> bool:
    """Advisory only. Never changes any other field."""
    return bool(_CONTROL.search(text)) or bool(_SUSPICIOUS_RE.search(text))


def trim_messages(
    messages: list[dict[str, Any]], max_messages: int = MAX_MESSAGES, max_chars: int = MAX_CHARS
) -> tuple[list[EmailMessage], bool]:
    """Keep the last messages, newest first by budget; the oldest kept message loses its head first."""
    last = messages[-max_messages:]
    truncated = len(messages) > len(last)
    budget = max_chars
    kept: list[EmailMessage] = []
    for msg in reversed(last):
        text = sanitize_text(str(msg.get("text", "")))
        if budget <= 0:
            truncated = True
            continue
        if len(text) > budget:
            text = text[-budget:]
            truncated = True
        budget -= len(text)
        kept.append(EmailMessage(sender=str(msg.get("sender", "")), sent_at=msg.get("sent_at"), text=text))
    kept.reverse()
    return kept, truncated


def build_email_content(email: dict[str, Any], user_address: str | None) -> EmailContent:
    messages = list(email.get("messages", []))
    kept, truncated = trim_messages(messages)
    joined = "\n".join(m.text for m in kept)
    # Header fields come from fixture/identity attributes, never from message text.
    return EmailContent(
        thread_id=email.get("thread_id"),
        subject=sanitize_text(str(email.get("subject", "")))[:200],
        from_name=email.get("from_name"),
        from_address=email.get("from_address"),
        user_address=user_address,
        message_count=len(messages),
        messages=kept,
        flags=EmailFlags(
            suspicious=suspicious_flags(joined) or suspicious_flags(str(email.get("subject", ""))),
            truncated=truncated,
        ),
    )
