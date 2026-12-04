"""Acoustic end-to-end voice check (local dev tool). Speakers -> real microphone -> on-device listener -> app.

Windows speech synthesis speaks test phrases out loud through the default speakers; the real LocalListener captures
them from the real microphone, inside the real local app (create_local_app). What is checked, per phrase: wake
detected (whisp_state listening), the transcript the listener produced, and what the app did with it.
Isolation: temporary settings dir (camera off), TOOL_MODE=simulated, the spoken-pointer mouse is a recorder (nothing
moves), real Gemini from .env for planned commands. Turn the speaker volume up; keep the room quiet.

    .\\.venv\\Scripts\\python.exe -m backend.devtools.voice_check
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

_REAL_MODEL = os.path.join(os.environ.get("LOCALAPPDATA", ""), "WhispHand", "models", "vosk-model-small-en-us-0.15")
os.environ.setdefault("WHISPHAND_VOSK_MODEL", _REAL_MODEL)
_TMP = tempfile.mkdtemp(prefix="whisp_voice_")
os.environ["LOCALAPPDATA"] = _TMP
os.makedirs(os.path.join(_TMP, "WhispHand"), exist_ok=True)
with open(os.path.join(_TMP, "WhispHand", "settings.json"), "w", encoding="utf-8") as f:
    json.dump({"camera_enabled": False, "mic_enabled": True, "wake_word_enabled": True, "speech_mode": "local_only",
               "consent": {"transcripts_to_llm": True, "email_content_to_llm": True}}, f)   # synthetic mailbox only

import uvicorn  # noqa: E402
import websockets  # noqa: E402

from backend.app_local import create_local_app  # noqa: E402
from backend.config import Settings  # noqa: E402

PORT = 8795
B = f"http://127.0.0.1:{PORT}"


class RecMouse:
    def __init__(self) -> None:
        self.calls: list = []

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
    s = Settings(whisphand_mode="local", tool_mode="simulated", input_path="fusion", port=PORT)
    app = create_local_app(s, start_hardware=True)
    parts = app.state.parts
    rec = RecMouse()
    parts["pointer_mouse"]["m"] = rec
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning"))
    threading.Thread(target=srv.run, daemon=True).start()
    while not srv.started:
        time.sleep(0.1)
    parts["local_settings"].values["gesture_control_armed"] = True   # recorder mouse only
    lst = parts["listener"]()
    print("listener running:", bool(lst and lst.running()), "| tool_mode:", s.tool_mode, "| model:", s.gemini_model)
    print("consent:", parts["consent"].state(None))
    if lst:
        lst.debug = lambda kind, text: print(f"  (vosk {kind}: {text!r})")   # test phrases only
    if not lst or not lst.running():
        return 2
    tok = parts["sessions"].issue_launch_token("dashboard")
    req = urllib.request.Request(B + "/api/session", json.dumps({"launch_token": tok}).encode(),
                                 {"Content-Type": "application/json", "Origin": B}, method="POST")
    with urllib.request.urlopen(req) as r:
        ck, csrf = r.headers["set-cookie"].split(";")[0], json.loads(r.read())["csrf_token"]
    msgs: list = []
    ws = await websockets.connect(f"ws://127.0.0.1:{PORT}/ws/events", origin=B, additional_headers={"Cookie": ck})
    await ws.send(json.dumps({"type": "hello", "payload": {"csrf_token": csrf, "role": "dashboard"}}))

    async def reader():
        async for raw in ws:
            msgs.append((time.monotonic(), json.loads(raw)))
    asyncio.get_running_loop().create_task(reader())
    await asyncio.sleep(1.0)

    async def scenario(name, phrases, wait=6.0):
        msgs.clear()
        rec.calls.clear()
        lv = []
        for p in phrases:
            t = threading.Thread(target=say, args=(p,))
            t.start()
            while t.is_alive():
                lv.append(lst.level)
                await asyncio.sleep(0.05)
            await asyncio.sleep(0.8)
        await asyncio.sleep(wait)
        states = [m["payload"].get("state") for _, m in msgs if m["type"] == "whisp_state"]
        heard = [m["payload"]["transcript"] for _, m in msgs if m["type"] == "voice_event" and m["payload"].get("is_final")]
        plans = [m["payload"]["plan"] for _, m in msgs if m["type"] == "task_update"]
        last = plans[-1] if plans else None
        acts = [m["payload"].get("message") for _, m in msgs if m["type"] == "activity"]
        print(f"\n[{name}] peak mic level {max(lv or [0]):.3f}")
        print("  ghost states:", states)
        print("  transcripts sent to the app:", heard)
        if last:
            print("  task:", last["status"], [(st["action"][:40], st["status"]) for st in last["steps"]],
                  (last.get("error") or {}).get("code"), "| goal:", (last.get("goal") or "")[:60])
        if acts:
            print("  activity:", acts)
        if rec.calls:
            print("  pointer (recorded, not performed):", rec.calls)
        return states, heard, last

    await scenario("wake then command", ["Hey Whisp.", "search for weather in Pune."], wait=12)
    await scenario("wake + command in one phrase", ["Hey Whisp, open Chrome."], wait=10)

    async def paused(gap):
        msgs.clear()
        say("Hey Whisp.")
        await asyncio.sleep(gap)
        say("open Gmail.")
        await asyncio.sleep(8)
        heard = [m["payload"]["transcript"] for _, m in msgs if m["type"] == "voice_event" and m["payload"].get("is_final")]
        print(f"\n[wake, {gap:.0f} s pause, then command] transcripts sent: {heard} | drops so far: {parts['gateway'].dropped}")
    await paused(4.0)
    await scenario("spoken pointer control", ["Hey Whisp, scroll down."], wait=3)

    # multimodal: a pointing gesture at mock email row 0 (simulated tools use synthetic row positions), then speech
    from backend.core import event_bus as eb
    from backend.fusion.models import GestureEvent

    async def point_then_speak():
        await asyncio.sleep(1.2)   # while "Hey Whisp" is being spoken
        ev = GestureEvent(event_id=os.urandom(16).hex(), type="activate", position=(400, 152), confidence=0.9,
                          timestamp=time.time(), dwell_ms=650, hand_landmarks=None, session_id=None)
        await parts["bus"].publish(eb.EVT_GESTURE, {"event": ev})
    print("consent before multimodal:", parts["consent"].state(None))
    asyncio.get_running_loop().create_task(point_then_speak())
    _, _, last = await scenario("point at an email + 'reply to this'", ["Hey Whisp, reply to this."], wait=14)
    pend = parts["registry"].pending_for_session(None)
    if pend:
        f = pend[0]["preview"]["fields"]
        print("  approval preview: to", f.get("to"), "| subject", f.get("subject"), "| body chars", len(f.get("body", "")))
        await parts["voice_control"]("cancel_task")     # reject path; nothing is created
        await asyncio.sleep(1.0)
        print("  after 'cancel': pending =", len(parts["registry"].pending_for_session(None)))
    await scenario("not addressed to Whisp (must be ignored)", ["search for cats."], wait=4)
    print("\nlistener stats:", lst.stats)
    print("gateway drops (no_wake_session = command lost to wake-session expiry):", parts["gateway"].dropped or "none")
    srv.should_exit = True
    await asyncio.sleep(1.5)
    print("listener stopped on shutdown:", not lst.running(), "| voice module:", parts["status"]() if "status" in parts else "")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
