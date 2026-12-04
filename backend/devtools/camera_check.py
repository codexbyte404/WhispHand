"""Real-camera dry run of the gesture loop (local dev tool).

Runs CameraManager with the real camera and MediaPipe for N seconds, but with a recording mouse: the system
pointer is never moved and nothing is clicked. Nothing is written to disk. Prints frame rate, hand-detection
ratio, postures, the mapped cursor range and the gesture events that would reach Fusion.

    .\\.venv\\Scripts\\python.exe -m backend.devtools.camera_check 15 [--real-move]
"""

from __future__ import annotations

import collections
import sys
import time

from backend.core import event_bus as eb
from backend.vision.camera_manager import CameraManager


class RecordingMouse:
    def __init__(self) -> None:
        import pyautogui

        self._size = pyautogui.size()  # physical pixels when the process is DPI aware
        self.moves = 0
        self.clicks = 0
        self.scrolls = 0

    def size(self):
        return self._size

    def move(self, x, y):
        self.moves += 1

    def click(self, x, y):
        self.clicks += 1

    def scroll(self, n):
        self.scrolls += 1


class MoveOnlyMouse(RecordingMouse):
    """--real-move: the real OS pointer follows the hand through the app's PyAutoGuiMouse. Clicks and scrolls
    are still only recorded, never performed. Each move is checked against the OS cursor (GetCursorPos)."""

    def __init__(self) -> None:
        super().__init__()
        from backend.vision.cursor_controller import PyAutoGuiMouse

        self._real = PyAutoGuiMouse()
        self.matched = 0

    def move(self, x, y):
        import ctypes
        import ctypes.wintypes

        super().move(x, y)
        self._real.move(x, y)
        pt = ctypes.wintypes.POINT()
        ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
        if abs(pt.x - x) <= 1 and abs(pt.y - y) <= 1:
            self.matched += 1


class RecordingBus:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []

    def publish_threadsafe(self, topic, payload):
        self.events.append((topic, payload))


def main(seconds: float) -> int:
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # per-monitor DPI aware, as the launcher does
    except Exception:
        pass
    real = "--real-move" in sys.argv
    bus, mouse = RecordingBus(), (MoveOnlyMouse() if real else RecordingMouse())
    cam = CameraManager(bus, mouse, is_armed=lambda: True, is_click_locked=lambda: False, is_desktop_busy=lambda: False)
    print(f"screen (physical) {mouse.size()}; running {seconds:.0f} s; show a hand: point, hold still, pinch")
    cam.start()
    time.sleep(seconds)
    cam.stop()
    tel = [p for t, p in bus.events if t == eb.EVT_CURSOR_STATE]
    gestures = [p["event"] for t, p in bus.events if t == eb.EVT_GESTURE]
    status = [p["status"]["state"] for t, p in bus.events if t == eb.EVT_MODULE_STATUS]
    with_hand = [p for p in tel if p["x"] is not None]
    postures = collections.Counter(p["state"] for p in tel)
    fps = [p["fps"] for p in tel if p["fps"]]
    print("module status sequence:", status)
    inf = [p.get("infer_ms") for p in tel if p.get("infer_ms")]
    print(f"telemetry samples {len(tel)}, with hand {len(with_hand)}, last fps {fps[-1] if fps else 0}, "
          f"hand-tracking inference {inf[-1] if inf else '?'} ms/frame")
    print("hand postures seen:", dict(collections.Counter(p.get("hand") for p in tel)))
    print("postures:", dict(postures))
    if with_hand:
        xs, ys = [p["x"] for p in with_hand], [p["y"] for p in with_hand]
        print(f"cursor x {min(xs)}..{max(xs)}  y {min(ys)}..{max(ys)}")
    if real:
        print(f"REAL pointer moves: {mouse.moves}, OS cursor matched the commanded pixel: {mouse.matched}")
        print(f"clicks/scrolls recorded only (NOT performed): click {mouse.clicks}, scroll {mouse.scrolls}")
    else:
        print(f"mouse calls (recorded, not performed): move {mouse.moves}, click {mouse.clicks}, scroll {mouse.scrolls}")
    for g in gestures:
        print(f"gesture event: {g.type} at {g.position} dwell_ms={g.dwell_ms} landmarks={'none' if g.hand_landmarks is None else 'PRESENT'}")
    return 0 if "ready" in status else 1


if __name__ == "__main__":
    note = ("NOTE: this is a camera TEST tool, not the WhispHand app: it opens no window and exits when done.\n"
            "      To start WhispHand:  .\\.venv\\Scripts\\python.exe -m backend.launcher")
    print(note + "\n", flush=True)
    nums = [a for a in sys.argv[1:] if not a.startswith("--")]
    code = main(float(nums[0]) if nums else 15)
    print("\n" + note)
    sys.exit(code)
