"""A/B benchmark of LocalListener CPU use (local dev tool). Same real Vosk model, same audio, two listener versions.

Part 1 (file): a synthetic 1-minute session (silence with low noise, speech NOT addressed to Whisp, then
"Hey Whisp, open Chrome." and "Emergency stop.") is fed block by block through each version's real _run loop
(the microphone is replaced by a stub). Reports CPU seconds per minute of audio, and the commands and controls each
version produced, so a speed-up that changes behaviour is visible.
Part 2 (live): each version listens to the real microphone for N idle seconds; reports % of one CPU core.

    .\\.venv\\Scripts\\python.exe -m backend.devtools.listener_bench <path to old local_listener.py> [live seconds]
Audio is synthesized or captured in memory only; nothing is written except the temporary TTS clips (deleted).
"""

from __future__ import annotations

import array
import asyncio
import importlib.util
import os
import random
import subprocess
import sys
import tempfile
import time
import types
import wave

SR = 16000
SEGMENTS = [("sil", 4), ("say", "The weather is nice today and we should go for a long walk by the river."), ("sil", 3),
            ("say", "Search for cats and dogs."), ("sil", 25), ("say", "Hey Whisp, open Chrome."), ("sil", 4),
            ("say", "Emergency stop."), ("sil", 4)]


def tts(text: str, path: str) -> None:
    ps = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
          "$f = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, "
          f"[System.Speech.AudioFormat.AudioChannel]::Mono); $s.SetOutputToWaveFile('{path}', $f); $s.Speak('{text}'); $s.Dispose()")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True)


def build_audio() -> bytes:
    rnd = random.Random(7)
    out = array.array("h")
    with tempfile.TemporaryDirectory() as d:
        for i, (kind, arg) in enumerate(SEGMENTS):
            if kind == "sil":
                out.extend(rnd.randint(-60, 60) for _ in range(int(arg * SR)))
            else:
                p = os.path.join(d, f"s{i}.wav")
                tts(arg, p)
                with wave.open(p) as w:
                    a = array.array("h", w.readframes(w.getnframes()))
                out.extend(int(x * 0.6) for x in a)
    return out.tobytes()


def load(path: str, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _Stub:
    def __init__(self, **kw):
        pass

    def start(self):
        pass

    stop = close = start


async def run_file(mod, audio: bytes, block: int) -> dict:
    loop = asyncio.get_running_loop()
    finals, controls, session = [], [], {"on": False}

    async def on_final(ev):
        finals.append(ev["transcript"])
        session["on"] = False
        return "forwarded"

    async def on_partial(ev):
        return "relayed"

    async def control(a):
        controls.append(a)
        if a == "wake":
            session["on"] = True

    real_sd = sys.modules.get("sounddevice")
    sys.modules["sounddevice"] = types.SimpleNamespace(RawInputStream=_Stub)
    try:
        lst = mod.LocalListener(loop, on_final, on_partial, control, lambda: session["on"], lambda *a: None, lambda: True)
        lst.start()
        while lst.state != "ready":
            await asyncio.sleep(0.05)
        blocks = [audio[i:i + 2 * block] for i in range(0, len(audio) - 2 * block + 1, 2 * block)]
        c0 = time.process_time()
        for b in blocks:
            while lst._q.qsize() > 40:
                await asyncio.sleep(0.001)
            lst._q.put(b)
        while lst.stats["blocks"] < len(blocks):
            await asyncio.sleep(0.005)
        cpu = time.process_time() - c0
        await asyncio.sleep(0.3)
        lst.stop()
    finally:
        if real_sd is not None:
            sys.modules["sounddevice"] = real_sd
        else:
            sys.modules.pop("sounddevice", None)   # the live part must import the real module
    secs = len(blocks) * block / SR
    return {"cpu_s": cpu, "audio_s": secs, "finals": finals, "controls": controls, "stats": dict(lst.stats)}


async def run_live(mod, seconds: float) -> dict:
    loop = asyncio.get_running_loop()

    async def nothing(*a):
        return "x"

    lst = mod.LocalListener(loop, nothing, nothing, nothing, lambda: False, lambda *a: None, lambda: True)
    lst.start()
    while lst.state not in ("ready", "error"):
        await asyncio.sleep(0.05)
    await asyncio.sleep(1.0)                    # let the model warm up
    c0, t0 = time.process_time(), time.perf_counter()
    await asyncio.sleep(seconds)
    cpu, wall = time.process_time() - c0, time.perf_counter() - t0
    state = lst.state                           # before stop(), which sets "off"
    lst.stop()
    return {"pct_core": 100 * cpu / wall, "stats": dict(lst.stats), "state": state}


async def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    before = load(sys.argv[1], "listener_before")
    after = load(os.path.join(os.path.dirname(__file__), "..", "voice", "local_listener.py"), "listener_after")
    live_s = float(sys.argv[2]) if len(sys.argv) > 2 else 20
    print("building the synthetic session audio ...")
    audio = build_audio()
    print(f"audio: {len(audio) / 2 / SR:.1f} s, {sum(1 for k, _ in SEGMENTS if k == 'sil')} silent stretches, 4 utterances\n")
    print("Part 1: identical audio through each version (CPU seconds per minute of audio = % of a core x 0.6)")
    res = {}
    for name, mod in (("before", before), ("after", after)):
        r = await run_file(mod, audio, after.BLOCK)
        res[name] = r
        per_min = r["cpu_s"] / r["audio_s"] * 60
        print(f"  {name:6}: {per_min:5.1f} CPU-s per audio minute  (~{per_min / 60 * 100:4.1f}% of one core in real time)"
              f" | commands {r['finals']} | controls {r['controls']} | idle blocks {r['stats'].get('idle_blocks', '-')}")
    same = res["before"]["finals"] == res["after"]["finals"] and res["before"]["controls"] == res["after"]["controls"]
    print(f"  same commands and controls: {same}")
    print(f"\nPart 2: live microphone, {live_s:.0f} s idle each (keep the room quiet; do not say 'Hey Whisp')")
    for name, mod in (("before", before), ("after", after)):
        r = await run_live(mod, live_s)
        print(f"  {name:6}: {r['pct_core']:5.1f}% of one core | state {r['state']} | blocks {r['stats']['blocks']}"
              f" | idle blocks {r['stats'].get('idle_blocks', '-')} | wakes {r['stats']['wakes']}")
    return 0 if same else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
