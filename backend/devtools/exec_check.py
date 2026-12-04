"""Live execution check (local dev tool): does open_application really open the app, and does the UI state match?

Runs the real local app with TOOL_MODE=live (real handlers, real WhispHand Chrome profile via Playwright) on port 8792,
sends typed commands over the real REST + WebSocket path, and checks Windows itself for a Chrome process using the
WhispHand profile with a visible window. Planning uses a scripted Gemini response (no network), so a Google outage
cannot hide or fake an execution result. Nothing is sent; no email is touched.

    .\\.venv\\Scripts\\python.exe -m backend.devtools.exec_check
"""

from __future__ import annotations

import asyncio
import ctypes
import ctypes.wintypes as wt
import json
import subprocess
import sys
import threading
import time
import urllib.request

from backend.execution.coordinates import set_dpi_awareness

set_dpi_awareness()

import uvicorn  # noqa: E402
import websockets  # noqa: E402

from backend.app_local import create_local_app  # noqa: E402
from backend.config import Settings  # noqa: E402

PORT = 8792
B = f"http://127.0.0.1:{PORT}"
PLANS = {
    "open chrome": {"intent": "open_app", "goal": "Open Chrome", "steps": [{"action": "Open Chrome", "tool": "open_application", "name": "chrome"}]},
    "open gmail": {"intent": "open_app", "goal": "Open Gmail", "steps": [{"action": "Open Gmail", "tool": "open_application", "name": "gmail"}]},
    "open notepad": {"intent": "open_app", "goal": "Open Notepad", "steps": [{"action": "Open Notepad", "tool": "open_application", "name": "notepad"}]},
}


async def scripted(system, user, model, timeout):
    for text, plan in PLANS.items():
        if text in user.lower():
            return json.dumps({**plan, "clarification": None})
    return json.dumps({"intent": "unknown", "goal": "", "steps": [], "clarification": "?"})


def whisphand_chrome_windows() -> list[str]:
    """Visible top-level windows of chrome.exe processes started with the WhispHand profile."""
    out = subprocess.run(["powershell", "-NoProfile", "-Command",
                          "Get-CimInstance Win32_Process -Filter \"Name='chrome.exe'\" | Where-Object { $_.CommandLine -match "
                          "'WhispHand\\\\chrome-profile' } | ForEach-Object { $_.ProcessId }"], capture_output=True, text=True).stdout
    pids = {int(x) for x in out.split() if x.strip().isdigit()}
    titles: list[str] = []
    u = ctypes.windll.user32

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(h, _):
        pid = wt.DWORD()
        u.GetWindowThreadProcessId(h, ctypes.byref(pid))
        if pid.value in pids and u.IsWindowVisible(h):
            buf = ctypes.create_unicode_buffer(256)
            u.GetWindowTextW(h, buf, 256)
            if buf.value:
                titles.append(buf.value)
        return True
    u.EnumWindows(cb, 0)
    return titles


async def main() -> int:
    s = Settings(whisphand_mode="local", tool_mode="live", input_path="fusion", port=PORT,
                 gemini_api_key="scripted", gemini_model="scripted")
    app = create_local_app(s, transport=scripted, start_hardware=False)
    parts = app.state.parts
    parts["consent"].set("transcripts_to_llm", True, None)   # in memory only for this run
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning"))
    th = threading.Thread(target=srv.run, daemon=True)
    th.start()
    while not srv.started:
        time.sleep(0.1)
    tok = parts["sessions"].issue_launch_token("dashboard")
    req = urllib.request.Request(B + "/api/session", json.dumps({"launch_token": tok}).encode(),
                                 {"Content-Type": "application/json", "Origin": B}, method="POST")
    with urllib.request.urlopen(req) as r:
        ck, csrf = r.headers["set-cookie"].split(";")[0], json.loads(r.read())["csrf_token"]
    ws = await websockets.connect(f"ws://127.0.0.1:{PORT}/ws/events", origin=B, additional_headers={"Cookie": ck})
    await ws.send(json.dumps({"type": "hello", "payload": {"csrf_token": csrf, "role": "dashboard"}}))
    print("tool mode:", s.tool_mode, "| WhispHand Chrome windows before:", whisphand_chrome_windows())
    rc = 0
    for text in ("open chrome", "open notepad", "open gmail"):
        body = json.dumps({"text": text}).encode()
        r = urllib.request.urlopen(urllib.request.Request(B + "/api/task", body, {"Content-Type": "application/json", "Origin": B,
                                                                                  "Cookie": ck, "X-WhispHand-CSRF": csrf}, method="POST"))
        assert r.status == 202
        states, final = [], None
        t0 = time.monotonic()
        while time.monotonic() - t0 < 60:
            m = json.loads(await asyncio.wait_for(ws.recv(), 60))
            if m["type"] == "task_update":
                pl = m["payload"]["plan"]
                states.append(pl["status"] + ":" + ",".join(st["status"] for st in pl["steps"]))
                if pl["status"] in ("completed", "failed", "cancelled"):
                    final = pl
                    break
        await asyncio.sleep(1.5)
        wins = whisphand_chrome_windows()
        st0 = (final or {}).get("steps") or [{}]
        res = (st0[0].get("result") or {})
        print(f"\n[{text}] UI states seen: {states}")
        print(f"   final: {final and final['status']} | step result: {res.get('status')} data={res.get('data')} "
              f"error={(res.get('error') or (final or {}).get('error') or {}).get('message')}")
        print(f"   Windows: WhispHand Chrome windows now: {wins}")
        if text == "open chrome" and not (final and final["status"] == "completed" and wins):
            rc = 1
    await ws.close()
    await parts["browser"].close()
    srv.should_exit = True
    th.join(timeout=10)
    print("\nWhispHand Chrome windows after shutdown:", whisphand_chrome_windows())
    return rc


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
