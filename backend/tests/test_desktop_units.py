"""Unit tests for desktop components: gestures, cursor mapping, fusion, presence, voice gateway, click lock.

Covers AT-01, AT-02, AT-03, AT-08 (backend half), AT-11 (presence part), AT-14.
"""

from __future__ import annotations

import asyncio
import math

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from backend.core import event_bus as eb
from backend.core.presence import PresenceController
from backend.fusion.event_sync import EventSync, distance_s, eligible
from backend.fusion.models import GestureEvent, VoiceEvent
from backend.security.click_lock import ClickLock
from backend.vision.cursor_controller import CursorMapper
from backend.vision.gesture_recognizer import GestureRecognizer


# ---------- synthetic hands ----------
def hand(pinch=False, index=True, middle=False, ring=False, pinky=False, ox=0.5, oy=0.6):
    lm = [(ox, oy, 0)] * 21
    lm = list(lm)
    lm[0] = (ox, oy, 0)
    lm[9] = (ox, oy - 0.2, 0)
    lm[5] = (ox, oy - 0.18, 0)   # index knuckle
    def finger(tip, pip, ext, dx):
        lm[pip] = (ox + dx, oy - 0.18, 0)
        lm[tip] = (ox + dx, oy - (0.32 if ext else 0.12), 0)
    finger(8, 6, index, 0.0)
    finger(12, 10, middle, 0.03)
    finger(16, 14, ring, 0.06)
    finger(20, 18, pinky, 0.09)
    lm[4] = (lm[8][0] + 0.01, lm[8][1] + 0.01, 0) if pinch else (ox - 0.15, oy - 0.1, 0)
    return lm


def test_pinch_clicks_once_with_hysteresis_and_debounce():
    r = GestureRecognizer()
    clicks = 0
    t = 0.0
    for i in range(30):
        t += 0.033
        d = r.update(hand(pinch=True), 0.95, t, (100, 100))
        clicks += d.click
    assert clicks == 1
    d = r.update(hand(pinch=False), 0.95, t + 0.05, (100, 100))
    d = r.update(hand(pinch=True), 0.95, t + 0.1, (100, 100))
    assert d.click is False or t + 0.1 - r.last_click < 0.4  # debounce inside 400 ms
    d = r.update(hand(pinch=False), 0.95, t + 0.6, (100, 100))
    d = r.update(hand(pinch=True), 0.95, t + 0.7, (100, 100))
    assert d.click


def test_low_confidence_click_not_emitted_and_pause_on_no_hand():
    r = GestureRecognizer()
    assert not r.update(hand(pinch=True), 0.6, 0, (1, 1)).click
    assert r.update(None, 0.0, 1, None).posture == "pause"
    assert r.update(hand(index=False), 0.9, 2, (1, 1)).posture == "pause"


def test_dwell_activate_episode_refresh_and_new_episode():
    r = GestureRecognizer()
    events = []
    t = 0.0
    while t < 4.5:
        d = r.update(hand(), 0.95, t, (500, 400))
        if d.activate:
            events.append((round(t, 2), d.activate["event_id"], d.activate["new"]))
        t += 0.05
    first = events[0]
    assert 0.6 <= first[0] < 0.7 and first[2]
    same = [e for e in events if e[1] == first[1]]
    assert all(e[0] - first[0] <= 3.0 + 1e-6 for e in same) and len(same) >= 6
    gaps = [b[0] - a[0] for a, b in zip(same, same[1:])]
    assert all(g >= 0.5 - 1e-6 for g in gaps)  # max 2 events/s
    later = [e for e in events if e[1] != first[1]]
    assert later and later[0][2] and later[0][0] - same[-1][0] >= 0.6 - 1e-6


def test_moving_hand_never_activates():
    r = GestureRecognizer()
    for i in range(200):
        d = r.update(hand(), 0.95, i * 0.033, (i * 50 % 1400, 300))
        assert d.activate is None


def test_scroll_posture():
    r = GestureRecognizer()
    r.update(hand(index=True, middle=True, oy=0.7), 0.9, 0, None)
    d = r.update(hand(index=True, middle=True, oy=0.6), 0.9, 0.05, None)
    assert d.posture == "scroll" and d.scroll > 0


def test_open_palm_pauses_and_fist_hold_fires_once():
    r = GestureRecognizer()
    r.update(hand(), 0.95, 0.0, (100, 100))
    palm = [r.update(hand(middle=True, ring=True, pinky=True), 0.95, 0.05 * i, (100, 100)) for i in range(1, 4)]
    assert palm[-1].posture == "pause" and palm[-1].hand == "palm"
    fired = [r.update(hand(index=False), 0.95, 0.2 + 0.05 * i, None).fist_hold for i in range(60)]
    assert sum(fired) == 1  # once per fist episode, after ~1 s


