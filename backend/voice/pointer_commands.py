"""Voice pointer commands: "scroll down", "move my cursor to the top right", "click", "select this", "open this".

These are input controls, the spoken equivalent of the gesture mouse, not tasks: they are matched deterministically
(no LLM), never reach the Orchestrator or a tool, and use the same gates as gestures: gesture control must be armed,
e-stop must be off, and clicks are refused while the click lock is held (confirmation or consent dialog open).
Anything not matched exactly here goes on to Fusion and Gemini as before ("reply to this" is not a pointer command).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_SCROLL = re.compile(r"^(?:please )?scroll (up|down)(?: (a lot|more|a little|a bit))?$")
_MOVE = re.compile(r"^(?:please )?move (?:the |my )?(?:cursor|mouse|pointer) (?:to )?(?:the )?"
                   r"(top|bottom|upper|lower|center|centre|middle)?(?: ?(left|right|center|centre|middle))?(?: corner)?$")
_CLICK = {"click", "click this", "click that", "select this", "select that", "select it", "click it", "left click"}
_DOUBLE = {"double click", "open this", "open that", "open it"}


@dataclass(frozen=True)
class PointerCommand:
    kind: str                 # "scroll" | "move" | "click" | "double_click"
    amount: int = 0           # scroll steps (+ up, - down)
    fx: float = 0.5           # move target as a fraction of the screen
    fy: float = 0.5


def parse(text: str) -> PointerCommand | None:
    t = re.sub(
        r"\s+",
        " ",
        re.sub(r"[^\w\s]", " ", (text or "").lower())
    ).strip()

    # Remove polite prefixes without using an LLM.
    t = re.sub(
        r"^(?:(?:please|can you|could you|would you)\s+)+",
        "",
        t
    ).strip()

    if m := _SCROLL.match(t):
        size = {
            "a lot": 15,
            "more": 10,
            "a little": 3,
            "a bit": 3,
        }.get(m.group(2) or "", 6)
        return PointerCommand(
            "scroll",
            amount=size if m.group(1) == "up" else -size
        )

    if m := _MOVE.match(t):
        v, h = m.group(1), m.group(2)
        if v is None and h is None:
            return None
        fy = {
            "top": 0.08,
            "upper": 0.08,
            "bottom": 0.92,
            "lower": 0.92,
        }.get(v or "", 0.5)
        fx = {"left": 0.08, "right": 0.92}.get(h or "", 0.5)
        return PointerCommand("move", fx=fx, fy=fy)
    if t in _CLICK:
        return PointerCommand("click")
    if t in _DOUBLE:
        return PointerCommand("double_click")
    return None


class PointerActions:
    def __init__(self, mouse_fn, is_armed, is_click_locked, is_estop, is_desktop_busy) -> None:
        self._mouse_fn, self._armed, self._locked, self._estop, self._busy = mouse_fn, is_armed, is_click_locked, is_estop, is_desktop_busy

    def run(self, cmd: PointerCommand) -> tuple[bool, str]:
        """Blocking (call in an executor). Returns (performed, message for the activity log)."""
        if self._estop():
            return False, "Emergency stop is engaged."
        if not self._armed():
            return False, f'"{cmd.kind.replace("_", " ")}" needs gesture control: turn on "Arm gesture mouse control" first.'
        if self._busy():
            return False, "WhispHand is already working on the desktop."
        m = self._mouse_fn()
        if cmd.kind == "scroll":
            m.scroll(cmd.amount)
            return True, f"Scrolled {'up' if cmd.amount > 0 else 'down'}."
        if cmd.kind == "move":
            w, h = m.size()
            m.move(int(cmd.fx * (w - 1)), int(cmd.fy * (h - 1)))
            return True, "Moved the cursor."
        if self._locked():
            return False, "Clicks are locked while an approval or consent dialog is open."
        x, y = m.position()
        m.click(x, y)
        if cmd.kind == "double_click":
            m.click(x, y)
        return True, "Clicked." if cmd.kind == "click" else "Double-clicked."
