"""Local desktop app end to end (simulated tools, fake Gemini, no camera): sessions/roles, wake + voice through the
gateway, pointing + "reply to this" through Fusion, approval from the overlay (card) role, e-stop, click lock.

Covers AT-03 (through the app), AT-04, AT-05 (local), AT-06, AT-09, AT-14 (lock part), AT-16 (local).
"""

from __future__ import annotations

import asyncio
import time

from fastapi.testclient import TestClient

from backend.app_local import create_local_app
from backend.config import Settings
from backend.core import event_bus as eb
from backend.fusion.models import GestureEvent
from backend.tests.test_api_e2e import FakeGemini

PORT = 8765
BASE = f"http://127.0.0.1:{PORT}"
ORIGIN = BASE


def make(tmp_path, monkeypatch, fake=None):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    s = Settings(_env_file=None, whisphand_mode="local", tool_mode="simulated", input_path="fusion", port=PORT,
                 gemini_api_key="K", gemini_model="m")
    fake = fake or FakeGemini()
    app = create_local_app(s, fake, start_hardware=False)
    return app, fake


class Win:
    def __init__(self, app, role):
        self.c = TestClient(app, base_url=BASE)
        self.c.__enter__()
        tok = app.state.parts["sessions"].issue_launch_token(role)
        r = self.c.post("/api/session", json={"launch_token": tok}, headers={"Origin": ORIGIN})
        assert r.status_code == 200, r.text
        self.csrf = r.json()["csrf_token"]
        self.h = {"X-WhispHand-CSRF": self.csrf, "Origin": ORIGIN}
        self.role = role

    def ws(self):
        hdr = {"host": f"127.0.0.1:{PORT}", "Origin": ORIGIN, "Cookie": "wh_session=" + str(self.c.cookies.get("wh_session"))}
        w = self.c.websocket_connect("/ws/events", headers=hdr)
        sock = w.__enter__()
        sock.send_json({"type": "hello", "payload": {"csrf_token": self.csrf, "role": self.role}})
        return w, sock

    def close(self):
        self.c.__exit__(None, None, None)


def wait_plan(app, want, secs=5):
    tm = app.state.parts["tm"]
    end = time.time() + secs
    while time.time() < end:
        for p in list(tm._plans.values()):
            if p.status in want:
                return p
        time.sleep(0.02)
    raise AssertionError([p.status for p in tm._plans.values()])


def run(app, coro):
    """Run a coroutine on the app's event loop (TestClient portal)."""
    return app.state._portal.call(lambda: coro) if False else None


def test_session_roles_and_protection(tmp_path, monkeypatch):
    app, _ = make(tmp_path, monkeypatch)
    c = TestClient(app, base_url=BASE)
    with c:
        assert c.get("/api/status").status_code == 401
        assert c.post("/api/session", json={"launch_token": "forged"}, headers={"Origin": ORIGIN}).status_code == 401
        tok = app.state.parts["sessions"].issue_launch_token("overlay")
        assert c.post("/api/session", json={"launch_token": tok}, headers={"Origin": "http://evil.test"}).status_code == 403
        assert c.get("/healthz", headers={"host": "evil.test"}).status_code == 200
        assert c.get("/api/status", headers={"host": "evil.test:80"}).status_code == 403
    ov = Win(app, "overlay")
    try:
        assert ov.c.post("/api/session", json={"launch_token": tok}, headers={"Origin": ORIGIN}).status_code == 200
        assert ov.c.post("/api/session", json={"launch_token": tok}, headers={"Origin": ORIGIN}).status_code == 401  # single use
        assert ov.c.get("/api/status").json()["mode"] == "local"
        for path, body in (("/api/settings", {"mic_enabled": False}), ("/api/settings/consent", {"flag": "transcripts_to_llm", "value": True}),
                           ("/api/task", {"text": "hi"}), ("/api/estop/reset", None), ("/api/browser/setup", None)):
            assert ov.c.post(path, json=body, headers=ov.h).status_code == 403, path
        assert ov.c.post("/api/estop", headers={"Origin": ORIGIN}).status_code == 403  # no CSRF
    finally:
        ov.close()


