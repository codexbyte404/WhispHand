"""On-device "Hey Whisp" listener (local mode only). Microphone -> Vosk (offline) -> wake / control / command.

Why: Chrome's on-device Web Speech needs a language-pack download that could not be completed on this machine, and the
cloud fallback is push-to-talk only. Vosk runs fully offline (small English model, ~40 MB, one CPU thread), so audio
never leaves this process and wake-word listening works without clicking anything.

Lifecycle: start() opens the default input device at 16 kHz mono; stop() closes it (the mic is released).
Idle (no wake phrase, no wake session, no task): only the grammar-limited wake decoder runs; it also hears
"emergency stop". The free decoder starts (reset, plus the last 1.2 s of audio replayed so "Hey Whisp, open Chrome"
in one breath is not cut) when Whisp wakes, and is reset and stopped again when the session and task are over.
Stages: (1) wake: a partial or final containing the wake phrase calls control("wake") immediately;
(2) command: finals inside the wake session go to VoiceGateway.on_voice_event, which applies the same checks as speech
from the control panel (mic setting, e-stop, wake session) before the input router / Fusion.
Control phrases ("stop", "cancel", "emergency stop", "go away") are handled locally. Voice can never approve.
Speech outside a wake session is discarded here: it is never logged, stored or forwarded.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import pathlib
import queue
import re
import secrets
import threading
import time
from collections import deque
from collections.abc import Awaitable, Callable

log = logging.getLogger("whisphand.voice.local")

SAMPLE_RATE = 16000
BLOCK = 1600                     # 100 ms blocks: wake reacts within a few hundred ms
PREROLL_BLOCKS = 12              # 1.2 s replayed into the free decoder on wake: covers "Hey Whisp" itself
SILENT_BLOCKS = 50               # 5 s of exact zeros = no audio reaches us (muted / blocked microphone)
SINGLE_WORD_COMMANDS = {"click"}  # the only one-word command; stop/cancel/dismiss are controls, handled before this
MODEL_NAME = "vosk-model-small-en-us-0.15"
WAKE = ("hey whisp", "hey wisp", "hey whisper", "hey whispy", "hey whisk", "hey wist", "hey whist", "a wisp", "hey wish")
STOP = ("stop", "cancel", "never mind", "nevermind")
ESTOP = ("emergency stop",)
DISMISS = ("dismiss", "go away")
# small-model mishearings of app names, corrected only right after "open"
APP_FIXES = {
    "crow": "chrome",
    "crome": "chrome",
    "krome": "chrome",
    "chrom": "chrome",
    "gee mail": "gmail",
    "g mail": "gmail",
    "gym in": "gmail",
    "jimmy": "gmail",
}


def model_dir() -> pathlib.Path:
    env = os.environ.get("WHISPHAND_VOSK_MODEL")
    if env:
        return pathlib.Path(env)
    base = os.environ.get("LOCALAPPDATA") or str(pathlib.Path.home() / "AppData" / "Local")
    return pathlib.Path(base) / "WhispHand" / "models" / MODEL_NAME


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s']", " ", (s or "").lower())).strip()


def split_wake(text: str) -> tuple[bool, str]:
    t = norm(text)
    for w in WAKE:
        m = re.search(r"(?:^| )" + re.escape(w) + r"(?= |$)", t)   # whole words: "hey whisp" must not match "hey whisper"
        if m:
            return True, t[m.end():].strip()
    return False, t


WAKE_GRAMMAR = ("hey wisp", "hey whisper")
# How the free decoder renders "Hey Whisp" when spoken quickly. Used ONLY to cut the wake words off the front of an
# utterance that the wake decoder already confirmed; these never wake Whisp on their own.
_LEAD = {"hey", "he", "hi", "a", "the", "hay", "hey's", "he's", "i"}


def strip_leading_wake(text: str) -> str:
    t = norm(text)
    ok, rest = split_wake(t)
    if ok:
        return rest
    words = t.split()
    if len(words) >= 2 and words[0] in _LEAD:   # "he was / hey ways / a wasp ..." = the confirmed wake words
        return " ".join(words[2:])
    return t


def control_of(text: str) -> str | None:
    t = norm(text)
    if t in ESTOP:
        return "estop"
    if t in STOP:
        return "cancel_task"
    if t in DISMISS:
        return "dismiss"
    return None


def fix_apps(text: str) -> str:
    text = (text or "").lower().strip()
    text = re.sub(r"[^\w\s]", " ", text)
    text = re.sub(r"\s+", " ", text)

    # Handle the specific Vosk misrecognition.
    text = re.sub(r"\bopen\s+gym\s+in\b", "open gmail", text)

    # Normalize application names after "open".
    pattern = r"\b(open\s+)([\w]+(?:\s+mail)?)\b"

    def replace(match: re.Match) -> str:
        prefix = match.group(1)
        app = match.group(2)
        return prefix + APP_FIXES.get(app, app)

    return re.sub(pattern, replace, text)


class LocalListener:
    def __init__(self, loop: asyncio.AbstractEventLoop, on_final: Callable[[dict], Awaitable[str]],
                 on_partial: Callable[[dict], Awaitable[str]], control: Callable[[str], Awaitable[None]],
                 wake_active: Callable[[], bool], publish_status: Callable[[str, str | None], None],
                 wake_enabled: Callable[[], bool], task_active: Callable[[], bool] = lambda: False,
                 notice: Callable[[str, str], None] | None = None) -> None:
        self._loop, self._final, self._partial, self._control = loop, on_final, on_partial, control
        self._task_active = task_active
        self._notice = notice or (lambda kind, text: None)   # UI feedback (thread-safe callable), never a log file
        self._wake_active, self._status, self._wake_enabled = wake_active, publish_status, wake_enabled
        self._q: queue.Queue[bytes] = queue.Queue(maxsize=50)   # 5 s max backlog; oldest dropped beyond that
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.state = "off"
        self.level = 0.0                     # RMS of the last block (0..1), for the UI meter and the self-test
        self.stats = {"blocks": 0, "idle_blocks": 0, "wakes": 0, "commands": 0, "controls": 0, "discarded": 0, "overruns": 0,
                      "ignored_short": 0}
        self.debug: Callable[[str, str], None] | None = None   # dev tools only (voice_check); never set by the app

    @staticmethod
    def available() -> bool:
        try:
            import sounddevice  # noqa: F401
            import vosk  # noqa: F401
        except ImportError:
            return False
        return model_dir().is_dir()

    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.running():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="whisphand-voice", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)
        self._thread = None
        self._set("off", None)

    def _set(self, state: str, detail: str | None) -> None:
        self.state = state
        self._status(state, detail)

    def _call(self, coro) -> None:
        asyncio.run_coroutine_threadsafe(coro, self._loop)

    def _on_audio(self, indata, frames, t, status) -> None:
        if status:
            self.stats["overruns"] += 1
        b = bytes(indata)
        try:
            self._q.put_nowait(b)
        except queue.Full:
            try:
                self._q.get_nowait()
                self._q.put_nowait(b)
            except (queue.Empty, queue.Full):
                pass

    def _run(self) -> None:
        try:
            import sounddevice as sd
            import vosk

            vosk.SetLogLevel(-1)
            model = vosk.Model(str(model_dir()))
        except Exception as exc:
            log.error("local speech unavailable (%s)", type(exc).__name__)
            self._set("error", "model_unavailable")
            return
        rec = vosk.KaldiRecognizer(model, SAMPLE_RATE)
        # Stage 1 (wake): a grammar-limited decoder. It can only output the wake phrase, "emergency stop" or [unk], so
        # it recognises "Hey Whisp" even when the free decoder hears "he was", without making "he was" a wake phrase.
        # It is the only decoder that runs while Whisp is idle; "emergency stop" is in its grammar so it works idle too.
        wake_rec = vosk.KaldiRecognizer(model, SAMPLE_RATE, json.dumps(list(WAKE_GRAMMAR) + list(ESTOP) + ["[unk]"]))
        try:
            stream = sd.RawInputStream(samplerate=SAMPLE_RATE, blocksize=BLOCK, channels=1, dtype="int16", callback=self._on_audio)
            stream.start()
        except Exception as exc:
            log.error("microphone could not be opened (%s)", type(exc).__name__)
            self._set("error", "mic_unavailable")
            return
        self._set("ready", "local_vosk")
        try:
            self._notice("mic", f"Listening for \"Hey Whisp\" on: {sd.query_devices(kind='input')['name']}")
        except Exception:
            pass
        silent_blocks = 0            # blocks of exact digital silence: a muted or privacy-blocked microphone
        started_at: float | None = None
        woke_this_utterance = False
        rec_on = False               # the free decoder runs only while awake (wake phrase, wake session or a task)
        preroll: deque[bytes] = deque(maxlen=PREROLL_BLOCKS)   # memory only; replayed into `rec` on a spoken wake
        try:
            while not self._stop.is_set():
                try:
                    data = self._q.get(timeout=0.3)
                except queue.Empty:
                    continue
                self.stats["blocks"] += 1
                n = len(data) // 2
                if n:
                    import array

                    a = array.array("h", data)
                    self.level = (sum(x * x for x in a[::4]) / max(1, len(a[::4]))) ** 0.5 / 32768
                    silent_blocks = silent_blocks + 1 if self.level == 0.0 else 0
                    if silent_blocks == SILENT_BLOCKS:      # ~5 s of zeros: real rooms are never exactly silent
                        self._set("error", "mic_silent")
                        self._notice("mic_error", "The microphone delivers no sound (muted, or blocked in Windows Settings > "
                                                  "Privacy > Microphone for desktop apps). Voice commands cannot work.")
                    elif silent_blocks == 0 and self.state == "error":
                        self._set("ready", "local_vosk")
                        self._notice("mic", "The microphone delivers sound again.")
                # wake stage first, on the same audio
                wake_final = wake_rec.AcceptWaveform(data)
                wake_txt = json.loads(wake_rec.Result()).get("text", "") if wake_final \
                    else json.loads(wake_rec.PartialResult()).get("partial", "")
                # Idle: the free decoder is off, so the wake decoder handles e-stop. Same rule as control_of(): the whole
                # utterance must be the phrase ("is this an emergency?" decodes as "[unk] emergency stop" and is ignored).
                if not rec_on and wake_final and wake_txt.strip() in ESTOP:
                    self.stats["controls"] += 1
                    self._call(self._control("estop"))
                woke_now = False
                if not woke_this_utterance and self._wake_enabled() and any(w in wake_txt for w in WAKE_GRAMMAR):
                    woke_this_utterance = woke_now = True
                    self.stats["wakes"] += 1
                    if self.debug:
                        self.debug("wake", wake_txt)
                    self._call(self._control("wake"))
                if not (woke_this_utterance or self._wake_active() or self._task_active()):
                    if rec_on:               # wake session over: forget everything, back to wake-only
                        rec.Reset()
                        rec_on, started_at = False, None
                    preroll.append(data)
                    self.stats["idle_blocks"] += 1
                    continue
                blocks = [data]
                if not rec_on:               # waking up: start clean, then hear the wake phrase itself again
                    rec.Reset()
                    rec_on, started_at = True, None
                    if woke_now:             # spoken wake: replay the audio that carried "Hey Whisp" (and any command)
                        blocks = [*preroll, data]
                    preroll.clear()
                for i, block in enumerate(blocks):
                    replayed = i < len(blocks) - 1   # audio from before the wake was detected
                    if rec.AcceptWaveform(block):
                        text = json.loads(rec.Result()).get("text", "")
                        if replayed and not split_wake(text)[0]:
                            continue                 # speech from before "Hey Whisp": discarded, as it was while idle
                        if text and self.debug:
                            self.debug("final", text)
                        if text:
                            self._handle_final(text, started_at or time.time(), woke_this_utterance)
                        started_at, woke_this_utterance = None, False
                        wake_rec.Reset()
                    elif replayed:
                        continue                     # no partial transcripts of pre-wake audio
                    else:
                        partial = json.loads(rec.PartialResult()).get("partial", "")
                        if partial:
                            if started_at is None:
                                started_at = time.time()
                            if not woke_this_utterance and self._wake_enabled() and split_wake(partial)[0]:
                                woke_this_utterance = True
                                self.stats["wakes"] += 1
                                self._call(self._control("wake"))
                            elif self._wake_active():
                                rest = strip_leading_wake(partial) if woke_this_utterance else split_wake(partial)[1]
                                if rest:
                                    self._call(self._partial(self._event(rest, started_at, False)))
        except Exception as exc:
            log.error("local speech loop failed (%s)", type(exc).__name__)
            self._set("error", "loop_failed")
        finally:
            stream.stop()
            stream.close()            # the microphone is released here

    def _event(self, text: str, started_at: float, final: bool) -> dict:
        now = time.time()
        return {"utterance_id": secrets.token_hex(16), "transcript": text[:500], "confidence": 0.9 if final else 0.5,
                "is_final": final, "started_at": min(started_at, now), "timestamp": now, "source": "speech_local"}

    def _handle_final(self, text: str, started_at: float, already_woke: bool) -> None:
        wake, rest = split_wake(text)
        if already_woke and not wake:   # the wake decoder confirmed it; drop the free decoder's mishearing of it
            wake, rest = True, strip_leading_wake(text)
        ctl = control_of(text) or (control_of(rest) if wake else None)
        # "emergency stop" always works; "stop"/"cancel" also work at any time while a task is running or confirming
        if ctl and (self._wake_active() or wake or ctl == "estop" or (ctl == "cancel_task" and self._task_active())):
            self.stats["controls"] += 1
            self._call(self._control(ctl))
            return
        if wake and self._wake_enabled():
            if not already_woke:
                self.stats["wakes"] += 1
                self._call(self._control("wake"))
            if len(rest.split()) >= 2 or rest in ("click", "scroll"):
                self.stats["commands"] += 1
                self._call(self._final(self._event(fix_apps(rest), started_at, True)))
            return
        if self._wake_active():
            t = norm(text)
            if len(t.split()) < 2 and t not in SINGLE_WORD_COMMANDS:
                # A lone word inside the wake window is almost always noise ("tv", "yeah"). Sending it as a command
                # ended the wake session, so the real command that followed was discarded. Show it and keep waiting.
                self.stats["ignored_short"] += 1
                self._notice("ignored", t)
                return
            self.stats["commands"] += 1
            self._call(self._final(self._event(fix_apps(t), started_at, True)))
            return
        self.stats["discarded"] += 1    # not addressed to Whisp: dropped, never logged or forwarded
