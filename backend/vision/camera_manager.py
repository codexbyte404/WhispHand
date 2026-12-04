"""Camera loop: OpenCV capture -> MediaPipe HandLandmarker -> GestureRecognizer -> cursor + events (local mode only).

Privacy: frames and landmarks never leave this process; nothing is written to disk. Only `activate` and performed
`click` events are published to Fusion (EVT_GESTURE), with hand_landmarks=None. Cursor telemetry is throttled.
"""

from __future__ import annotations

import logging
import pathlib
import secrets
import threading
import time
from collections import deque

from backend.core import event_bus as eb
from backend.core.types import ModuleStatus
from backend.fusion.models import GestureEvent
from backend.vision.cursor_controller import CursorMapper
from backend.vision.gesture_recognizer import GestureRecognizer

log = logging.getLogger("whisphand.vision")
MODEL = pathlib.Path(__file__).parent / "models" / "hand_landmarker.task"
TELEMETRY_HZ = 15.0
# No hand for HAND_GRACE_S: run MediaPipe at SCAN_HZ instead of on every frame (palm detection is the costly part).
# A visible hand is always processed on every frame, so tracking is unchanged; acquisition waits <= 1/SCAN_HZ longer.
SCAN_HZ = 8.0
HAND_GRACE_S = 1.0
IDLE_TELEMETRY_S = 1.0     # with no hand, cursor telemetry is sent on change or once a second (was 15 Hz)


def should_infer(now: float, last_infer: float, last_hand: float) -> bool:
    """Every frame while a hand was seen in the last HAND_GRACE_S; otherwise at SCAN_HZ."""
    return now - last_hand <= HAND_GRACE_S or now - last_infer >= 1.0 / SCAN_HZ


def should_send_telemetry(now: float, last_sent: float, has_hand: bool, changed: bool) -> bool:
    if has_hand:
        return now - last_sent >= 1.0 / TELEMETRY_HZ
    return changed or now - last_sent >= IDLE_TELEMETRY_S


class HandTracker:
    def __init__(self) -> None:
        import mediapipe as mp
        from mediapipe.tasks.python import BaseOptions, vision

        self._mp = mp
        opts = vision.HandLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(MODEL)),
            running_mode=vision.RunningMode.VIDEO,
            num_hands=1,
            min_hand_detection_confidence=0.6,
            min_hand_presence_confidence=0.5,
            min_tracking_confidence=0.5,
        )
        self._lm = vision.HandLandmarker.create_from_options(opts)
        self._t0 = time.monotonic()
        self._last_ms = -1

    def process(self, bgr):
        import cv2

        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        image = self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=rgb)
        ms = int((time.monotonic() - self._t0) * 1000)
        ms = max(ms, self._last_ms + 1)
        self._last_ms = ms
        res = self._lm.detect_for_video(image, ms)
        if not res.hand_landmarks:
            return None, 0.0
        pts = [(p.x, p.y, p.z) for p in res.hand_landmarks[0]]
        score = res.handedness[0][0].score if res.handedness and res.handedness[0] else 0.0
        return pts, float(score)

    def close(self) -> None:
        self._lm.close()


PINCH_LOOKBACK_S = 0.15   # the click lands where the fingertip was just before the pinch closed
INFER_WIDTH = 480         # frames are downscaled before inference (landmarks are normalized, accuracy unchanged)


REOPEN_AFTER_S = 2.0      # reads failing this long (camera unplugged, taken by another app): reopen the device
STALL_S = 3.0             # no new frame this long: the camera status says so (and returns to ready when frames resume)
MAX_FRAME_ERRORS = 30     # consecutive per-frame failures before the loop gives up with a visible error


class LatestFrame:
    """Capture thread that keeps only the newest frame, so processing never works on a stale, buffered frame.
    If reads keep failing it reopens the camera through `reopen` (when given), instead of spinning silently."""

    def __init__(self, cap, reopen=None) -> None:
        self._cap, self._frame, self._seq = cap, None, 0
        self._reopen = reopen
        self._cond = threading.Condition()
        self._stop = False
        self.last_frame_at = time.monotonic()
        self.reopens = 0
        self._t = threading.Thread(target=self._run, name="whisphand-capture", daemon=True)
        self._t.start()

    @property
    def cap(self):
        return self._cap

    def _run(self) -> None:
        failing_since = None
        while not self._stop:
            ok, f = self._cap.read() if self._cap is not None else (False, None)
            if not ok:
                now = time.monotonic()
                failing_since = failing_since or now
                if self._reopen is not None and now - failing_since >= REOPEN_AFTER_S:
                    log.warning("camera delivers no frames: reopening it")
                    if self._cap is not None:
                        self._cap.release()
                    self._cap = self._reopen()
                    self.reopens += 1
                    failing_since = time.monotonic()
                time.sleep(0.01 if self._cap is not None else 0.5)
                continue
            failing_since = None
            with self._cond:
                self._frame, self._seq = f, self._seq + 1
                self.last_frame_at = time.monotonic()
                self._cond.notify()

    def get(self, last_seq: int, timeout: float = 0.5):
        with self._cond:
            self._cond.wait_for(lambda: self._seq != last_seq or self._stop, timeout)
            return self._frame, self._seq

    def close(self) -> None:
        self._stop = True
        self._t.join(timeout=2)