def test_pointing_plus_reply_through_fusion_card_approval_and_safety(tmp_path, monkeypatch):
    app, fake = make(tmp_path, monkeypatch)
    dash = Win(app, "dashboard")
    parts = app.state.parts
    w = None
    try:
        for flag in ("transcripts_to_llm", "email_content_to_llm"):
            assert dash.c.post("/api/settings/consent", json={"flag": flag, "value": True}, headers=dash.h).status_code == 200
        w, sock = dash.ws()
        types = [sock.receive_json()["type"] for _ in range(2)]
        assert types == ["system_status", "whisp_state"]
        # non-wake speech is dropped; wake opens the session
        sock.send_json({"type": "voice_event", "payload": {"utterance_id": "u0", "transcript": "random chatter", "confidence": 0.9,
                                                           "is_final": True, "started_at": time.time(), "timestamp": time.time(), "source": "speech_local"}})
        time.sleep(0.1)
        assert parts["gateway"].dropped.get("no_wake_session") == 1
        sock.send_json({"type": "control", "payload": {"action": "wake"}})
        time.sleep(0.1)
        assert parts["presence"].state == "listening"
        # the user points at the first mock email (simulated pointing gesture at its synthetic position) ...
        now = time.time()
        ev = GestureEvent(event_id="ep1", type="activate", position=(400, 152), confidence=0.9, timestamp=now, dwell_ms=650)
        dash.c.portal.call(parts["bus"].publish, eb.EVT_GESTURE, {"event": ev})
        # ... and says "reply to this" within the 2 s window
        sock.send_json({"type": "voice_event", "payload": {"utterance_id": "u1", "transcript": "reply to this", "confidence": 0.95,
                                                           "is_final": True, "started_at": now + 0.3, "timestamp": now + 1.1, "source": "speech_local"}})
        plan = wait_plan(app, {"confirming"})
        assert [s.tool for s in plan.steps] == ["read_email", "request_confirmation", "create_email_draft"]
        assert parts["lock"].locked and "confirmation_pending" in parts["lock"].reasons  # pinch clicks suppressed (AT-14)
        assert parts["presence"].state == "confirming"
        pend = parts["registry"].pending_for_session(None)[0]
        assert pend["preview"]["fields"]["to"] == "prof.rivera@example.edu" and "grant" not in str(pend)
        # voice cannot approve: "yes" is just speech; the plan stays pending
        sock.send_json({"type": "voice_event", "payload": {"utterance_id": "u2", "transcript": "yes approve it", "confidence": 0.9,
                                                           "is_final": True, "started_at": time.time(), "timestamp": time.time(), "source": "speech_local"}})
        time.sleep(0.2)
        assert parts["tm"].get_plan(plan.task_id).status == "confirming"
        # the card window (overlay role) approves with a real click -> POST /api/task/confirm
        tok = parts["sessions"].issue_launch_token("overlay")  # the card window's session, same server event loop
        ov = dash.c.post("/api/session", json={"launch_token": tok}, headers={"Origin": ORIGIN}).json()
        assert ov["role"] == "overlay"
        card_h = {"X-WhispHand-CSRF": ov["csrf_token"], "Origin": ORIGIN}
        r = dash.c.post("/api/task/confirm", headers=card_h, json={"confirmation_id": pend["confirmation_id"], "correlation_id": plan.task_id,
                                                                   "step_index": pend["step_index"], "approved": True})
        assert r.status_code == 200 and r.json()["outcome"] == "approved"
        done = wait_plan(app, {"completed"})
        assert done.task_id == plan.task_id and not parts["lock"].locked
        assert "grant" not in done.model_dump_json()
        names = [n for n, _ in fake.calls]
        assert names[:2] == ["LlmInterpretation", "LlmReply"]
    finally:
        if w is not None:
            try:
                w.__exit__(None, None, None)
            except Exception:
                pass
        dash.close()


def test_estop_cancels_denies_and_disarms(tmp_path, monkeypatch):
    app, _ = make(tmp_path, monkeypatch)
    dash = Win(app, "dashboard")
    parts = app.state.parts
    try:
        dash.c.post("/api/settings/consent", json={"flag": "transcripts_to_llm", "value": True}, headers=dash.h)
        assert dash.c.post("/api/settings", json={"gesture_control_armed": True}, headers=dash.h).json()["gesture_control_armed"]
        assert dash.c.post("/api/task", json={"text": "draft an email to my professor asking for an extension"}, headers=dash.h).status_code == 202
        plan = wait_plan(app, {"confirming"})
        assert dash.c.post("/api/estop", headers=dash.h).status_code == 200
        p = wait_plan(app, {"cancelled", "failed"})
        assert p.task_id == plan.task_id and parts["registry"].pending_for_session(None) == []
        assert parts["local_settings"].get("gesture_control_armed") is False and "estop" in parts["lock"].reasons
        assert dash.c.post("/api/task", json={"text": "search for x"}, headers=dash.h).status_code == 423
        assert dash.c.post("/api/settings", json={"gesture_control_armed": True}, headers=dash.h).status_code == 423
        assert dash.c.post("/api/estop/reset", headers=dash.h).json() == {"engaged": False}
        assert parts["presence"].state == "idle" and not parts["lock"].locked
        assert dash.c.post("/api/settings", json={"speech_mode": "cloud_allowed"}, headers=dash.h).status_code == 403  # no consent
    finally:
        dash.close()


def test_settings_persist_outside_repo_and_never_armed_at_start(tmp_path, monkeypatch):
    app, _ = make(tmp_path, monkeypatch)
    dash = Win(app, "dashboard")
    try:
        dash.c.post("/api/settings", json={"wake_word_enabled": False}, headers=dash.h)
        dash.c.post("/api/settings", json={"gesture_control_armed": True}, headers=dash.h)
    finally:
        dash.close()
    f = tmp_path / "WhispHand" / "settings.json"
    assert f.exists() and '"wake_word_enabled": false' in f.read_text() and "gesture_control_armed" not in f.read_text()
    app2, _ = make(tmp_path, monkeypatch)
    assert app2.state.parts["local_settings"].get("gesture_control_armed") is False
