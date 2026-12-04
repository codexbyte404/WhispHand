"""Normalized hand position -> physical screen pixels (plan 2.2, 13.1).

Mapping: only the central part of the camera frame (1 / sensitivity of each axis) spans the whole screen, so small hand
motions reach every edge. Filtering: a One Euro filter (Casiez et al. 2012) per axis: heavy smoothing when the hand is
almost still (no jitter), almost none when it moves fast (no lag). A 1.5 px dead zone removes sub-pixel shimmer.
Mapping is pure and testable; OS calls go through an injected `os_mouse` so tests never move the real mouse.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field

SENSITIVITY = 1.6     # central 62.5% of the frame covers the screen; tunable 1.0..3.0
SMOOTHING = 0.5       # 0 = raw, 1 = smoothest; tunable
BETA = 20.0           # cutoff increase per (screen widths / s) of speed
DEAD_ZONE_PX = 1.5
EDGE = 2              # never target the PyAutoGUI fail-safe corners
NOMINAL_DT = 1 / 30


def _alpha(cutoff_hz: float, dt: float) -> float:
    tau = 1.0 / (2 * math.pi * cutoff_hz)
    return 1.0 / (1.0 + tau / dt)


@dataclass
class OneEuro:
    min_cutoff: float = 1.0
    beta: float = BETA
    d_cutoff: float = 1.0
    x: float | None = None
    dx: float = 0.0

    def __call__(self, v: float, dt: float, scale: float) -> float:
        if self.x is None:
            self.x = v
            return v
        dv = (v - self.x) / dt
        self.dx += _alpha(self.d_cutoff, dt) * (dv - self.dx)
        cutoff = self.min_cutoff + self.beta * abs(self.dx) / scale
        self.x += _alpha(cutoff, dt) * (v - self.x)
        return self.x


@dataclass
class CursorMapper:
    width: int
    height: int
    mirror: bool = True
    sensitivity: float = SENSITIVITY
    smoothing: float = SMOOTHING
    _fx: OneEuro = field(default_factory=OneEuro)
    _fy: OneEuro = field(default_factory=OneEuro)
    _out: tuple[float, float] | None = None
    _t: float | None = None

    def configure(self, sensitivity: float | None = None, smoothing: float | None = None) -> None:
        if sensitivity is not None:
            self.sensitivity = min(3.0, max(1.0, sensitivity))
        if smoothing is not None:
            self.smoothing = min(1.0, max(0.0, smoothing))

    def raw(self, nx: float, ny: float) -> tuple[float, float]:
        if self.mirror:
            nx = 1.0 - nx
        span = 1.0 / self.sensitivity
        lo = 0.5 - span / 2
        fx = min(1.0, max(0.0, (nx - lo) / span))
        fy = min(1.0, max(0.0, (ny - lo) / span))
        return fx * (self.width - 1), fy * (self.height - 1)

    def clamp(self, x: float, y: float) -> tuple[int, int]:
        return int(min(self.width - 1 - EDGE, max(EDGE, round(x)))), int(min(self.height - 1 - EDGE, max(EDGE, round(y))))

    def update(self, nx: float, ny: float, t: float | None = None) -> tuple[int, int]:
        rx, ry = self.raw(nx, ny)
        dt = NOMINAL_DT if t is None or self._t is None else max(1e-3, min(0.25, t - self._t))
        self._t = t
        if self.smoothing <= 0:
            sx, sy = rx, ry
        else:
            mc = 4.0 - 3.7 * self.smoothing          # min cutoff 4 Hz (light) .. 0.3 Hz (heavy)
            self._fx.min_cutoff = self._fy.min_cutoff = mc
            sx, sy = self._fx(rx, dt, self.width), self._fy(ry, dt, self.width)
        if self._out is None or abs(sx - self._out[0]) >= DEAD_ZONE_PX or abs(sy - self._out[1]) >= DEAD_ZONE_PX:
            self._out = (sx, sy)
        return self.clamp(*self._out)

    def reset(self) -> None:
        self._fx, self._fy, self._out, self._t = OneEuro(), OneEuro(), None, None


class PyAutoGuiMouse:
    """Real OS mouse. Imported lazily so the demo image never loads PyAutoGUI.

    Moves use Win32 SetCursorPos directly (one syscall, no PyAutoGUI bookkeeping per frame); clicks and scrolls use
    PyAutoGUI. Coordinates are physical pixels (the launcher makes the process per-monitor DPI aware)."""

    def __init__(self) -> None:
        import pyautogui

        pyautogui.FAILSAFE = True
        pyautogui.PAUSE = 0
        self._p = pyautogui
        try:
            import ctypes

            self._set = ctypes.windll.user32.SetCursorPos
        except (ImportError, AttributeError):
            self._set = None

    def size(self) -> tuple[int, int]:
        w, h = self._p.size()
        return int(w), int(h)

    def position(self) -> tuple[int, int]:
        x, y = self._p.position()
        return int(x), int(y)

    def move(self, x: int, y: int) -> None:
        if self._set is not None:
            self._set(int(x), int(y))
            return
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
            self._p.scroll(amount * 60, _pause=False)   # 60 = half a wheel notch per step
        except self._p.FailSafeException:
            pass
