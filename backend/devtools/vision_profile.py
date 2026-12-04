"""Gesture pipeline profiler (local dev tool). Measures, does not change anything; the mouse is never touched.

1. Camera: the settings the driver actually accepted, and the rate the capture thread really receives frames.
2. Per-stage timings over the real classes (LatestFrame, HandTracker, CursorMapper), with and without a hand:
   wait for a new frame, frame age when processing starts, downscale, MediaPipe (incl. colour conversion), mapping.
3. One Euro smoothing lag, computed offline at the measured frame rate for each smoothing setting:
   time to reach 90% of a sudden jump, and how far the cursor trails a hand moving at a steady speed.

    .\\.venv\\Scripts\\python.exe -m backend.devtools.vision_profile 15
"""

from __future__ import annotations

import statistics
import sys
import threading
import time

from backend.vision.camera_manager import INFER_WIDTH, HandTracker, LatestFrame
from backend.vision.cursor_controller import CursorMapper


class TimedFrames(LatestFrame):
    """LatestFrame plus the arrival time of each frame (same logic as the real _run)."""

    def __init__(self, cap) -> None:
        self.arrivals: list[float] = []
        self.stamp = 0.0
        super().__init__(cap)

    def _run(self) -> None:
        while not self._stop:
            ok, f = self._cap.read()
            if not ok:
                time.sleep(0.01)
                continue
            now = time.perf_counter()
            with self._cond:
                self._frame, self._seq, self.stamp = f, self._seq + 1, now
                self.arrivals.append(now)
                self._cond.notify()


def pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(p / 100 * len(xs)))] if xs else float("nan")


def row(name, xs):
    if not xs:
        return f"  {name:34} (no samples)"
    return f"  {name:34} median {statistics.median(xs):6.1f} ms   p90 {pct(xs, 90):6.1f} ms   max {max(xs):6.1f} ms   n={len(xs)}"


def camera_and_stages(seconds: float) -> float:
    import cv2

    cap = cv2.VideoCapture(0, cv2.CAP_DSHOW)
    if not cap.isOpened():
        print("camera unavailable")
        return 0.0
    req = {"FOURCC": "MJPG", "WIDTH": 640, "HEIGHT": 480, "FPS": 30, "BUFFERSIZE": 1}
    cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))   # same requests as CameraManager._run
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
    cap.set(cv2.CAP_PROP_FPS, 30)
    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    fcc = int(cap.get(cv2.CAP_PROP_FOURCC))
    got = {"FOURCC": "".join(chr((fcc >> 8 * i) & 0xFF) for i in range(4)) if fcc else "?",
           "WIDTH": int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), "HEIGHT": int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)),
           "FPS": cap.get(cv2.CAP_PROP_FPS), "BUFFERSIZE": cap.get(cv2.CAP_PROP_BUFFERSIZE)}
    print("1. Camera settings  requested:", req)
    print("                    reported :", got, "(drivers may report a value without honouring it)")
    t0 = time.perf_counter()
    tracker = HandTracker()
    print(f"   hand model load {1000 * (time.perf_counter() - t0):.0f} ms (once, at camera start)")
    grab = TimedFrames(cap)
    mapper = CursorMapper(2880, 1920)
    waits, ages, resize, infer_h, infer_n, mapping, bright = [], [], [], [], [], [], []
    print("   auto exposure:", cap.get(cv2.CAP_PROP_AUTO_EXPOSURE), "| exposure:", cap.get(cv2.CAP_PROP_EXPOSURE))
    seq, end, processed = 0, time.perf_counter() + seconds, 0
    print(f"   profiling {seconds:.0f} s: keep a pointing hand in view for part of it, and no hand for part")
    while time.perf_counter() < end:
        tw = time.perf_counter()
        frame, seq2 = grab.get(seq)
        if frame is None or seq2 == seq:
            continue
        t1 = time.perf_counter()
        bright.append(float(frame.mean()))
        waits.append(1000 * (t1 - tw))
        ages.append(1000 * (t1 - grab.stamp))
        seq = seq2
        if frame.shape[1] > INFER_WIDTH:
            frame = cv2.resize(frame, (INFER_WIDTH, int(frame.shape[0] * INFER_WIDTH / frame.shape[1])), interpolation=cv2.INTER_AREA)
        t2 = time.perf_counter()
        resize.append(1000 * (t2 - t1))
        lm, _ = tracker.process(frame)
        t3 = time.perf_counter()
        (infer_h if lm else infer_n).append(1000 * (t3 - t2))
        if lm:
            mapper.update(lm[8][0], lm[8][1], t3)
            mapping.append(1000 * (time.perf_counter() - t3))
        processed += 1
    grab.close()
    cap.release()
    tracker.close()
    arr = grab.arrivals
    gaps = [1000 * (b - a) for a, b in zip(arr, arr[1:])]
    cam_fps = (len(arr) - 1) / (arr[-1] - arr[0]) if len(arr) > 1 else 0.0
    print(f"\n   camera delivered {cam_fps:.1f} fps (frame interval median {statistics.median(gaps):.1f} ms, p90 {pct(gaps, 90):.1f} ms)")
    print(f"   pipeline processed {processed / seconds:.1f} fps; frames skipped as stale: {max(0, len(arr) - processed)}")
    if bright:
        print(f"   frame brightness (0-255) median {statistics.median(bright):.0f}  (below ~60 many webcams lower their frame rate)")
    print("\n2. Per-frame stage timings")
    print(row("wait for a new frame", waits))
    print(row("frame age when processing starts", ages))
    print(row(f"downscale to {INFER_WIDTH} px", resize))
    print(row("MediaPipe, hand in view", infer_h))
    print(row("MediaPipe, no hand", infer_n))
    print(row("cursor mapping + One Euro", mapping))
    return cam_fps


