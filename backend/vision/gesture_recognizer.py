"""Gesture state machine (gesture-engine spec, plan 2.2). Pure: landmarks + time in, decisions out. No hardware.

Postures (MediaPipe 21-point hand, normalized coordinates). Only the four long fingers decide the posture:
- move:   index extended, middle curled                    -> cursor follows landmark 8
- scroll: index + middle extended, ring + pinky curled     -> vertical motion scrolls (accumulated, dead-banded)
- pause (palm): all four extended                          -> cursor holds still
- pause (fist): none extended (3D, so a finger pointing at the camera is NOT curled); held FIST_HOLD_S with
          confidence >= FIST_MIN_CONF and the whole hand in frame -> `fist_hold` once per episode (disarms gestures)
- pinch:  thumb tip (4) to index tip (8) below pinch_on (fraction of hand size), released above pinch_off.
          The click fires on onset only, with a cooldown; the cursor is frozen during the pinch.
- activate (pointing): move posture held within POINT_RADIUS_PX for POINT_DWELL_MS with confidence >= 0.7.
  One episode keeps one event_id, refreshed every 500 ms for at most 3000 ms (plan 2.2).

Posture changes other than "pause -> move" and pinch need CONFIRM_FRAMES consecutive frames, so a single noisy frame
cannot turn cursor movement into scrolling (or freeze it).
"""

from __future__ import annotations

import math
import secrets
from dataclasses import dataclass, field

PINCH_ON, PINCH_OFF = 0.30, 0.45          # fraction of hand size (wrist 0 -> middle MCP 9); tunable
CLICK_DEBOUNCE_S = 0.4                    # tunable (click_cooldown_ms)
CLICK_MIN_CONF, POINT_MIN_CONF = 0.8, 0.7
POINT_DWELL_S, POINT_RADIUS_PX = 0.6, 40
POINT_REFRESH_S, POINT_EPISODE_MAX_S = 0.5, 3.0
SCROLL_GAIN, SCROLL_MAX = 40.0, 10        # notches per hand-height of motion; per-frame cap
SCROLL_DEADBAND = 0.003                   # normalized per-frame motion ignored as noise
FIST_HOLD_S = 1.5                         # a held fist disarms gesture control: deliberate, not incidental
FIST_MIN_CONF = 0.8
FIST_FRAME_MARGIN = 0.02
PINCH_MIN_REACH = 0.5                     # index tip to index knuckle, fraction of hand size
CONFIRM_FRAMES = 2


def _d(a, b) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _d3(a, b) -> float:
    """3D distance when MediaPipe's relative depth (z, roughly the same scale as x) is present, else 2D."""
    if len(a) > 2 and len(b) > 2:
        return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2)
    return _d(a, b)


def finger_extended(lm, tip: int, pip: int) -> bool:
    # 3D: a finger pointing AT the camera is short in the image but long in depth. With 2D only it counted as curled,
    # so pointing at the screen read as a fist and the held "fist" disarmed gesture control.
    return _d3(lm[tip], lm[0]) > _d3(lm[pip], lm[0]) * 1.12


def fully_in_frame(lm, margin: float = FIST_FRAME_MARGIN) -> bool:
    """Landmarks of a hand partly outside the image are extrapolated and often look curled."""
    return all(margin <= p[0] <= 1 - margin and margin <= p[1] <= 1 - margin for p in lm)


def classify(lm) -> str:
    idx, mid = finger_extended(lm, 8, 6), finger_extended(lm, 12, 10)
    ring, pinky = finger_extended(lm, 16, 14), finger_extended(lm, 20, 18)
    if idx and mid and ring and pinky:
        return "palm"
    if idx and mid and not ring and not pinky:
        return "scroll"
    if idx and not mid:
        return "move"
    if not (idx or mid or ring or pinky):
        return "fist"
    return "other"


@dataclass
class Decision:
    posture: str                      # "move" | "pinch" | "scroll" | "pause"
    pointer: tuple[float, float] | None = None   # normalized landmark-8 position (unmirrored)
    click: bool = False
    scroll: int = 0
    activate: dict | None = None      # {"event_id", "dwell_ms", "new": bool}
    hand: str = "none"                # "none" | "move" | "scroll" | "palm" | "fist" | "other" | "pinch"
    fist_hold: bool = False


