"""End-to-end pipeline check over real sockets (local dev tool).

Runs the real local app (create_local_app) under uvicorn on 127.0.0.1:8798 and drives it exactly as the control
panel and the ghost do: launch-token sessions, WebSocket hello, voice_status, wake, final voice_event, a gesture
event published from a worker thread (as the camera loop does), approval over REST, emergency stop.

Substitutions (stated in the output): Gemini is a scripted transport (no key needed), tools are simulated (no real
Gmail, nothing on the desktop), no camera or microphone. Settings go to a temporary LOCALAPPDATA, so the real
settings.json is untouched. Nothing is sent anywhere.

    .\\.venv\\Scripts\\python.exe -m backend.devtools.pipeline_check
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

_TMP = tempfile.mkdtemp(prefix="whisp_pipe_")
os.environ["LOCALAPPDATA"] = _TMP  # before any WhispHand import: settings.json goes here

import uvicorn  # noqa: E402
import websockets  # noqa: E402

from backend.app_local import create_local_app  # noqa: E402
from backend.config import Settings  # noqa: E402
from backend.core import event_bus as eb  # noqa: E402
from backend.fusion.models import GestureEvent  # noqa: E402

PORT = 8798
BASE = f"http://127.0.0.1:{PORT}"
CALLS: list[str] = []


async def scripted_gemini(system: str, user: str, model, timeout: float) -> str:
    CALLS.append(model.__name__)
    if model.__name__ == "LlmInterpretation":
        return json.dumps({"intent": "compose_email", "goal": "Draft an email to the professor", "clarification": None,
                           "steps": [{"action": "Create the draft", "tool": "create_email_draft", "to": "prof@example.edu",
                                      "subject": "Extension request", "body": "Dear Professor, could I have a short extension? Thank you."}]})
    return json.dumps({"body": "Thank you, I will reply soon."})


def http(method: str, path: str, body=None, cookie=None, csrf=None):
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode() if body is not None else None, method=method,
                                 headers={"Content-Type": "application/json", "Origin": BASE,
                                          **({"Cookie": cookie} if cookie else {}), **({"X-WhispHand-CSRF": csrf} if csrf else {})})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.headers.get("set-cookie"), json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, None, json.loads(e.read() or b"{}")


class Client:
    def __init__(self, role: str, token: str) -> None:
        st, ck, data = http("POST", "/api/session", {"launch_token": token})
        assert st == 200, (role, st)
        self.role, self.cookie, self.csrf = role, ck.split(";")[0], data["csrf_token"]
        self.msgs: list[dict] = []
        self.ws = None

    async def open(self) -> None:
        self.ws = await websockets.connect(f"ws://127.0.0.1:{PORT}/ws/events", origin=BASE, additional_headers={"Cookie": self.cookie})
        await self.send("hello", {"csrf_token": self.csrf, "role": self.role})
        asyncio.get_running_loop().create_task(self._reader())

    async def _reader(self) -> None:
        try:
            async for raw in self.ws:
                self.msgs.append(json.loads(raw))
        except Exception:
            pass

    async def send(self, type_: str, payload: dict) -> None:
        await self.ws.send(json.dumps({"type": type_, "payload": payload}))

    def types(self) -> list[str]:
        return [m["type"] for m in self.msgs]

    async def wait_for(self, pred, timeout=8.0):
        t0 = time.monotonic()
        while time.monotonic() - t0 < timeout:
            for m in self.msgs:
                if pred(m):
                    return m
            await asyncio.sleep(0.05)
        return None


RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((name, bool(ok), detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}{'  - ' + detail if detail else ''}")


def plan_status(c: Client, status: set[str]):
    return lambda m: m["type"] == "task_update" and m["payload"]["plan"]["status"] in status


async def main() -> int:
    s = Settings(_env_file=None, whisphand_mode="local", tool_mode="simulated", input_path="fusion", port=PORT,
                 gemini_api_key="scripted-not-a-key", gemini_model="scripted")
    app = create_local_app(s, transport=scripted_gemini, start_hardware=False)
    parts = app.state.parts
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(50):
        try:
            urllib.request.urlopen(BASE + "/healthz", timeout=1)
            break
        except Exception:
            time.sleep(0.2)
    print("Substitutions: scripted Gemini transport, simulated tools, no camera/mic hardware, temp settings dir.\n")
    sessions = parts["sessions"]
    dash, ghost = Client("dashboard", sessions.issue_launch_token("dashboard")), Client("overlay", sessions.issue_launch_token("overlay"))
    await dash.open()
    await ghost.open()
    check("dashboard + overlay WebSocket hello accepted", bool(await dash.wait_for(lambda m: m["type"] == "system_status"))
          and bool(await ghost.wait_for(lambda m: m["type"] == "system_status")))

    st, _, _ = http("POST", "/api/settings/consent", {"flag": "transcripts_to_llm", "value": True}, dash.cookie, dash.csrf)
    check("consent transcripts_to_llm set by dashboard", st == 200, f"http {st}")
    st, _, _ = http("POST", "/api/settings/consent", {"flag": "cloud_speech", "value": True}, ghost.cookie, ghost.csrf)
    check("overlay role cannot change consent", st == 403, f"http {st}")

    await dash.send("voice_status", {"state": "wake_listening", "speech_mode": "local"})
    m = await dash.wait_for(lambda m: m["type"] == "system_status" and m["payload"]["modules"]["voice"]["state"] == "ready")
    check("voice_status wake_listening -> voice module ready", bool(m))

    def final(text):
        now = time.time()
        return {"utterance_id": os.urandom(16).hex(), "transcript": text, "confidence": 0.9, "is_final": True,
                "started_at": now - 1.0, "timestamp": now, "source": "speech_local"}

    await dash.send("voice_event", final("draft an email to my professor"))
    await asyncio.sleep(0.8)
    check("final speech without 'Hey Whisp' is dropped (no task)", "task_update" not in dash.types(),
          f"gateway drops: {parts['gateway'].dropped}")

    await dash.send("control", {"action": "wake"})
    m = await ghost.wait_for(lambda m: m["type"] == "whisp_state" and m["payload"].get("state") == "listening")
    check("wake -> ghost receives whisp_state listening", bool(m))

    await dash.send("voice_event", final("draft an email to my professor asking for an extension"))
    perm = await dash.wait_for(lambda m: m["type"] == "permission_request", timeout=10)
    check("speech final -> fusion -> orchestrator -> planner -> permission_request", bool(perm),
          f"gemini calls: {CALLS}")
    if perm:
        f = perm["payload"]["preview"]["fields"]
        check("preview built from real params (to/subject/body)", f.get("to") == "prof@example.edu" and "extension" in f.get("body", ""))
        check("ghost also receives the permission_request", bool(await ghost.wait_for(lambda m: m["type"] == "permission_request")))
        check("click lock held while confirming", parts["lock"].locked, str(parts["lock"].reasons))
        await dash.send("voice_event", final("approve"))
        await asyncio.sleep(0.5)
        still = parts["registry"].pending_for_session(None)
        check("voice cannot approve (still pending after saying 'approve')", len(still) == 1)
        p = perm["payload"]
        body = {"confirmation_id": p["confirmation_id"], "correlation_id": perm["correlation_id"] or p["correlation_id"],
                "step_index": p["step_index"], "approved": True}
        st, _, data = http("POST", "/api/task/confirm", body, ghost.cookie, ghost.csrf)
        check("approval from the card window (overlay role) accepted", st == 200 and data.get("outcome") == "approved", f"http {st}")
        done = await dash.wait_for(plan_status(dash, {"completed", "failed"}), timeout=10)
        check("task completed after approval (simulated unsent draft)", bool(done) and done["payload"]["plan"]["status"] == "completed",
              done["payload"]["plan"]["status"] if done else "no terminal update")
        st, _, _ = http("POST", "/api/task/confirm", body, ghost.cookie, ghost.csrf)
        check("grant is single-use (second confirm refused)", st in (404, 409), f"http {st}")

    # gesture events from a worker thread, as the camera loop publishes them
    ev = GestureEvent(event_id=os.urandom(16).hex(), type="activate", position=(1200, 600), confidence=0.9, timestamp=time.time(),
                      dwell_ms=650, hand_landmarks=None, session_id=None)
    threading.Thread(target=lambda: parts["bus"].publish_threadsafe(eb.EVT_GESTURE, {"event": ev})).start()
    g = await dash.wait_for(lambda m: m["type"] == "gesture_event" and m["payload"]["type"] == "activate")
    check("gesture activate from camera thread reaches the dashboard", bool(g), str(g["payload"] if g else ""))
    threading.Thread(target=lambda: parts["bus"].publish_threadsafe(eb.EVT_CURSOR_STATE, {"x": 10, "y": 20, "state": "move", "armed": False, "locked": False, "fps": 16.0})).start()
    check("cursor_state telemetry reaches the dashboard", bool(await dash.wait_for(lambda m: m["type"] == "cursor_state")))

    # multimodal: point (gesture) + deictic speech -> one MultimodalInput carrying the gesture
    seen: list = []
    parts["bus"].subscribe(eb.EVT_MULTIMODAL_INPUT, lambda p: seen.append(p["input"]))
    parts["fusion"].clear()   # isolate this scenario from the earlier gesture
    dash.msgs.clear()
    now = time.time()
    ev2 = GestureEvent(event_id=os.urandom(16).hex(), type="activate", position=(1300, 500), confidence=0.9, timestamp=now - 0.5,
                       dwell_ms=700, hand_landmarks=None, session_id=None)
    await parts["bus"].publish(eb.EVT_GESTURE, {"event": ev2})
    await dash.send("control", {"action": "wake"})
    await dash.send("voice_event", {**final("reply to this"), "started_at": now - 0.2, "timestamp": now + 0.3})
    for _ in range(60):
        if seen:
            break
        await asyncio.sleep(0.05)
    mi = seen[-1] if seen else None
    print("   fusion emitted:", [(x.mode, x.voice.transcript, x.gesture.event_id[:6] if x.gesture else None, x.target_unresolved) for x in seen],
          "| presence:", parts["presence"].state)
    check("pointing + 'reply to this' fused into one MultimodalInput with the gesture",
          bool(mi) and getattr(mi, "gesture", None) is not None and mi.gesture.event_id == ev2.event_id,
          f"mode={getattr(mi, 'mode', None)}")
    r = await dash.wait_for(plan_status(dash, {"completed", "failed", "cancelled", "confirming"}), timeout=8)
    print("   reply task (scripted plan, simulated tools):", r["payload"]["plan"]["status"] if r else None,
          (r["payload"]["plan"].get("error") or {}).get("code") if r else None)
    if r and r["payload"]["plan"]["status"] == "confirming" or parts["tm"].active_count():
        http("POST", f"/api/task/{r['payload']['plan']['task_id']}/cancel", {}, dash.cookie, dash.csrf)
    for _ in range(60):
        if not parts["tm"].active_count():
            break
        await asyncio.sleep(0.05)

    # emergency stop while a confirmation is open
    dash.msgs.clear()
    await dash.send("control", {"action": "wake"})
    await dash.send("voice_event", final("draft an email to my professor asking for an extension"))
    perm2 = await dash.wait_for(lambda m: m["type"] == "permission_request", timeout=10)
    st, _, _ = http("POST", "/api/estop", {}, ghost.cookie, ghost.csrf)
    check("emergency stop from the overlay accepted", st == 200, f"http {st}")
    term = await dash.wait_for(plan_status(dash, {"cancelled", "failed"}), timeout=8)
    if term:
        print("   terminal plan:", term["payload"]["plan"]["status"], term["payload"]["plan"].get("error"), "| perm2:", bool(perm2),
              "| msgs:", dash.types()[:12])
    check("e-stop ends the confirming task without creating anything", bool(perm2) and bool(term),
          term["payload"]["plan"]["status"] if term else "no terminal update")
    st, _, _ = http("POST", "/api/task", {"text": "search for weather"}, dash.cookie, dash.csrf)
    check("new task refused while e-stop engaged", st == 423, f"http {st}")
    st, _, _ = http("POST", "/api/estop/reset", {}, ghost.cookie, ghost.csrf)
    check("overlay cannot reset e-stop", st == 403, f"http {st}")
    st, _, _ = http("POST", "/api/estop/reset", {}, dash.cookie, dash.csrf)
    check("dashboard resets e-stop", st == 200, f"http {st}")
    server.should_exit = True
    failed = [n for n, ok, _ in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
