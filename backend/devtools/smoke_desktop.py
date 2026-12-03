"""Desktop smoke test on the real machine: backend + real Electron ghost, wake via the dashboard channel, and a
screen-centre crop to prove the ghost appears (the crop is written to %TEMP% and should be deleted after viewing).

    .venv\\Scripts\\python -m backend.devtools.smoke_desktop
"""

from __future__ import annotations

import asyncio
import json
import os
import pathlib
import subprocess
import tempfile
import threading
import time
import urllib.request

from backend.execution.coordinates import set_dpi_awareness

set_dpi_awareness()

import uvicorn  # noqa: E402
import websockets  # noqa: E402

from backend.app_local import create_local_app  # noqa: E402
from backend.config import Settings  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[2]
PORT = 8799


def post(url, body, cookie=None, csrf=None):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{PORT}",
                                          **({"Cookie": cookie} if cookie else {}), **({"X-WhispHand-CSRF": csrf} if csrf else {})})
    with urllib.request.urlopen(req, timeout=5) as r:
        return r.headers.get("set-cookie"), json.loads(r.read() or b"{}")


def crop(name):
    from PIL import ImageGrab

    img = ImageGrab.grab()
    w, h = img.size
    box = (w // 2 - 160, h // 2 - 160, w // 2 + 160, h // 2 + 160)
    path = pathlib.Path(tempfile.gettempdir()) / f"whisp_{name}.png"
    img.crop(box).save(path)
    return str(path), img.size


async def main():
    s = Settings(_env_file=None, whisphand_mode="local", tool_mode="simulated", input_path="fusion", port=PORT)
    app = create_local_app(s, start_hardware=False)
    sessions = app.state.parts["sessions"]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning"))
    th = threading.Thread(target=server.run, daemon=True)
    th.start()
    for _ in range(50):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{PORT}/healthz", timeout=1)
            break
        except Exception:
            time.sleep(0.2)
    electron = ROOT / "overlay" / "node_modules" / "electron" / "dist" / "electron.exe"
    env = {**os.environ, "WHISPHAND_BASE_URL": f"http://127.0.0.1:{PORT}", "WHISPHAND_LAUNCH_TOKEN": sessions.issue_launch_token("overlay")}
    proc = subprocess.Popen([str(electron), str(ROOT / "overlay")], env=env)
    result = {}
    try:
        await asyncio.sleep(6)
        result["idle_crop"] = crop("idle")
        cookie, data = post(f"http://127.0.0.1:{PORT}/api/session", {"launch_token": sessions.issue_launch_token("dashboard")})
        sid = cookie.split(";")[0]
        async with websockets.connect(f"ws://127.0.0.1:{PORT}/ws/events", origin=f"http://127.0.0.1:{PORT}",
                                      additional_headers={"Cookie": sid}) as ws:
            await ws.send(json.dumps({"type": "hello", "payload": {"csrf_token": data["csrf_token"], "role": "dashboard"}}))
            await ws.send(json.dumps({"type": "control", "payload": {"action": "wake"}}))
            await asyncio.sleep(2.5)
            result["presence"] = app.state.parts["presence"].snapshot()
            result["wake_crop"] = crop("listening")
            await ws.send(json.dumps({"type": "control", "payload": {"action": "dismiss"}}))
            await asyncio.sleep(1.5)
            result["after_dismiss"] = app.state.parts["presence"].state
            result["dismiss_crop"] = crop("dismissed")
        result["overlay_sessions"] = sorted(x.role for x in sessions._sessions.values())
    finally:
        proc.terminate()
        server.should_exit = True
    print(json.dumps(result, indent=1, default=str))


if __name__ == "__main__":
    asyncio.run(main())