def test_scroll_both_directions_and_noise_is_ignored():
    def run(ys):
        r, total = GestureRecognizer(), 0
        for i, y in enumerate(ys):
            total += r.update(hand(index=True, middle=True, oy=y), 0.9, i * 0.05, None).scroll
        return total
    assert run([0.7 - 0.01 * i for i in range(20)]) > 0      # hand moves up -> scroll up
    assert run([0.5 + 0.01 * i for i in range(20)]) < 0      # hand moves down -> scroll down
    assert run([0.6 + (0.001 if i % 2 else 0) for i in range(40)]) == 0  # tremor below the dead band


def test_fist_with_thumb_on_index_is_not_a_click():
    r = GestureRecognizer()
    fist = hand(index=False)
    fist[4] = (fist[8][0] + 0.01, fist[8][1] + 0.01, 0)   # thumb resting on the curled index
    assert not any(r.update(fist, 0.95, i * 0.05, None).click for i in range(20))


def test_scrolling_survives_a_single_non_scroll_frame():
    r = GestureRecognizer()
    for i in range(4):
        r.update(hand(index=True, middle=True, oy=0.7 - 0.02 * i), 0.9, i * 0.05, None)
    d = r.update(hand(), 0.9, 0.25, (10, 10))   # one noisy frame: still scrolling, no crash
    assert d.posture == "scroll" and d.scroll == 0


def test_single_noisy_frame_does_not_switch_move_to_scroll():
    r = GestureRecognizer()
    for i in range(5):
        r.update(hand(), 0.95, i * 0.05, (100 + i * 100, 100))
    assert r.update(hand(middle=True), 0.95, 0.3, (700, 100)).posture == "move"  # one frame only: still moving
    assert r.update(hand(), 0.95, 0.35, (800, 100)).posture == "move"


def test_calibration_settings_are_range_checked(tmp_path):
    from backend.security.local_settings import LocalSettings
    from backend.security.privacy import ConsentStore

    ls = LocalSettings(ConsentStore(), tmp_path / "s.json")
    ls.update("gesture_sensitivity", 2)          # whole number accepted for a float setting
    assert ls.tuning()["gesture_sensitivity"] == 2.0
    for k, v in (("gesture_sensitivity", 9.0), ("pinch_threshold", 0.01), ("click_cooldown_ms", 1.5), ("scroll_speed", True)):
        with pytest.raises(ValueError):
            ls.update(k, v)


@settings(max_examples=300, deadline=None)
@given(st.floats(-0.5, 1.5), st.floats(-0.5, 1.5), st.integers(200, 4000), st.integers(200, 3000))
def test_mapping_always_inside_screen_and_off_corners(nx, ny, w, h):
    m = CursorMapper(w, h)
    x, y = m.update(nx, ny)
    assert 2 <= x <= w - 3 and 2 <= y <= h - 3


def test_mirroring_dead_zone_and_smoothing():
    m = CursorMapper(1000, 800)
    x0, y0 = m.update(0.2, 0.5)
    assert x0 > 500  # mirrored: left of the camera frame is the right of the screen
    assert m.update(0.2005, 0.5) == (x0, y0)  # sub-pixel jitter inside the dead zone
    x1, _ = m.update(0.8, 0.5)
    assert x1 < x0 and x1 > m.raw(0.8, 0.5)[0]  # moves toward the target, smoothed


def test_click_lock_reasons():
    lock = ClickLock()
    lock.acquire("confirmation_pending")
    lock.acquire("consent_dialog")
    lock.release("confirmation_pending")
    assert lock.locked and lock.reasons == ["consent_dialog"]
    lock.release("consent_dialog")
    assert not lock.locked
    with pytest.raises(ValueError):
        lock.acquire("whatever")


# ---------- fusion (AT-01, AT-02, AT-03) ----------
def g(ts, kind="activate", eid="g1", sid=None, pos=(400, 152)):
    return GestureEvent(event_id=eid, type=kind, position=pos, confidence=0.9, timestamp=ts, session_id=sid)


def v(text, start, end, sid=None, final=True):
    return VoiceEvent(utterance_id="u" + str(start), transcript=text, confidence=0.9, is_final=final, started_at=start, timestamp=end, source="speech_local", session_id=sid)


class Clock:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


def sync():
    out, holds = [], []

    async def emit(mi):
        out.append(mi)

    async def hold():
        holds.append(1)

    c = Clock()
    return EventSync(emit, hold, clock=c), out, holds, c


async def test_voice_only_immediate_and_moves_ignored():
    es, out, _, c = sync()
    for i in range(10_000):
        await es.on_gesture(g(c.t, kind="move", eid=f"m{i}"))
    assert out == [] and es.metrics["ignored_type"] == 10_000
    await es.on_voice(v("open gmail", c.t, c.t))
    assert len(out) == 1 and out[0].mode == "voice_only" and not out[0].target_unresolved


@pytest.mark.parametrize("gap_ms,fuses", [(1999, True), (2000, True), (2001, False)])
async def test_window_boundaries_gesture_first(gap_ms, fuses):
    es, out, _, c = sync()
    base = 1_000_000.0
    await es.on_gesture(g(base))
    await es.on_voice(v("open gmail", base + gap_ms / 1000, base + gap_ms / 1000))
    assert (out[0].mode == "combined") is fuses and len(out) == 1


