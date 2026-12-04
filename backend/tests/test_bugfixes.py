"""Regression tests: honest execution reporting, local open-app planning, voice feedback, gesture disarm causes and
camera recovery. Real local app (TestClient), simulated tools, fake Gemini, no camera or microphone."""

from __future__ import annotations

import threading
import time

from backend.orchestrator.planner import local_interpretation
from backend.tests.test_api_e2e import FakeGemini
from backend.tests.test_local_app import Win, make, wait_plan
from backend.vision.camera_manager import LatestFrame
from backend.vision.gesture_recognizer import GestureRecognizer, classify


# ---------- Bug 1: simulated results are labelled; unsupported apps say what is supported ----------
def test_open_chrome_is_planned_locally_and_marked_simulated(tmp_path, monkeypatch):
    app, fake = make(tmp_path, monkeypatch)
    dash = Win(app, "dashboard")
    try:
        assert dash.c.post("/api/settings/consent", json={"flag": "transcripts_to_llm", "value": True}, headers=dash.h).status_code == 200
        assert dash.c.post("/api/task", json={"text": "Open Chrome."}, headers=dash.h).status_code == 202
        plan = wait_plan(app, {"completed", "failed"})
        assert plan.status == "completed" and [s.tool for s in plan.steps] == ["open_application"]
        assert plan.steps[0].result.data.get("simulated") is True      # the UI shows "simulated, not actually done"
        assert fake.calls == []                                         # no Gemini call: works during an AI outage
    finally:
        dash.close()


def test_local_interpretation_only_for_exact_open_requests():
    assert local_interpretation("open chrome").steps[0].name == "chrome"
    assert local_interpretation("Please open Google Chrome").steps[0].name == "chrome"
    assert local_interpretation("open my email").steps[0].name == "gmail"
    for text in ("open chrome and search for cats", "reply to this", "open notepad", "draft an email", "chrome"):
        assert local_interpretation(text) is None


def test_unsupported_app_fails_with_a_clear_message(tmp_path, monkeypatch):
    fake = FakeGemini(interp_extra={"intent": "open_app", "goal": "Open Notepad",
                                    "steps": [{"action": "Open Notepad", "tool": "open_application", "name": "notepad"}]})
    app, _ = make(tmp_path, monkeypatch, fake)
    dash = Win(app, "dashboard")
    try:
        dash.c.post("/api/settings/consent", json={"flag": "transcripts_to_llm", "value": True}, headers=dash.h)
        assert dash.c.post("/api/task", json={"text": "launch notepad"}, headers=dash.h).status_code == 202
        plan = wait_plan(app, {"completed", "failed"})
        assert plan.status == "failed" and plan.error.message == "I can only open Chrome or Gmail." and plan.steps == []
    finally:
        dash.close()


# ---------- Bug 2: "Hey Whisp, cancel" with nothing running; refused commands explain why ----------
def test_cancel_with_nothing_running_says_so_and_dismisses(tmp_path, monkeypatch):
    from backend.core import event_bus as eb

    app, _ = make(tmp_path, monkeypatch)
    parts = app.state.parts
    dash = Win(app, "dashboard")
    seen: list[str] = []
    try:
        parts["bus"].subscribe(eb.EVT_ACTIVITY, lambda p: seen.append(p.get("message")))
        dash.c.portal.call(parts["gateway"].control, "wake")
        assert parts["presence"].state == "listening"
        dash.c.portal.call(parts["voice_control"], "cancel_task")
        assert parts["presence"].state == "idle" and not parts["gateway"].wake_active()
        assert "Nothing to cancel." in seen
    finally:
        dash.close()


# ---------- Bug 3: pointing at the camera is not a fist; only a clear, held fist disarms ----------
def _pointing(toward_camera: bool, ox=0.5, oy=0.6):
    lm = [(ox, oy, 0.0)] * 21
    lm = list(lm)
    lm[0], lm[9], lm[5] = (ox, oy, 0.0), (ox, oy - 0.2, 0.0), (ox, oy - 0.18, -0.02)
    for tip, pip, dx in ((12, 10, .03), (16, 14, .06), (20, 18, .09)):
        lm[pip], lm[tip] = (ox + dx, oy - .18, -0.02), (ox + dx, oy - .12, -0.01)
    if toward_camera:
        lm[6], lm[8] = (ox, oy - .19, -0.06), (ox, oy - .20, -0.16)
    else:
        lm[6], lm[8] = (ox, oy - .18, -0.02), (ox, oy - .32, -0.02)
    lm[4] = (ox - .15, oy - .1, 0.0)
    return lm


