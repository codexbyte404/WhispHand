"""Gesture arming soak test (local dev tool): the real local app with the real camera, gesture control ARMED, for N
seconds. The OS mouse is replaced by a recorder (your cursor is not moved). The microphone is off. Every 5 s it
samples: armed state as the dashboard sees it (GET /api/status), camera status, hand in view, fps, disarm reason.

    .\\.venv\\Scripts\\python.exe -m backend.devtools.gesture_soak 300
"""

from __future__ import annotations

import asyncio
import collections
import json
import os
import sys
import tempfile
import threading
import time
import urllib.request

_TMP = tempfile.mkdtemp(prefix="whisp_soak_")
os.environ["LOCALAPPDATA"] = _TMP
os.makedirs(os.path.join(_TMP, "WhispHand"))
with open(os.path.join(_TMP, "WhispHand", "settings.json"), "w", encoding="utf-8") as f:
    json.dump({"camera_enabled": True, "mic_enabled": False, "wake_word_enabled": False, "speech_mode": "local_only"}, f)

from backend.execution.coordinates import set_dpi_awareness  # noqa: E402

set_dpi_awareness()

import uvicorn  # noqa: E402

from backend.app_local import create_local_app  # noqa: E402
from backend.config import Settings  # noqa: E402
from backend.core import event_bus as eb  # noqa: E402

PORT = 8791
B = f"http://127.0.0.1:{PORT}"


class RecMouse:
    def __init__(self):
        self.calls = collections.Counter()

    def size(self):
        return (2880, 1920)

    def position(self):
        return (0, 0)

    def move(self, x, y):
        self.calls["move"] += 1

    def click(self, x, y):
        self.calls["click"] += 1

    def scroll(self, n):
        self.calls["scroll"] += 1


async def main(seconds: float) -> int:
    s = Settings(_env_file=None, whisphand_mode="local", tool_mode="simulated", input_path="fusion", port=PORT)
    app = create_local_app(s, start_hardware=True)
    parts = app.state.parts
    tel, acts = [], []
    parts["bus"].subscribe(eb.EVT_CURSOR_STATE, lambda p: tel.append((time.monotonic(), p)))
    parts["bus"].subscribe(eb.EVT_ACTIVITY, lambda p: acts.append(p.get("message")))
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning"))
    th = threading.Thread(target=srv.run, daemon=True)
    th.start()
    while not srv.started:
        time.sleep(0.1)
    for _ in range(150):
        cam = parts["camera"]()
        if cam is not None and cam.status.state in ("ready", "error"):
            break
        await asyncio.sleep(0.1)
    rec = RecMouse()
    cam._mouse = rec                                   # never touch the real cursor during the soak
    tok = parts["sessions"].issue_launch_token("dashboard")
    req = urllib.request.Request(B + "/api/session", json.dumps({"launch_token": tok}).encode(),
                                 {"Content-Type": "application/json", "Origin": B}, method="POST")
    with urllib.request.urlopen(req) as r:
        ck, csrf = r.headers["set-cookie"].split(";")[0], json.loads(r.read())["csrf_token"]
    hdr = {"Content-Type": "application/json", "Origin": B, "Cookie": ck, "X-WhispHand-CSRF": csrf}
    urllib.request.urlopen(urllib.request.Request(B + "/api/settings", json.dumps({"gesture_control_armed": True}).encode(), hdr, method="POST"))
    print(f"camera: {cam.status.state} | armed via the dashboard API | soak {seconds:.0f} s (show/hide your hand as you like)", flush=True)
    t0, samples, disarmed_at = time.monotonic(), [], None
    while time.monotonic() - t0 < seconds:
        await asyncio.sleep(5)
        st = json.loads(urllib.request.urlopen(urllib.request.Request(B + "/api/status", headers={"Cookie": ck, "Origin": B})).read())
        recent = [p for t, p in tel if t > time.monotonic() - 5]
        hand = sum(1 for p in recent if p.get("x") is not None)
        armed = st["settings"]["gesture_control_armed"]
        g = st["modules"]["gesture"]
        samples.append((round(time.monotonic() - t0), armed, g["state"], g.get("detail"), hand, len(recent)))
        if not armed and disarmed_at is None:
            disarmed_at = (round(time.monotonic() - t0), st.get("gesture_disarm"))
        if len(samples) % 6 == 0:
            print(f"  t={samples[-1][0]:4d}s armed={armed} camera={g['state']}{'(' + g['detail'] + ')' if g.get('detail') else ''} "
                  f"hand-in-view samples={hand}/{len(recent)} fps={cam.fps:.1f}", flush=True)
    armed_all = all(x[1] for x in samples)
    print(f"\nRESULT armed for the whole {seconds:.0f} s: {armed_all} | samples {len(samples)} | camera states "
          f"{sorted(set((x[2], x[3]) for x in samples))} | samples with a hand in view: {sum(1 for x in samples if x[4])}")
    print(f"       first disarm: {disarmed_at} | recorded mouse calls: {dict(rec.calls)} | activity: {acts[-5:]}")
    srv.should_exit = True
    th.join(timeout=10)
    return 0 if armed_all else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main(float(sys.argv[1]) if len(sys.argv) > 1 else 300)))