class CameraManager:
    def __init__(self, bus: eb.EventBus, mouse, is_armed, is_click_locked, is_desktop_busy, camera_index: int = 0,
                 tuning=None, on_fist_hold=None) -> None:
        self._bus, self._mouse = bus, mouse
        self._armed, self._locked, self._desktop = is_armed, is_click_locked, is_desktop_busy
        self._index = camera_index
        self._tuning = tuning or (lambda: {})
        self._on_fist = on_fist_hold
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.status = ModuleStatus(state="off")
        self.fps = 0.0
        self.infer_ms = 0.0
        self.last_cursor: tuple[int, int] | None = None
        self._trail: deque = deque(maxlen=30)   # (t, xy) of recent move frames, for the pinch lookback
        self._frozen: tuple[int, int] | None = None

    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.running():
            return
        self._stop.clear()
        self.status = ModuleStatus(state="starting")
        self._thread = threading.Thread(target=self._run, name="whisphand-camera", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)
        self._thread = None
        self.status = ModuleStatus(state="off")
        self._publish_status()

    def _publish_status(self) -> None:
        try:
            self._bus.publish_threadsafe(eb.EVT_MODULE_STATUS, {"module": "gesture", "status": self.status.model_dump()})
        except RuntimeError:
            pass

    def _open_capture(self):
        import cv2

        cap = cv2.VideoCapture(self._index, cv2.CAP_DSHOW)
        if not cap.isOpened():
            cap.release()
            return None
        # Ask the driver for a small buffer and 30 fps MJPG (cheap to decode); drivers may ignore either.
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        cap.set(cv2.CAP_PROP_FPS, 30)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        return cap

    def _set_status(self, state: str, detail: str | None = None) -> None:
        if (self.status.state, self.status.detail) != (state, detail):
            self.status = ModuleStatus(state=state, detail=detail)  # type: ignore[arg-type]
            self._publish_status()

    def _run(self) -> None:
        import cv2

        cap = self._open_capture()
        if cap is None:
            self.status = ModuleStatus(state="error", detail="camera_unavailable")
            self._publish_status()
            return
        try:
            tracker = HandTracker()
        except Exception:
            log.exception("hand tracker failed to load")
            cap.release()
            self.status = ModuleStatus(state="error", detail="model_unavailable")
            self._publish_status()
            return
        grab = LatestFrame(cap, reopen=self._open_capture)
        w, h = self._mouse.size()
        mapper, rec = CursorMapper(w, h), GestureRecognizer()
        self.status = ModuleStatus(state="ready")
        self._publish_status()
        frames, t_fps, t_tel, seq, infer_sum = 0, time.monotonic(), 0.0, 0, 0.0
        last_infer, last_hand, last_tel_key = 0.0, time.monotonic(), None   # full rate for the first second
        errors, seen_errors = 0, set()
        try:
            while not self._stop.is_set():
                frame, seq2 = grab.get(seq)
                if frame is None or seq2 == seq:
                    if time.monotonic() - grab.last_frame_at > STALL_S:
                        self._set_status("error", "no_frames")    # visible in the dashboard; cleared on recovery
                    continue
                if self.status.detail == "no_frames":
                    self._set_status("ready")
                seq = seq2
                if not should_infer(time.monotonic(), last_infer, last_hand):
                    continue                 # no hand recently: this frame is skipped (no resize, no inference)
                last_infer = time.monotonic()
                try:
                    lm, conf, xy, d, infer_s = self._frame_step(cv2, frame, tracker, mapper, rec)
                    errors = 0
                except Exception as exc:     # one bad frame must not end tracking silently
                    errors += 1
                    if type(exc).__name__ not in seen_errors:
                        seen_errors.add(type(exc).__name__)
                        log.exception("camera frame failed (%s); continuing", type(exc).__name__)
                    if errors >= MAX_FRAME_ERRORS:
                        raise
                    continue
                infer_sum += infer_s
                if lm is not None:
                    last_hand = time.monotonic()
                frames += 1
                mono = time.monotonic()
                if mono - t_fps >= 1.0:
                    self.fps, self.infer_ms = frames / (mono - t_fps), infer_sum / max(1, frames) * 1000
                    frames, t_fps, infer_sum = 0, mono, 0.0
                tel_key = (xy is not None, d.posture, d.hand, bool(self._armed()), bool(self._locked()))
                if should_send_telemetry(mono, t_tel, xy is not None, tel_key != last_tel_key):
                    t_tel, last_tel_key = mono, tel_key
                    self._bus.publish_threadsafe(eb.EVT_CURSOR_STATE, {
                        "x": xy[0] if xy else None, "y": xy[1] if xy else None, "state": d.posture, "hand": d.hand,
                        "armed": bool(self._armed()), "locked": bool(self._locked()), "fps": round(self.fps, 1),
                        "infer_ms": round(self.infer_ms)})
        except Exception:
            log.exception("camera loop failed")
            self.status = ModuleStatus(state="error", detail="loop_failed")
        finally:
            grab.close()
            if grab.cap is not None:
                grab.cap.release()  # the camera light goes off here
            tracker.close()
            self._publish_status()

    def _frame_step(self, cv2, frame, tracker, mapper, rec):
        """Inference, mapping, gesture decision and the resulting OS action for one frame.
        Returns (landmarks, confidence, cursor xy, decision, inference seconds)."""
        tu = self._tuning() or {}
        mapper.configure(tu.get("gesture_sensitivity"), tu.get("gesture_smoothing"))
        rec.configure(tu.get("pinch_threshold"),
                      (tu["click_cooldown_ms"] / 1000) if "click_cooldown_ms" in tu else None, tu.get("scroll_speed"))
        if frame.shape[1] > INFER_WIDTH:
            frame = cv2.resize(frame, (INFER_WIDTH, int(frame.shape[0] * INFER_WIDTH / frame.shape[1])),
                               interpolation=cv2.INTER_AREA)
        t0 = time.monotonic()
        lm, conf = tracker.process(frame)
        infer_s = time.monotonic() - t0
        now = time.time()
        xy = mapper.update(lm[8][0], lm[8][1], time.monotonic()) if lm else None
        if lm is None:
            mapper.reset()
        d = rec.update(lm, conf, now, xy)
        self._apply(d, xy, now)
        return lm, conf, xy, d, infer_s

    def _apply(self, d, xy, now: float) -> None:
        armed, busy = bool(self._armed()), bool(self._desktop())
        if xy is not None:
            self.last_cursor = xy
        if d.posture == "move" and xy is not None:
            self._trail.append((now, xy))
            self._frozen = None
            if armed and not busy:
                self._mouse.move(*xy)
        elif d.posture == "pinch":
            if self._frozen is None:   # freeze where the finger was just before the pinch closed
                past = [p for t, p in self._trail if t <= now - PINCH_LOOKBACK_S]
                self._frozen = past[-1] if past else (self._trail[0][1] if self._trail else xy)
        else:
            self._frozen = None
        target = self._frozen if d.posture == "pinch" else xy
        if d.click and target is not None:
            # a click is performed (and forwarded to Fusion) only when armed and not locked (plan 8.2, AT-14)
            if armed and not busy and not self._locked():
                self._mouse.move(*target)
                self._mouse.click(*target)
                self._emit("click", target, now, None, secrets.token_hex(16), 0.9)
        if d.scroll and armed and not busy:
            self._mouse.scroll(d.scroll)
        if d.activate and xy is not None:
            self._emit("activate", xy, now, d.activate["dwell_ms"], d.activate["event_id"], 0.9)
        if d.fist_hold and armed and self._on_fist is not None:
            self._on_fist()

    def _emit(self, kind: str, xy, now: float, dwell_ms, event_id: str, conf: float) -> None:
        ev = GestureEvent(event_id=event_id, type=kind, position=(int(xy[0]), int(xy[1])), confidence=conf,
                          timestamp=now, dwell_ms=dwell_ms, hand_landmarks=None, session_id=None)
        try:
            self._bus.publish_threadsafe(eb.EVT_GESTURE, {"event": ev})
        except RuntimeError:
            pass
