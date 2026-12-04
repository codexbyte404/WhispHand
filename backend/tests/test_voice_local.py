"""On-device listener text handling and spoken pointer commands (no audio, no OS mouse)."""

from __future__ import annotations

import asyncio
import time

import pytest

from backend.voice.local_listener import LocalListener, control_of, fix_apps, split_wake, strip_leading_wake
from backend.voice.pointer_commands import PointerActions, PointerCommand, parse


def test_wake_split_whole_words_only():
    assert split_wake("hey wisp open chrome") == (True, "open chrome")
    assert split_wake("hey whisper open crow") == (True, "open crow")   # not "er open crow"
    assert split_wake("they wisped away")[0] is False
    assert split_wake("search for cats") == (False, "search for cats")


def test_leading_wake_strip_only_after_confirmed_wake():
    assert strip_leading_wake("he was scroll down") == "scroll down"
    assert strip_leading_wake("a wisp reply to this") == "reply to this"
    assert strip_leading_wake("hey ways open my email") == "open my email"
    assert fix_apps("open crow") == "open chrome" and fix_apps("the crow flew") == "the crow flew"
    for heard in ("open gym in", "open gee mail", "open g mail", "open jimmy"):
        assert fix_apps(heard) == "open gmail", heard
    assert fix_apps("open crome") == "open chrome" and fix_apps("open chrome") == "open chrome"
    assert fix_apps("i went to the gym in town") == "i went to the gym in town"   # only right after "open"


def test_control_phrases_never_approve():
    assert control_of("emergency stop") == "estop" and control_of("Stop!") == "cancel_task" and control_of("go away") == "dismiss"
    for word in ("yes", "approve", "confirm", "send it", "ok"):
        assert control_of(word) is None


def test_pointer_phrase_parsing():
    assert parse("scroll down") == PointerCommand("scroll", amount=-6)
    assert parse("Scroll up a lot").amount == 15
    m = parse("move my cursor to the top right")
    assert m.kind == "move" and m.fx > 0.9 and m.fy < 0.1
    assert parse("move the mouse to the center").fx == 0.5
    assert parse("select this").kind == "click" and parse("open this").kind == "double_click"
    assert parse("Please scroll down").amount == -6 and parse("Can you scroll up?").amount == 6
    assert parse("Move my cursor top right").kind == "move" and parse("Please click this").kind == "click"
    for text in ("reply to this", "can you reply to this", "please reply to this", "open chrome", "scroll",
                 "move my cursor", "summarize this page"):
        assert parse(text) is None   # these go on to Fusion / Gemini


class _Mouse:
    def __init__(self):
        self.calls = []

    def size(self):
        return (1000, 800)

    def position(self):
        return (10, 20)

    def move(self, x, y):
        self.calls.append(("move", x, y))

    def click(self, x, y):
        self.calls.append(("click", x, y))

    def scroll(self, n):
        self.calls.append(("scroll", n))


def test_pointer_actions_respect_arm_lock_and_estop():
    m = _Mouse()
    state = {"armed": False, "locked": False, "estop": False}
    pa = PointerActions(lambda: m, lambda: state["armed"], lambda: state["locked"], lambda: state["estop"], lambda: False)
    assert pa.run(parse("scroll down"))[0] is False and m.calls == []          # not armed: nothing happens
    state["armed"] = True
    assert pa.run(parse("scroll down"))[0] and m.calls == [("scroll", -6)]
    state["locked"] = True
    assert pa.run(parse("click"))[0] is False and ("click", 10, 20) not in m.calls  # approval open: no click
    state["locked"], state["estop"] = False, True
    assert pa.run(parse("click"))[0] is False
    state["estop"] = False
    assert pa.run(parse("click"))[0] and m.calls[-1] == ("click", 10, 20)


async def test_listener_final_routing_without_audio():
    """_handle_final is the routing step after recognition: wake + command, follow-up, discard, controls."""
    loop = asyncio.get_running_loop()
    finals, controls, wake = [], [], {"on": False}

    async def on_final(ev):
        finals.append(ev["transcript"])
        return "forwarded"

    async def control(a):
        controls.append(a)
        if a == "wake":
            wake["on"] = True

    lst = LocalListener(loop, on_final, on_final, control, lambda: wake["on"], lambda *a: None, lambda: True)
    lst._handle_final("search for cats", time.time(), False)            # not addressed: discarded
    lst._handle_final("hey wisp open crow", time.time(), False)        # wake + command in one utterance
    await asyncio.sleep(0.05)
    lst._handle_final("scroll down", time.time(), False)               # follow-up inside the wake session
    lst._handle_final("he was reply to this", time.time(), True)       # wake confirmed by the wake decoder
    lst._handle_final("yes", time.time(), False)                       # one word in the window: noise, never a command
    await asyncio.sleep(0.05)
    assert lst.stats["discarded"] == 1 and lst.stats["ignored_short"] == 1
    assert controls[0] == "wake" and finals == ["open chrome", "scroll down", "reply to this"]   # "yes" approves nothing
    wake["on"] = False
    lst._handle_final("emergency stop", time.time(), False)           # always honoured
    await asyncio.sleep(0.05)
    assert controls[-1] == "estop"


@pytest.mark.parametrize("phrase", ["hey wisp", "hey whisper"])
def test_wake_alone_sends_no_command(phrase):
    assert split_wake(phrase) == (True, "")


# ---------- idle gating of the free decoder (real _run loop, fake vosk + sounddevice, no audio) ----------
import json as _json
import sys as _sys
import types as _types