def _fist(ox=0.5, oy=0.6):
    lm = _pointing(False, ox, oy)
    lm[6], lm[8] = (ox, oy - .18, -0.02), (ox, oy - .12, -0.01)
    return lm


def _holds(lm, conf=0.95, secs=3.0):
    r = GestureRecognizer()
    return any(r.update(lm, conf, i * 0.05, (500, 400)).fist_hold for i in range(int(secs / 0.05)))


def test_pointing_at_the_camera_is_not_a_fist_and_never_disarms():
    assert classify(_pointing(True)) == "move"
    assert not _holds(_pointing(True))


def test_only_a_clear_fully_visible_confident_fist_disarms():
    assert _holds(_fist())                               # a real, held fist still pauses gesture control (by design)
    assert not _holds(_fist(), conf=0.6)                 # low confidence: no
    assert not _holds(_fist(ox=0.97))                    # hand partly out of the frame: no
    r = GestureRecognizer()                              # a brief fist (1 s) is not enough
    assert not any(r.update(_fist(), 0.95, i * 0.05, None).fist_hold for i in range(20))


def test_disarm_reason_is_reported_and_cleared_on_rearm(tmp_path, monkeypatch):
    app, _ = make(tmp_path, monkeypatch)
    dash = Win(app, "dashboard")
    try:
        assert dash.c.post("/api/settings", json={"gesture_control_armed": True}, headers=dash.h).status_code == 200
        assert dash.c.get("/api/status").json()["gesture_disarm"]["reason"] is None
        assert dash.c.post("/api/estop", headers=dash.h).status_code == 200
        st = dash.c.get("/api/status").json()
        assert st["settings"]["gesture_control_armed"] is False and st["gesture_disarm"]["reason"].startswith("emergency stop")
        assert dash.c.post("/api/estop/reset", headers=dash.h).status_code == 200
        assert dash.c.post("/api/settings", json={"gesture_control_armed": True}, headers=dash.h).status_code == 200
        assert dash.c.get("/api/status").json()["gesture_disarm"]["reason"] is None
        dash.c.post("/api/settings", json={"gesture_control_armed": False}, headers=dash.h)
        assert dash.c.get("/api/status").json()["gesture_disarm"]["reason"] == "you turned it off"
    finally:
        dash.close()


def test_lost_hand_never_disarms(tmp_path, monkeypatch):
    r = GestureRecognizer()
    for i in range(600):                                  # 30 s of alternating hand / no hand
        lm = _pointing(False) if (i // 40) % 2 == 0 else None
        assert not r.update(lm, 0.95 if lm else 0.0, i * 0.05, (500, 400) if lm else None).fist_hold


# ---------- camera interruption: reads failing -> the device is reopened, frames resume ----------
class _Cap:
    def __init__(self, fail_after=None):
        self.n, self.fail_after, self.released = 0, fail_after, False

    def read(self):
        self.n += 1
        time.sleep(0.005)
        if self.fail_after is not None and self.n > self.fail_after:
            return False, None
        return True, object()

    def release(self):
        self.released = True


def test_capture_reopens_the_camera_after_failures(monkeypatch):
    import backend.vision.camera_manager as cm

    monkeypatch.setattr(cm, "REOPEN_AFTER_S", 0.2)
    bad, good = _Cap(fail_after=3), _Cap()
    opened = threading.Event()

    def reopen():
        opened.set()
        return good

    g = LatestFrame(bad, reopen=reopen)
    try:
        assert opened.wait(2.0) and bad.released            # the failing device was closed and reopened
        _, seq = g.get(0, 0.5)
        _, seq2 = g.get(seq, 1.0)
        assert seq2 > seq and g.reopens == 1                # frames flow again from the reopened device
    finally:
        g.close()