@dataclass
class GestureRecognizer:
    pinch_on: float = PINCH_ON
    pinch_off: float = PINCH_OFF
    click_debounce_s: float = CLICK_DEBOUNCE_S
    scroll_gain: float = SCROLL_GAIN
    pinched: bool = False
    last_click: float = -10.0
    dwell_anchor: tuple[float, float] | None = None
    dwell_start: float | None = None
    episode_id: str | None = None
    episode_start: float = 0.0
    last_emit: float = -10.0
    scroll_y: float | None = None
    scroll_acc: float = 0.0
    stable: str = "pause"
    candidate: str | None = None
    candidate_n: int = 0
    fist_since: float | None = None
    fist_fired: bool = False
    history: list = field(default_factory=list)

    def configure(self, pinch_on: float | None = None, click_cooldown_s: float | None = None,
                  scroll_speed: float | None = None) -> None:
        if pinch_on is not None:
            self.pinch_on, self.pinch_off = pinch_on, pinch_on * 1.5
        if click_cooldown_s is not None:
            self.click_debounce_s = click_cooldown_s
        if scroll_speed is not None:
            self.scroll_gain = SCROLL_GAIN * scroll_speed

    def reset_pointing(self) -> None:
        self.dwell_anchor = self.dwell_start = self.episode_id = None

    def _confirm(self, raw: str) -> str:
        """Debounced posture: returns the posture to act on this frame."""
        if raw == self.stable:
            self.candidate, self.candidate_n = None, 0
            return raw
        if raw == "move" and self.stable == "pause":   # starting to point: no added latency
            self.stable, self.candidate, self.candidate_n = raw, None, 0
            return raw
        if raw == self.candidate:
            self.candidate_n += 1
        else:
            self.candidate, self.candidate_n = raw, 1
        if self.candidate_n >= CONFIRM_FRAMES:
            self.stable, self.candidate, self.candidate_n = raw, None, 0
        return self.stable

    def update(self, lm, conf: float, now: float, screen_xy: tuple[int, int] | None) -> Decision:
        """lm: 21 (x, y[, z]) tuples or None; screen_xy: mapped cursor position for dwell checks."""
        if not lm or conf < 0.5:
            self.pinched = False
            self.reset_pointing()
            self.scroll_y, self.scroll_acc = None, 0.0
            self.stable, self.candidate, self.candidate_n = "pause", None, 0
            self.fist_since, self.fist_fired = None, False
            return Decision("pause", hand="none")
        size = max(1e-6, _d(lm[0], lm[9]))
        pinch = _d(lm[4], lm[8]) / size
        raw = classify(lm)

        # pinch with hysteresis; click on onset only, with cooldown. Only meaningful with the index out.
        click = False
        # In a fist the thumb lies on the curled index, which looks like a pinch: require the index tip to stay away from
        # its own knuckle (landmark 5), as it does when the thumb meets a pointing finger.
        reach = _d(lm[8], lm[5]) / size
        if not self.pinched and pinch < self.pinch_on and reach >= PINCH_MIN_REACH and raw in ("move", "other", "fist"):
            self.pinched = True
            if now - self.last_click >= self.click_debounce_s and conf >= CLICK_MIN_CONF:
                click = True
                self.last_click = now
        elif self.pinched and pinch > self.pinch_off:
            self.pinched = False
        if self.pinched:
            self.reset_pointing()
            self.scroll_y, self.scroll_acc = None, 0.0
            self.stable, self.candidate, self.candidate_n = "move", None, 0   # release returns straight to moving
            return Decision("pinch", pointer=(lm[8][0], lm[8][1]), click=click, hand="pinch")

        posture = self._confirm({"palm": "pause", "fist": "pause", "other": "pause"}.get(raw, raw))

        # fist held -> one emergency-pause signal per fist episode
        fist_hold = False
        # Only a clear fist counts toward the disarm: confident detection and the whole hand inside the frame.
        if raw == "fist" and conf >= FIST_MIN_CONF and fully_in_frame(lm):
            if self.fist_since is None:
                self.fist_since = now
            elif not self.fist_fired and now - self.fist_since >= FIST_HOLD_S:
                self.fist_fired = fist_hold = True
        else:
            self.fist_since, self.fist_fired = None, False

        amount = 0
        if raw == "scroll":   # keep the reference fresh while the posture is being confirmed
            y = (lm[8][1] + lm[12][1]) / 2
            if self.scroll_y is not None and posture == "scroll":
                dy = self.scroll_y - y
                if abs(dy) >= SCROLL_DEADBAND:
                    self.scroll_acc += dy / size * (self.scroll_gain / 5)  # relative to hand size: distance-invariant
                whole = int(self.scroll_acc)
                if whole:
                    amount = max(-SCROLL_MAX, min(SCROLL_MAX, whole))
                    self.scroll_acc -= whole
            self.scroll_y = y
        else:
            self.scroll_y, self.scroll_acc = None, 0.0

        if posture == "scroll":
            self.reset_pointing()
            return Decision("scroll", scroll=amount, hand=raw, fist_hold=fist_hold)
        if posture != "move":   # a single unconfirmed frame of another posture keeps the cursor moving
            self.reset_pointing()
            return Decision("pause", hand=raw, fist_hold=fist_hold)

        act = self._dwell(now, conf, screen_xy)
        return Decision("move", pointer=(lm[8][0], lm[8][1]), activate=act, hand="move")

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
