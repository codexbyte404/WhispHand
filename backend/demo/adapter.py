"""Mock mailbox, synthetic row geometry and the simulated pointing event (plan 3.11, demo-mode spec)."""

from __future__ import annotations

import copy
import json
import pathlib
import secrets
from typing import Any, Literal

from pydantic import BaseModel

from backend.fusion.models import GestureEvent

DATA_FILE = pathlib.Path(__file__).parent / "data" / "emails.json"
WINDOW = (0, 0, 800, 720)
LIST_TOP, ROW_HEIGHT, ROW_COUNT, BOUNDARY_PX = 120, 64, 6, 6


class UnknownEmailId(ValueError):
    pass


class MockEmail(BaseModel):
    id: str
    thread_id: str
    subject: str
    from_name: str
    from_address: str
    messages: list[dict[str, Any]]


class Mailbox:
    def __init__(self, path: pathlib.Path = DATA_FILE) -> None:
        raw = json.loads(path.read_text(encoding="utf-8"))
        self.notice: str = raw["notice"]
        self.user_address: str = raw["user_address"]
        self._emails = tuple(MockEmail(**e) for e in raw["emails"])

    @property
    def emails(self) -> tuple[MockEmail, ...]:
        return self._emails

    def index_of(self, email_id: str) -> int:
        for i, e in enumerate(self._emails):
            if e.id == email_id:
                return i
        raise UnknownEmailId(email_id)

    def find(self, row_index: int | None, thread_id: str | None) -> dict[str, Any] | None:
        for i, e in enumerate(self._emails):
            if (row_index is None or i == row_index) and (thread_id is None or e.thread_id == thread_id):
                if row_index is None and thread_id is None:
                    return None
                return copy.deepcopy(e.model_dump())  # fresh copy: callers cannot mutate the mailbox
        return None

    def has_thread(self, thread_id: str) -> bool:
        return any(e.thread_id == thread_id for e in self._emails)


def row_centre(i: int) -> tuple[int, int]:
    return 400, LIST_TOP + ROW_HEIGHT * i + ROW_HEIGHT // 2


def row_rect(i: int) -> tuple[int, int, int, int]:
    return 0, LIST_TOP + ROW_HEIGHT * i, 800, ROW_HEIGHT


RowKind = Literal["row", "boundary", "none", "outside"]


def row_at(x: int, y: int) -> tuple[RowKind, int | None]:
    if not (WINDOW[0] <= x < WINDOW[2] and WINDOW[1] <= y < WINDOW[3]):
        return "outside", None
    if not (LIST_TOP <= y < LIST_TOP + ROW_HEIGHT * ROW_COUNT):
        return "none", None
    i, d = divmod(y - LIST_TOP, ROW_HEIGHT)
    if d < BOUNDARY_PX or d >= ROW_HEIGHT - BOUNDARY_PX:
        return "boundary", i
    return "row", i


def pointing_event(mailbox: Mailbox, email_id: str, session_id: str | None, timestamp: float) -> GestureEvent:
    """A simulated `activate` gesture for a clicked mock email. Fresh event_id per call."""
    i = mailbox.index_of(email_id)
    return GestureEvent(
        event_id=secrets.token_hex(16),
        type="activate",
        position=row_centre(i),
        confidence=1.0,
        timestamp=timestamp,
        dwell_ms=None,
        hand_landmarks=None,
        session_id=session_id,
    )
