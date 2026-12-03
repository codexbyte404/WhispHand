"""ClickLock (plan 8.2): while held, the gesture engine performs no OS clicks. Reference-counted per reason."""

from __future__ import annotations

from collections import Counter

REASONS = {"confirmation_pending", "consent_dialog", "estop"}


class ClickLock:
    def __init__(self) -> None:
        self._held: Counter[str] = Counter()

    def acquire(self, reason: str) -> None:
        if reason not in REASONS:
            raise ValueError("unknown click-lock reason")
        self._held[reason] += 1

    def release(self, reason: str) -> None:
        if self._held[reason] > 0:
            self._held[reason] -= 1
        if self._held[reason] == 0:
            del self._held[reason]

    def clear(self, reason: str) -> None:
        self._held.pop(reason, None)

    @property
    def locked(self) -> bool:
        return sum(self._held.values()) > 0

    @property
    def reasons(self) -> list[str]:
        return sorted(self._held)
