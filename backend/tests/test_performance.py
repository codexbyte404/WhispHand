"""Regression tests for the performance changes: idle camera scanning, idle telemetry, Gemini client reuse and the
optional thinking_level with its fallback. No camera, no network."""

from __future__ import annotations

import types

import pytest

from backend.config import Settings
from backend.llm.gemini_client import CallBudget, GeminiClient, GeminiError
from backend.llm.models import LlmInterpretation
from backend.security.privacy import ConsentStore, EgressGuard
from backend.vision.camera_manager import HAND_GRACE_S, IDLE_TELEMETRY_S, SCAN_HZ, TELEMETRY_HZ, should_infer, should_send_telemetry


def test_every_frame_while_a_hand_is_visible_and_throttled_scan_without_one():
    dt = 1 / 30
    # hand seen just now: every 33 ms frame is processed
    assert all(should_infer(10 + i * dt, 10 + (i - 1) * dt, 10 + i * dt) for i in range(30))
    # hand lost: still every frame during the grace period ...
    assert should_infer(10 + HAND_GRACE_S - 0.01, 10 + HAND_GRACE_S - 0.04, 10)
    # ... then only SCAN_HZ: a frame 33 ms after the last inference is skipped, one 1/SCAN_HZ later is processed
    t = 10 + HAND_GRACE_S + 1
    assert not should_infer(t, t - dt, 10)
    assert should_infer(t, t - 1 / SCAN_HZ, 10)
    # over one idle second at 30 fps, about SCAN_HZ inferences
    last, n = 0.0, 0
    for i in range(30):
        now = 100 + i * dt
        if should_infer(now, last, 0.0):
            last, n = now, n + 1
    assert SCAN_HZ - 1 <= n <= SCAN_HZ + 1


def test_telemetry_full_rate_with_hand_and_on_change_or_once_a_second_without():
    assert should_send_telemetry(1.0, 1.0 - 1.05 / TELEMETRY_HZ, True, False)
    assert not should_send_telemetry(1.0, 0.99, True, True)            # with a hand the 15 Hz cap still applies
    assert not should_send_telemetry(5.0, 4.5, False, False)           # no hand, nothing changed: silent
    assert should_send_telemetry(5.0, 4.9, False, True)                # e.g. the hand just left: sent at once
    assert should_send_telemetry(5.0, 5.0 - IDLE_TELEMETRY_S, False, False)   # heartbeat


# ---------- Gemini client reuse and thinking_level fallback (fake SDK) ----------
class _FakeModels:
    def __init__(self, owner):
        self.owner = owner

    async def generate_content(self, model, contents, config):
        self.owner.calls.append(config)
        if self.owner.reject_thinking and config.thinking_config is not None:
            from google.genai import errors

            raise errors.ClientError(400, {"error": {"code": 400, "status": "INVALID_ARGUMENT", "message": "unsupported"}})
        return types.SimpleNamespace(text='{"intent": "unknown", "goal": "", "steps": [], "clarification": "?"}')


def _fake_sdk(monkeypatch, reject_thinking=False):
    state = types.SimpleNamespace(created=0, calls=[], reject_thinking=reject_thinking)

    class _Client:
        def __init__(self, api_key):
            state.created += 1
            self.aio = types.SimpleNamespace(models=_FakeModels(state))

    from google import genai

    monkeypatch.setattr(genai, "Client", _Client)
    return state


def _client(**kw):
    consent = ConsentStore()
    consent.set("transcripts_to_llm", True, None)
    s = Settings(_env_file=None, gemini_api_key="fake-key", gemini_model="fake-model", **kw)
    return GeminiClient(s, EgressGuard(consent), sleep=lambda _s: __import__("asyncio").sleep(0))


async def test_one_sdk_client_is_reused_across_calls(monkeypatch):
    st = _fake_sdk(monkeypatch)
    g = _client()
    for _ in range(3):
        r = await g.interpret("sys", "user", None, CallBudget(3), with_target=False)
        assert isinstance(r, LlmInterpretation)
    assert st.created == 1 and len(st.calls) == 3


async def test_default_sends_no_thinking_config(monkeypatch):
    st = _fake_sdk(monkeypatch)
    await _client().interpret("sys", "user", None, CallBudget(3), with_target=False)
    assert st.calls[0].thinking_config is None


async def test_rejected_thinking_level_falls_back_once_and_is_remembered(monkeypatch):
    st = _fake_sdk(monkeypatch, reject_thinking=True)

    class Spend:
        n = 0

        def check_gemini_budget(self):
            return None

        def record_gemini_call(self):
            Spend.n += 1

    g = _client(gemini_thinking_level="minimal")
    g._spend = Spend()
    await g.interpret("sys", "user", None, CallBudget(3), with_target=False)
    assert [c.thinking_config is not None for c in st.calls] == [True, False]   # rejected, then resent without it
    assert Spend.n == 2                                                          # both requests counted (demo ceiling)
    await g.interpret("sys", "user", None, CallBudget(3), with_target=False)
    assert st.calls[-1].thinking_config is None and len(st.calls) == 3           # remembered: no second rejection


async def test_other_client_errors_still_fail_safely(monkeypatch):
    st = _fake_sdk(monkeypatch, reject_thinking=True)
    g = _client()                                    # no thinking config: a 400 is a real error
    st.reject_thinking = False

    async def bad(model, contents, config):
        from google.genai import errors

        raise errors.ClientError(403, {"error": {"code": 403, "status": "PERMISSION_DENIED", "message": "secret text"}})

    g._client = None
    await g.interpret("sys", "user", None, CallBudget(3), with_target=False)   # creates the client
    g._client.aio.models.generate_content = bad
    with pytest.raises(GeminiError) as e:
        await g.interpret("sys", "user", None, CallBudget(3), with_target=False)
    assert e.value.code == "llm_unavailable" and "secret" not in e.value.message
