"""Gesture state machine (gesture-engine spec, plan 2.2). Pure: landmarks + time in, decisions out. No hardware.

Postures (MediaPipe 21-point hand, normalized coordinates):
- move: index finger extended -> cursor follows landmark 8.
- click: thumb tip (4) to index tip (8) distance below PINCH_ON (relative to hand size), released above PINCH_OFF.
- scroll: index + middle extended, ring + pinky curled, vertical motion.
- pause: fist or no hand.
- activate (pointing): move posture held within POINT_RADIUS_PX for POINT_DWELL_MS with confidence >= 0.7.
  One episode keeps one event_id, refreshed every 500 ms for at most 3000 ms (plan 2.2).
"""

from __future__ import annotations

import math
import secrets
from dataclasses import dataclass, field

PINCH_ON, PINCH_OFF = 0.28, 0.42          # fraction of hand size (wrist 0 -> middle MCP 9)
CLICK_DEBOUNCE_S = 0.4
CLICK_MIN_CONF, POINT_MIN_CONF = 0.8, 0.7
POINT_DWELL_S, POINT_RADIUS_PX = 0.6, 40
POINT_REFRESH_S, POINT_EPISODE_MAX_S = 0.5, 3.0
SCROLL_GAIN, SCROLL_MAX = 40.0, 10


def _d(a, b) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def finger_extended(lm, tip: int, pip: int) -> bool:
    return _d(lm[tip], lm[0]) > _d(lm[pip], lm[0]) * 1.12


@dataclass
class Decision:
    posture: str                      # "move" | "pinch" | "scroll" | "pause"
    pointer: tuple[float, float] | None = None   # normalized landmark-8 position (unmirrored)
    click: bool = False
    scroll: int = 0
    activate: dict | None = None      # {"event_id", "dwell_ms", "new": bool}


@dataclass
class GestureRecognizer:
    pinched: bool = False
    last_click: float = -10.0
    dwell_anchor: tuple[float, float] | None = None
    dwell_start: float | None = None
    episode_id: str | None = None
    episode_start: float = 0.0
    last_emit: float = -10.0
    consumed_until: float = 0.0
    scroll_y: float | None = None
    history: list = field(default_factory=list)

    def reset_pointing(self) -> None:
        self.dwell_anchor = self.dwell_start = self.episode_id = None

    def update(self, lm, conf: float, now: float, screen_xy: tuple[int, int] | None) -> Decision:
        """lm: 21 (x, y[, z]) tuples or None; screen_xy: mapped cursor position for dwell checks."""
        if not lm or conf < 0.5:
            self.pinched = False
            self.reset_pointing()
            self.scroll_y = None
            return Decision("pause")
        size = max(1e-6, _d(lm[0], lm[9]))
        pinch = _d(lm[4], lm[8]) / size
        idx = finger_extended(lm, 8, 6)
        mid = finger_extended(lm, 12, 10)
        ring = finger_extended(lm, 16, 14)
        pinky = finger_extended(lm, 20, 18)

        # pinch with hysteresis; click on onset only, debounced
        click = False
        if not self.pinched and pinch < PINCH_ON:
            self.pinched = True
            if now - self.last_click >= CLICK_DEBOUNCE_S and conf >= CLICK_MIN_CONF:
                click = True
                self.last_click = now
        elif self.pinched and pinch > PINCH_OFF:
            self.pinched = False
        if self.pinched:
            self.reset_pointing()
            return Decision("pinch", pointer=(lm[8][0], lm[8][1]), click=click)

        if idx and mid and not ring and not pinky:
            y = (lm[8][1] + lm[12][1]) / 2
            amount = 0
            if self.scroll_y is not None:
                amount = int(max(-SCROLL_MAX, min(SCROLL_MAX, round((self.scroll_y - y) * SCROLL_GAIN))))
            self.scroll_y = y
            self.reset_pointing()
            return Decision("scroll", scroll=amount)
        self.scroll_y = None

        if not idx:
            self.reset_pointing()
            return Decision("pause")

        act = self._dwell(now, conf, screen_xy)
        return Decision("move", pointer=(lm[8][0], lm[8][1]), activate=act)

    def _dwell(self, now: float, conf: float, xy: tuple[int, int] | None) -> dict | None:
        if xy is None or conf < POINT_MIN_CONF:
            self.reset_pointing()
            return None
        if self.dwell_anchor is None or math.hypot(xy[0] - self.dwell_anchor[0], xy[1] - self.dwell_anchor[1]) > POINT_RADIUS_PX:
            self.dwell_anchor, self.dwell_start, self.episode_id = (float(xy[0]), float(xy[1])), now, None
            return None
        assert self.dwell_start is not None
        held = now - self.dwell_start
        if self.episode_id is None:
            if held >= POINT_DWELL_S:
                self.episode_id, self.episode_start, self.last_emit = secrets.token_hex(16), now, now
                return {"event_id": self.episode_id, "dwell_ms": int(held * 1000), "new": True}
            return None
        if now - self.episode_start > POINT_EPISODE_MAX_S:
            # episode over: a new one needs another full dwell from here
            self.dwell_start, self.episode_id = now, None
            return None
        if now - self.last_emit >= POINT_REFRESH_S:
            self.last_emit = now
            return {"event_id": self.episode_id, "dwell_ms": int(held * 1000), "new": False}
        return None
