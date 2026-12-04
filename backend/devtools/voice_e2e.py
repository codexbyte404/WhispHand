"""Spoken-command end-to-end check in LIVE tool mode (local dev tool). Speakers -> real microphone -> on-device
listener -> VoiceGateway -> pointer control or Fusion -> orchestrator -> real tools.

Plays five phrases with Windows speech synthesis and checks the outcome of each: transcript routed, task state as the
dashboard receives it, a real WhispHand Chrome window (Windows process + window check), recorded pointer actions,
emergency stop engaged. The pointer mouse is a recorder (nothing on screen scrolls). Temporary settings and a temporary
WhispHand Chrome profile; camera off. Turn the speaker volume up and keep the room quiet.

    .\\.venv\\Scripts\\python.exe -m backend.devtools.voice_e2e
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

_REAL = os.path.join(os.environ.get("LOCALAPPDATA", ""), "WhispHand", "models", "vosk-model-small-en-us-0.15")
os.environ.setdefault("WHISPHAND_VOSK_MODEL", _REAL)
_TMP = tempfile.mkdtemp(prefix="whisp_ve2e_")
os.environ["LOCALAPPDATA"] = _TMP
os.makedirs(os.path.join(_TMP, "WhispHand"))
with open(os.path.join(_TMP, "WhispHand", "settings.json"), "w", encoding="utf-8") as f:
    json.dump({"camera_enabled": False, "mic_enabled": True, "wake_word_enabled": True, "speech_mode": "local_only",
               "consent": {"transcripts_to_llm": True}}, f)

from backend.execution.coordinates import set_dpi_awareness  # noqa: E402

set_dpi_awareness()

import uvicorn  # noqa: E402
import websockets  # noqa: E402

from backend.app_local import create_local_app  # noqa: E402
from backend.config import Settings  # noqa: E402
from backend.devtools.exec_check import whisphand_chrome_windows  # noqa: E402

PORT = 8790
B = f"http://127.0.0.1:{PORT}"


class RecMouse:
    def __init__(self):
        self.calls = []

    def size(self):
        return (2880, 1920)

    def position(self):
        return (100, 100)

    def move(self, x, y):
        self.calls.append(("move", x, y))

    def click(self, x, y):
        self.calls.append(("click", x, y))

    def scroll(self, n):
        self.calls.append(("scroll", n))


def say(text: str) -> None:
    ps = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
          f"$s.Rate = -1; $s.Volume = 100; $s.Speak('{text}')")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=False)


async def main() -> int:
    s = Settings(whisphand_mode="local", tool_mode="live", input_path="fusion", port=PORT)   # real Gemini key from .env
    app = create_local_app(s, start_hardware=True)
    parts = app.state.parts
    rec = RecMouse()
    parts["pointer_mouse"]["m"] = rec
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning"))
    th = threading.Thread(target=srv.run, daemon=True)
    th.start()
    while not srv.started:
        time.sleep(0.1)
    parts["local_settings"].values["gesture_control_armed"] = True      # spoken pointer commands need it (recorder mouse)
    lst = parts["listener"]()
    for _ in range(100):
        if lst and lst.state in ("ready", "error"):
            break
        await asyncio.sleep(0.1)
    tok = parts["sessions"].issue_launch_token("dashboard")
    req = urllib.request.Request(B + "/api/session", json.dumps({"launch_token": tok}).encode(),
                                 {"Content-Type": "application/json", "Origin": B}, method="POST")
    with urllib.request.urlopen(req) as r:
        ck, csrf = r.headers["set-cookie"].split(";")[0], json.loads(r.read())["csrf_token"]
    hdr = {"Content-Type": "application/json", "Origin": B, "Cookie": ck, "X-WhispHand-CSRF": csrf}
    msgs: list = []
    ws = await websockets.connect(f"ws://127.0.0.1:{PORT}/ws/events", origin=B, additional_headers={"Cookie": ck})
    await ws.send(json.dumps({"type": "hello", "payload": {"csrf_token": csrf, "role": "dashboard"}}))

    async def reader():
        try:
            async for raw in ws:
                msgs.append(json.loads(raw))
        except Exception:
            pass
    asyncio.get_running_loop().create_task(reader())
    print(f"tool mode: {s.tool_mode} | model: {s.gemini_model} | listener: {lst and lst.state} | "
          f"WhispHand Chrome windows: {whisphand_chrome_windows()}", flush=True)
    results = {}

    async def scenario(name, phrases, wait, gap=0.8):
        msgs.clear()
        rec.calls.clear()
        for p in phrases:
            await asyncio.get_running_loop().run_in_executor(None, say, p)
            await asyncio.sleep(gap)
        await asyncio.sleep(wait)
        heard = [m["payload"]["transcript"] for m in msgs if m["type"] == "voice_event" and m["payload"].get("is_final")]
        plans = [m["payload"]["plan"] for m in msgs if m["type"] == "task_update"]
        last = plans[-1] if plans else None
        acts = [m["payload"].get("message") for m in msgs if m["type"] == "activity"]
        states = [m["payload"].get("state") for m in msgs if m["type"] == "whisp_state"]
        line = {"heard": heard, "ghost": states, "activity": acts[-4:], "pointer": rec.calls[:3]}
        if last:
            st = last["steps"][0] if last["steps"] else {}
            line["task"] = f"{last['status']} | {last.get('goal')} | step {st.get('status')} " \
                           f"{(st.get('result') or {}).get('data') or ((st.get('result') or {}).get('error') or {}).get('message') or ''}"
        line["chrome_windows"] = whisphand_chrome_windows()
        results[name] = (line, last)
        print(f"\n[{name}]")
        for k, v in line.items():
            print(f"   {k}: {v}")
        return line, last

    _, last = await scenario("1. 'Hey Whisp, open Chrome.'", ["Hey Whisp, open Chrome."], wait=10)
    await parts["browser"].close()                         # close it again so test 2 must open a fresh window
    await asyncio.sleep(1.5)
    print("   (closed the WhispHand Chrome window for test 2):", whisphand_chrome_windows())
    await scenario("2. 'Hey Whisp' ... pause ... 'open Chrome.'", ["Hey Whisp.", "open Chrome."], wait=10, gap=1.5)
    await parts["browser"].close()
    await scenario("3. 'Hey Whisp, scroll down.'", ["Hey Whisp, scroll down."], wait=3)
    await scenario("4. 'Hey Whisp, cancel.'", ["Hey Whisp, cancel."], wait=3)
    await scenario("5. 'Emergency stop.' (idle, no wake word)", ["Emergency stop."], wait=3)
    es = parts["estop"].engaged
    print(f"   emergency stop engaged: {es} | gesture control armed: {parts['local_settings'].get('gesture_control_armed')} "
          f"| disarm reason: {parts['tm'] and json.loads(urllib.request.urlopen(urllib.request.Request(B + '/api/status', headers={'Cookie': ck, 'Origin': B})).read())['gesture_disarm']['reason']}")
    r = urllib.request.urlopen(urllib.request.Request(B + "/api/estop/reset", b"{}", hdr, method="POST"))
    print(f"   reset from the dashboard: http {r.status} | engaged now: {parts['estop'].engaged}")
    print("\nlistener stats:", lst.stats, "| gateway drops:", parts["gateway"].dropped or "none")
    await ws.close()
    srv.should_exit = True
    th.join(timeout=15)
    print("after shutdown: WhispHand Chrome windows", whisphand_chrome_windows(), "| listener running:", lst.running())
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
