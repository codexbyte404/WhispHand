"""Consent store and egress guard (plan 7.6, 7.9, 8.5). Consent is per session in demo mode."""

from __future__ import annotations

from typing import Literal

from backend.core.types import ConsentState
from backend.security.audit import audit

DataKind = Literal[
    "transcript_text",
    "screen_target_metadata",
    "email_content",
    "screenshot_crop",
    "camera_frame",
    "audio",
    "credentials",
]
CONSENT_FLAGS = ("transcripts_to_llm", "email_content_to_llm", "screenshot_crops_to_llm", "cloud_speech")
DEMO_SETTABLE = frozenset({"transcripts_to_llm", "email_content_to_llm"})
_KIND_TO_FLAG = {
    "transcript_text": "transcripts_to_llm",
    "screen_target_metadata": "transcripts_to_llm",
    "email_content": "email_content_to_llm",
    "screenshot_crop": "screenshot_crops_to_llm",
}
NEVER = frozenset({"camera_frame", "audio", "credentials"})


class EgressDenied(Exception):
    def __init__(self, code: Literal["consent_required", "denied_forbidden"], message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class ConsentStore:
    def __init__(self) -> None:
        self._by_session: dict[str | None, dict[str, bool]] = {}

    def get(self, flag: str, session_id: str | None = None) -> bool:
        return self._by_session.get(session_id, {}).get(flag, False)

    def state(self, session_id: str | None = None) -> ConsentState:
        return ConsentState(**{f: self.get(f, session_id) for f in CONSENT_FLAGS})

    def set(self, flag: str, value: bool, session_id: str | None = None) -> ConsentState:
        if flag not in CONSENT_FLAGS:
            raise ValueError("unknown consent flag")
        self._by_session.setdefault(session_id, {})[flag] = bool(value)
        audit("consent_changed", flag=flag, value=bool(value), session=session_id)
        return self.state(session_id)

    def purge(self, session_id: str) -> None:
        self._by_session.pop(session_id, None)


class EgressGuard:
    def __init__(self, consent: ConsentStore) -> None:
        self._consent = consent

    def authorize(self, kinds: set[str], purpose: str, session_id: str | None = None) -> None:
        for kind in kinds:
            if kind in NEVER or kind not in _KIND_TO_FLAG:
                audit("egress_denied", data_kind=kind, purpose=purpose)
                raise EgressDenied("denied_forbidden", "This data is never sent")
            if not self._consent.get(_KIND_TO_FLAG[kind], session_id):
                audit("egress_denied", data_kind=kind, purpose=purpose)
                raise EgressDenied("consent_required", "Permission is needed")