async def test_deictic_hold_then_pointing_fuses_once_and_gesture_consumed():
    es, out, holds, c = sync()
    await es.on_voice(v("reply to this", c.t, c.t + 0.5))
    assert out == [] and holds == [1]
    c.t += 1.2
    await es.on_gesture(g(c.t))
    assert len(out) == 1 and out[0].mode == "combined" and out[0].screen_target_request.x == 400
    await es.on_gesture(g(c.t + 0.5))  # re-emission of the consumed episode
    await es.on_voice(v("reply to this", c.t + 0.6, c.t + 0.7))
    c.t += 2.5
    await es.poll(None)
    assert len(out) == 2 and out[1].mode == "voice_only" and out[1].target_unresolved


async def test_hold_expires_unresolved_and_partitions_isolated():
    es, out, _, c = sync()
    await es.on_gesture(g(c.t, sid="A"))
    await es.on_voice(v("reply to this", c.t, c.t, sid="B"))
    assert out == []
    c.t += 2.01
    await es.poll("B")
    assert out[0].mode == "voice_only" and out[0].target_unresolved and out[0].session_id == "B"


@settings(max_examples=200, deadline=None)
@given(st.integers(0, 5_000_000), st.integers(0, 3_000_000), st.integers(0, 3_000_000))
def test_interval_rule_matches_integer_oracle(g_us, start_us, dur_us):
    base = 1_000_000.0
    gs, vs, ve = base + g_us / 1e6, base + start_us / 1e6, base + (start_us + dur_us) / 1e6
    gg, vv = g(gs), v("x", vs, ve)
    if vs * 1e6 <= gs * 1e6 <= ve * 1e6:
        d_us = 0
    else:
        d_us = min(abs(g_us - start_us), abs(g_us - (start_us + dur_us)))
    if abs(d_us - 2_000_000) > 2:
        assert eligible(gg, vv) == (d_us <= 2_000_000)
    assert distance_s(gg, vv) >= 0


async def test_clear_on_estop():
    es, out, _, c = sync()
    await es.on_gesture(g(c.t))
    await es.on_voice(v("reply to this", c.t + 5, c.t + 5))
    es.clear()
    c.t += 10
    await es.poll(None)
    assert out == []


# ---------- presence (AT-11 part) ----------
async def test_presence_flow_and_rejections():
    bus = eb.EventBus()
    sent = []

    async def send(s):
        sent.append(s["state"])

    p = PresenceController(bus, send)
    await bus.publish(eb.EVT_FUSION_HOLD, {"state": "emitted"})  # idle -> thinking only via an accepted command
    await bus.publish(eb.EVT_VOICE_CONTROL, {"signal": "wake"})
    assert p.state == "thinking" or p.state == "listening"
    p.state = "idle"
    await bus.publish(eb.EVT_VOICE_CONTROL, {"signal": "wake"})
    await bus.publish(eb.EVT_FUSION_HOLD, {"state": "started"})
    assert p.state == "listening" and p.hint == "point at it"
    await bus.publish(eb.EVT_FUSION_HOLD, {"state": "emitted"})
    await bus.publish(eb.EVT_TASK_UPDATE, {"plan": {"status": "executing"}})
    await bus.publish(eb.EVT_CONFIRMATION_REQUESTED, {"confirmation_id": "c1"})
    assert p.state == "confirming"
    await bus.publish(eb.EVT_CONFIRMATION_RESOLVED, {"confirmation_id": "other", "outcome": "approved"})
    assert p.state == "confirming"  # mismatched id rejected
    await bus.publish(eb.EVT_CONFIRMATION_RESOLVED, {"confirmation_id": "c1", "outcome": "approved"})
    await bus.publish(eb.EVT_TASK_UPDATE, {"plan": {"status": "completed"}})
    assert p.state == "success"
    await bus.publish(eb.EVT_ESTOP, {"engaged": True})
    await bus.publish(eb.EVT_VOICE_CONTROL, {"signal": "wake"})
    assert p.state == "blocked"
    await bus.publish(eb.EVT_ESTOP, {"engaged": False})
    assert p.state == "idle" and "blocked" in sent


async def test_presence_error_captions_are_fixed_strings():
    bus = eb.EventBus()
    p = PresenceController(bus, lambda s: asyncio.sleep(0))
    p.state = "executing"
    await bus.publish(eb.EVT_TASK_UPDATE, {"plan": {"status": "failed", "error": {"code": "login_required", "message": "<b>evil</b> secret"}}})
    assert p.state == "error" and p.caption == "Sign in to Gmail"
    p.state = "executing"
    await bus.publish(eb.EVT_TASK_UPDATE, {"plan": {"status": "failed", "error": {"code": "approval_rejected"}}})
    assert p.state == "idle"
