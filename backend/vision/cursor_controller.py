"""Normalized hand position -> physical screen pixels, smoothing, dead-zone, clamping (plan 2.2, 13.1).

Mapping is pure and testable; OS calls go through an injected `os_mouse` so tests never move the real mouse.
"""

from __future__ import annotations

from dataclasses import dataclass

INSET = 0.10          # active region: the central 80% of the camera frame spans the whole screen
ALPHA = 0.40          # EMA weight of the new sample
DEAD_ZONE_PX = 6
EDGE = 2              # never target the PyAutoGUI fail-safe corners


@dataclass
class CursorMapper:
    width: int
    height: int
    mirror: bool = True
    _x: float | None = None
    _y: float | None = None

    def raw(self, nx: float, ny: float) -> tuple[float, float]:
        if self.mirror:
            nx = 1.0 - nx
        span = 1.0 - 2 * INSET
        fx = min(1.0, max(0.0, (nx - INSET) / span))
        fy = min(1.0, max(0.0, (ny - INSET) / span))
        return fx * (self.width - 1), fy * (self.height - 1)

    def clamp(self, x: float, y: float) -> tuple[int, int]:
        return int(min(self.width - 1 - EDGE, max(EDGE, round(x)))), int(min(self.height - 1 - EDGE, max(EDGE, round(y))))

    def update(self, nx: float, ny: float) -> tuple[int, int]:
        rx, ry = self.raw(nx, ny)
        if self._x is None or self._y is None:
            self._x, self._y = rx, ry
        else:
            sx, sy = ALPHA * rx + (1 - ALPHA) * self._x, ALPHA * ry + (1 - ALPHA) * self._y
            if abs(sx - self._x) >= DEAD_ZONE_PX or abs(sy - self._y) >= DEAD_ZONE_PX:
                self._x, self._y = sx, sy
        return self.clamp(self._x, self._y)

    def reset(self) -> None:
        self._x = self._y = None


class PyAutoGuiMouse:
    """Real OS mouse. Imported lazily so the demo image never loads PyAutoGUI."""

    def __init__(self) -> None:
        import pyautogui

        pyautogui.FAILSAFE = True
        pyautogui.PAUSE = 0
        self._p = pyautogui

    def size(self) -> tuple[int, int]:
        w, h = self._p.size()
        return int(w), int(h)

    def move(self, x: int, y: int) -> None:
        try:
            self._p.moveTo(x, y, _pause=False)
        except self._p.FailSafeException:
            pass

    def click(self, x: int, y: int) -> None:
        try:
            self._p.click(x, y, _pause=False)
        except self._p.FailSafeException:
            pass

    def scroll(self, amount: int) -> None:
        try:
            self._p.scroll(amount * 40, _pause=False)
        except self._p.FailSafeException:
            pass