def filter_lag(fps: float) -> None:
    if fps < 10:
        print(f"\n   (measured {fps:.1f} fps is not a usable rate; the filter table below assumes 30 fps)")
        fps = 30.0
    dt = 1.0 / fps
    print(f"\n3. One Euro smoothing lag at {1 / dt:.0f} fps (screen 2880 px wide, sensitivity 1.6)")
    print("   smoothing | 90% of a 500 px jump | trail at slow hand (0.2 screen/s) | trail at fast hand (1 screen/s)")
    for sm in (0.0, 0.25, 0.5, 0.75, 1.0):
        res = []
        for _ in [0]:
            m = CursorMapper(2880, 1920, smoothing=sm)
            nx0 = 0.5
            t = 0.0
            for _i in range(30):                      # settle at the start position
                m.update(nx0, 0.5, t)
                t += dt
            x0 = m.update(nx0, 0.5, t)[0]
            jump_nx = nx0 - 500 / 2880 / m.sensitivity   # mirrored: smaller nx = further right
            target = m.raw(jump_nx, 0.5)[0]
            frames = 0
            while True:
                t += dt
                frames += 1
                x = m.update(jump_nx, 0.5, t)[0]
                if abs(x - target) <= 0.1 * abs(target - x0) or frames > 200:
                    break
            res.append(frames * dt * 1000)
        trails = []
        for speed in (0.2, 1.0):                      # screen widths per second
            m = CursorMapper(2880, 1920, smoothing=sm)
            t, nx, lag = 0.0, 0.8, []
            dnx = speed / m.sensitivity * dt
            for i in range(int(0.6 / dt)):
                t += dt
                nx -= dnx
                x = m.update(nx, 0.5, t)[0]
                if i > int(0.3 / dt):
                    lag.append(abs(m.raw(nx, 0.5)[0] - x))
            trails.append(statistics.median(lag))
        print(f"   {sm:9.2f} | {res[0]:8.0f} ms             | {trails[0]:8.0f} px                        | {trails[1]:8.0f} px")


NOT_THE_APP = ("NOTE: this is a camera PROFILING tool, not the WhispHand app: it opens no window and exits when done.\n"
               "      To start WhispHand:  .\\.venv\\Scripts\\python.exe -m backend.launcher")


def main() -> int:
    print(NOT_THE_APP + "\n", flush=True)
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 15
    fps = camera_and_stages(seconds)
    filter_lag(fps)
    print("\n" + NOT_THE_APP)
    return 0


if __name__ == "__main__":
    sys.exit(main())
