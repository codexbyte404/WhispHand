"""P1 scaffold tests: config defaults and guards, event bus, shared models, repository hygiene (AT-15 part)."""

from __future__ import annotations

import pathlib
import re
import subprocess
import sys

import pytest

from backend.config import Settings, StartupAbort, enforce_startup
from backend.core import event_bus as eb
from backend.core.types import CancellationToken, ToolInvocation, err, ok
from backend.fusion.models import GestureEvent, MultimodalInput, VoiceEvent
from backend.orchestrator.state import TaskPlan, TaskStep

ROOT = pathlib.Path(__file__).resolve().parents[2]


def mk(**kw) -> Settings:
    return Settings(_env_file=None, **kw)


def demo(**kw) -> Settings:
    base = dict(
        whisphand_mode="demo",
        bind_host="0.0.0.0",
        allowed_hosts="demo.example.run.app",
        allowed_origins="https://demo.example.run.app",
        gemini_api_key="CANARY-KEY-123",
        gemini_model="test-model",
    )
    base.update(kw)
    return mk(**base)


def test_defaults_match_plan():
    s = mk()
    assert (s.correlation_window_ms, s.confirmation_timeout_s, s.grant_ttl_s) == (2000, 120, 120)
    assert (s.max_active_tasks, s.max_llm_calls_per_task, s.wake_idle_ms) == (1, 3, 8000)
    assert (s.demo_tasks_per_session_per_10min, s.demo_tasks_per_ip_per_10min) == (6, 12)
    assert (s.demo_global_tasks_per_hour, s.demo_global_tasks_per_day) == (120, 1000)
    assert (s.demo_global_gemini_calls_per_day, s.demo_max_active_tasks_global) == (2000, 5)
    assert (s.demo_max_sessions, s.demo_session_idle_min, s.demo_session_max_min) == (200, 30, 120)
    assert (s.demo_task_ttl_min, s.demo_max_ws_per_session, s.demo_max_drafts_per_session) == (30, 2, 10)
    assert (s.gemini_timeout_interpret_s, s.gemini_timeout_compose_s, s.gemini_timeout_vision_s) == (20, 30, 15)
    assert s.gemini_max_rpm == 10 and s.input_path == "direct" and s.tool_mode == "simulated"


def test_local_mode_refuses_non_loopback_bind():
    with pytest.raises(StartupAbort):
        enforce_startup(mk(bind_host="0.0.0.0"))
    enforce_startup(mk())


def test_live_tools_refused_in_demo_allowed_locally():
    enforce_startup(mk(tool_mode="live"))
    with pytest.raises(StartupAbort):
        enforce_startup(demo(tool_mode="live"))


@pytest.mark.parametrize(
    "kw",
    [
        {"allowed_hosts": ""},
        {"allowed_origins": ""},
        {"allowed_hosts": "*"},
        {"allowed_origins": "https://*.run.app"},
        {"gemini_api_key": ""},
        {"gemini_model": ""},
        {"bind_host": "10.0.0.5"},
    ],
)
def test_demo_guards_abort_without_leaking_values(kw):
    with pytest.raises(StartupAbort) as e:
        enforce_startup(demo(**kw))
    assert "CANARY-KEY-123" not in str(e.value)


def test_demo_valid_config_passes():
    enforce_startup(demo())


def test_secret_not_in_repr():
    s = demo()
    assert "CANARY-KEY-123" not in repr(s) and "CANARY-KEY-123" not in str(s.model_dump())


def test_bus_topics_closed_set_and_publish():
    assert len(eb.TOPICS) == 18
    bus = eb.EventBus()
    got = []
    bus.subscribe(eb.EVT_ACTIVITY, lambda p: got.append(p))
    with pytest.raises(eb.UnknownTopic):
        bus.subscribe("made.up", lambda p: None)

    async def go():
        await bus.publish(eb.EVT_ACTIVITY, {"x": 1})
        with pytest.raises(eb.UnknownTopic):
            await bus.publish("made.up", {})

    import asyncio

    asyncio.run(go())
    assert got == [{"x": 1}]


async def test_bus_isolates_failing_subscriber():
    bus = eb.EventBus()
    seen = []

    def boom(_):
        raise RuntimeError("x")

    bus.subscribe(eb.EVT_ACTIVITY, boom)
    bus.subscribe(eb.EVT_ACTIVITY, lambda p: seen.append(1))
    await bus.publish(eb.EVT_ACTIVITY, {})
    assert seen == [1]


async def test_cancellation_token():
    t = CancellationToken()
    assert not t.cancelled and not await t.wait(0.01)
    t.cancel("estop")
    t.cancel("cancel")
    assert t.cancelled and t.reason == "estop" and await t.wait(0.01)


def test_models_roundtrip():
    v = VoiceEvent(utterance_id="u", transcript="hi", confidence=1, is_final=True, started_at=1, timestamp=2, source="typed")
    m = MultimodalInput(correlation_id="c", timestamp=3, mode="voice_only", voice=v)
    assert m.gesture is None and m.screen_target is None and m.fused_intent is None
    with pytest.raises(ValueError):
        GestureEvent(event_id="e", type="move", confidence=2, timestamp=1)
    p = TaskPlan(task_id="t", steps=[TaskStep(action="a", tool="read_email")])
    assert p.status == "planning" and p.steps[0].status == "pending"
    assert ToolInvocation(task_id="t", step_index=0, tool="x").for_step_context is None
    assert ok({"a": 1}).ok and err("estop", "stopped").error.code == "estop"


def test_no_hardware_or_old_sdk_imports_in_core_packages():
    code = (
        "import sys, backend.config, backend.core.types, backend.core.event_bus, backend.fusion.models,"
        "backend.orchestrator.state, backend.security.models, backend.llm.models;"
        "bad=[m for m in ('cv2','mediapipe','pyautogui','pywinauto','playwright','PIL','google.generativeai') if m in sys.modules];"
        "print(bad)"
    )
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "[]"


def test_repo_hygiene_at15():
    gi = (ROOT / ".gitignore").read_text()
    assert re.search(r"^\.env$", gi, re.M) and "chrome-profile" in gi
    toml = (ROOT / "pyproject.toml").read_text()
    assert "google-generativeai" not in toml and "google-genai" in toml
    assert not (ROOT / ".env").exists() or ".env" in gi
    ex = (ROOT / ".env.example").read_text()
    assert "GEMINI_API_KEY=\n" in ex  # placeholder only


def test_genai_import_only_in_gemini_client():
    offenders = []
    for f in (ROOT / "backend").rglob("*.py"):
        if "tests" in f.parts or f.name == "gemini_client.py":
            continue
        if re.search(r"^\s*(from|import)\s+google\.genai|^\s*from\s+google\s+import\s+genai", f.read_text(encoding="utf-8"), re.M):
            offenders.append(str(f))
    assert offenders == []