_WORDS = {b"HEYW": "hey wisp", b"OPEN": "open", b"CROW": "crow", b"NOIS": "blah", b"ESTP": "emergency stop",
          b"SCRL": "scroll", b"DOWN": "down", b"UNK_": "[unk]"}


class _FakeRec:
    """Free decoder: collects words from tagged blocks; b"END_" ends the utterance. Grammar decoder: wake/estop only."""

    instances: list = []

    def __init__(self, model, rate, grammar=None):
        self.grammar, self.words, self.fed, self.resets, self.final = grammar, [], [], 0, ""
        _FakeRec.instances.append(self)

    def AcceptWaveform(self, data):
        self.fed.append(data)
        if data == b"END_":
            self.final, self.words = " ".join(self.words), []
            return True
        w = _WORDS.get(data)
        if w and (self.grammar is None or w in ("hey wisp", "emergency stop", "[unk]")):
            self.words.append(w)
        return False

    def Result(self):
        return _json.dumps({"text": self.final})

    def PartialResult(self):
        return _json.dumps({"partial": " ".join(self.words)})

    def Reset(self):
        self.resets += 1
        self.words = []


def _fake_modules(monkeypatch):
    vosk = _types.SimpleNamespace(SetLogLevel=lambda n: None, Model=lambda path: object(), KaldiRecognizer=_FakeRec)

    class _Stream:
        def __init__(self, **kw):
            pass

        start = stop = close = lambda self: None

    monkeypatch.setitem(_sys.modules, "vosk", vosk)
    monkeypatch.setitem(_sys.modules, "sounddevice", _types.SimpleNamespace(RawInputStream=_Stream))
    _FakeRec.instances = []


async def _until(pred, timeout=3.0):
    t0 = time.monotonic()
    while not pred():
        if time.monotonic() - t0 > timeout:
            raise AssertionError("condition not reached")
        await asyncio.sleep(0.01)


async def test_idle_runs_only_the_wake_decoder_and_wake_replays_the_wake_audio(monkeypatch):
    _fake_modules(monkeypatch)
    loop = asyncio.get_running_loop()
    finals, partials, controls, session = [], [], [], {"on": False}

    async def on_final(ev):
        finals.append(ev["transcript"])
        session["on"] = False            # like gateway.end_session() when the command's task finishes
        return "forwarded"

    async def on_partial(ev):
        partials.append(ev["transcript"])
        return "relayed"

    async def control(a):
        controls.append(a)
        if a == "wake":
            session["on"] = True

    lst = LocalListener(loop, on_final, on_partial, control, lambda: session["on"], lambda *a: None, lambda: True)
    lst.start()
    try:
        await _until(lambda: len(_FakeRec.instances) == 2)
        free, wake = (r for r in sorted(_FakeRec.instances, key=lambda r: r.grammar is not None))
        # background speech whose utterance ENDS inside the 1.2 s replayed on wake, then the wake phrase + command
        before = [b"NOIS"] * 16 + [b"END_"] + [b"NOIS"] * 3
        for b in before + [b"HEYW", b"OPEN", b"CROW", b"END_"]:
            lst._q.put(b)
        await _until(lambda: "open chrome" in finals)
        await asyncio.sleep(0.1)
        assert finals == ["open chrome"]                         # the replayed background utterance is not a command
        assert all("blah" not in p for p in partials)            # and pre-wake speech never appears as a partial
        assert controls[0] == "wake"
        assert lst.stats["idle_blocks"] == 20                    # idle: 20 blocks seen by the wake decoder only ...
        assert len(wake.fed) == 24
        # ... and the free decoder was reset on wake, then got the replayed 1.2 s plus the wake block and the command
        assert free.resets >= 1 and free.fed[:13] == [b"NOIS"] * 8 + [b"END_"] + [b"NOIS"] * 3 + [b"HEYW"]
        assert free.fed[13:] == [b"OPEN", b"CROW", b"END_"]
        n = len(free.fed)
        for b in [b"NOIS"] * 5:                                 # session over: back to wake-only
            lst._q.put(b)
        await _until(lambda: lst.stats["idle_blocks"] == 25)
        assert len(free.fed) == n and free.resets >= 2
        for b in (b"UNK_", b"ESTP", b"END_"):                   # "is this an emergency?" -> "[unk] emergency stop": ignored
            lst._q.put(b)
        await _until(lambda: lst.stats["idle_blocks"] == 28)
        await asyncio.sleep(0.1)
        assert "estop" not in controls
        for b in (b"ESTP", b"END_"):                            # the whole utterance "emergency stop": works while idle
            lst._q.put(b)
        await _until(lambda: "estop" in controls)
        await asyncio.sleep(0.1)
        assert controls.count("estop") == 1 and len(free.fed) == n
    finally:
        lst.stop()


async def test_free_decoder_runs_during_a_task_so_stop_still_works(monkeypatch):
    _fake_modules(monkeypatch)
    loop = asyncio.get_running_loop()
    controls = []

    async def noop(ev):
        return "forwarded"

    async def control(a):
        controls.append(a)

    lst = LocalListener(loop, noop, noop, control, lambda: False, lambda *a: None, lambda: True, task_active=lambda: True)
    lst.start()
    try:
        await _until(lambda: len(_FakeRec.instances) == 2)
        free = next(r for r in _FakeRec.instances if r.grammar is None)
        _WORDS[b"STOP"] = "stop"
        for b in (b"STOP", b"END_"):
            lst._q.put(b)
        await _until(lambda: "cancel_task" in controls)
        assert lst.stats["idle_blocks"] == 0 and b"STOP" in free.fed
    finally:
        _WORDS.pop(b"STOP", None)
        lst.stop()
