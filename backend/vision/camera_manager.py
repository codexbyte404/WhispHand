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

from backend.core import event_bus as eb
from backend.core.types import ModuleStatus
from backend.fusion.models import GestureEvent
from backend.vision.cursor_controller import CursorMapper
from backend.vision.gesture_recognizer import GestureRecognizer

log = logging.getLogger("whisphand.vision")
MODEL = pathlib.Path(__file__).parent / "models" / "hand_landmarker.task"
TELEMETRY_HZ = 15.0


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


class CameraManager:
    def __init__(self, bus: eb.EventBus, mouse, is_armed, is_click_locked, is_desktop_busy, camera_index: int = 0) -> None:
        self._bus, self._mouse = bus, mouse
        self._armed, self._locked, self._desktop = is_armed, is_click_locked, is_desktop_busy
        self._index = camera_index
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.status = ModuleStatus(state="off")
        self.fps = 0.0
        self.last_cursor: tuple[int, int] | None = None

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

    def _run(self) -> None:
        import cv2

        cap = cv2.VideoCapture(self._index, cv2.CAP_DSHOW)
        if not cap.isOpened():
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
        w, h = self._mouse.size()
        mapper, rec = CursorMapper(w, h), GestureRecognizer()
        self.status = ModuleStatus(state="ready")
        self._publish_status()
        frames, t_fps, t_tel = 0, time.monotonic(), 0.0
        try:
            while not self._stop.is_set():
                ok, frame = cap.read()
                if not ok:
                    time.sleep(0.02)
                    continue
                lm, conf = tracker.process(frame)
                now = time.time()
                xy = mapper.update(lm[8][0], lm[8][1]) if lm else None
                if lm is None:
                    mapper.reset()
                d = rec.update(lm, conf, now, xy)
                self._apply(d, xy, now)
                frames += 1
                mono = time.monotonic()
                if mono - t_fps >= 1.0:
                    self.fps, frames, t_fps = frames / (mono - t_fps), 0, mono
                if mono - t_tel >= 1.0 / TELEMETRY_HZ:
                    t_tel = mono
                    self._bus.publish_threadsafe(eb.EVT_CURSOR_STATE, {
                        "x": xy[0] if xy else None, "y": xy[1] if xy else None, "state": d.posture,
                        "armed": bool(self._armed()), "locked": bool(self._locked()), "fps": round(self.fps, 1)})
        except Exception:
            log.exception("camera loop failed")
            self.status = ModuleStatus(state="error", detail="loop_failed")
        finally:
            cap.release()
            tracker.close()
            self._publish_status()

    def _apply(self, d, xy, now: float) -> None:
        armed, busy = bool(self._armed()), bool(self._desktop())
        if xy is not None:
            self.last_cursor = xy
        if armed and not busy and d.posture in ("move", "pinch") and xy is not None:
            self._mouse.move(*xy)
        if d.click and xy is not None:
            # a click is performed (and forwarded to Fusion) only when armed and not locked (plan 8.2, AT-14)
            if armed and not busy and not self._locked():
                self._mouse.click(*xy)
                self._emit("click", xy, now, None, secrets.token_hex(16), 0.9)
        if d.scroll and armed and not busy:
            self._mouse.scroll(d.scroll)
        if d.activate and xy is not None:
            self._emit("activate", xy, now, d.activate["dwell_ms"], d.activate["event_id"], 0.9)

    def _emit(self, kind: str, xy, now: float, dwell_ms, event_id: str, conf: float) -> None:
        ev = GestureEvent(event_id=event_id, type=kind, position=(int(xy[0]), int(xy[1])), confidence=conf,
                          timestamp=now, dwell_ms=dwell_ms, hand_landmarks=None, session_id=None)
        try:
            self._bus.publish_threadsafe(eb.EVT_GESTURE, {"event": ev})
        except RuntimeError:
            pass
