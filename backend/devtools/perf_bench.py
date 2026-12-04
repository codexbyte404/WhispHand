"""Whole-app performance benchmark (local dev tool). Runs the same measurements against any source tree, so a
baseline copy and the working tree are compared under identical conditions.

    python backend/devtools/perf_bench.py app    <tree root> <camera 0|1> <mic 0|1> [idle seconds]
    python backend/devtools/perf_bench.py gemini <tree root> [runs]
    python backend/devtools/perf_bench.py micro  <tree root>

app:    the real local app (create_local_app + uvicorn) in this process, hardware on as requested, temporary settings
        dir, TOOL_MODE=simulated, gesture control NOT armed (the mouse never moves). Reports: time to /healthz, to camera
        ready, to voice ready; idle CPU (% of one core) and RAM; camera fps, MediaPipe ms and hand-in-view ratio over the
        window; GET /api/status and WebSocket ping round trips.
gemini: N interpretation calls of one harmless command through GeminiClient with the real key; latency per call.
micro:  per-call cost of GestureRecognizer.update and CursorMapper.update on synthetic landmarks.
"""

from __future__ import annotations

import asyncio
import ctypes
import ctypes.wintypes
import json
import os
import statistics
import sys
import tempfile
import time

T0 = time.perf_counter()
MODE, ROOT = sys.argv[1], os.path.abspath(sys.argv[2])
sys.path.insert(0, ROOT)                       # the tree under test provides the `backend` package
REAL_LOCAL = os.environ.get("LOCALAPPDATA", "")


class _PMC(ctypes.Structure):
    _fields_ = [("cb", ctypes.wintypes.DWORD), ("PageFaultCount", ctypes.wintypes.DWORD)] + [
        (n, ctypes.c_size_t) for n in ("PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage",
                                       "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage")]


def rss_mb() -> float:
    pmc = _PMC()
    pmc.cb = ctypes.sizeof(_PMC)
    k32, psapi = ctypes.windll.kernel32, ctypes.windll.psapi
    k32.GetCurrentProcess.restype = ctypes.wintypes.HANDLE          # pointer-sized pseudo handle
    psapi.GetProcessMemoryInfo.argtypes = [ctypes.wintypes.HANDLE, ctypes.POINTER(_PMC), ctypes.wintypes.DWORD]
    psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb)
    return pmc.WorkingSetSize / 2**20


def med(xs):
    return round(statistics.median(xs), 2) if xs else None


def p90(xs):
    return round(sorted(xs)[int(0.9 * (len(xs) - 1))], 2) if xs else None


def out(**kw):
    print("RESULT " + json.dumps(kw), flush=True)


# ------------------------------------------------------------------------------------------------- app
async def bench_app(camera: bool, mic: bool, idle_s: float) -> None:
    tmp = tempfile.mkdtemp(prefix="whisp_perf_")
    os.environ["LOCALAPPDATA"] = tmp
    os.environ.setdefault("WHISPHAND_VOSK_MODEL", os.path.join(REAL_LOCAL, "WhispHand", "models", "vosk-model-small-en-us-0.15"))
    os.makedirs(os.path.join(tmp, "WhispHand"))
    with open(os.path.join(tmp, "WhispHand", "settings.json"), "w", encoding="utf-8") as f:
        json.dump({"camera_enabled": camera, "mic_enabled": mic, "wake_word_enabled": True, "speech_mode": "local_only"}, f)
    import threading
    import urllib.request

    from backend.execution.coordinates import set_dpi_awareness

    set_dpi_awareness()
    import uvicorn
    import websockets

    from backend.app_local import create_local_app
    from backend.config import Settings
    from backend.core import event_bus as eb

    t_import = time.perf_counter() - T0
    port = 8793
    s = Settings(_env_file=None, whisphand_mode="local", tool_mode="simulated", input_path="fusion", port=port)
    app = create_local_app(s, start_hardware=True)
    parts = app.state.parts
    tel: list[dict] = []
    parts["bus"].subscribe(eb.EVT_CURSOR_STATE, lambda p: tel.append(p))
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    th = threading.Thread(target=srv.run, daemon=True)
    th.start()
    base = f"http://127.0.0.1:{port}"
    while True:
        try:
            urllib.request.urlopen(base + "/healthz", timeout=0.5)
            break
        except Exception:
            await asyncio.sleep(0.02)
    t_ready = time.perf_counter() - T0
    t_cam = t_voice = None
    deadline = time.perf_counter() + 30
    while time.perf_counter() < deadline and ((camera and t_cam is None) or (mic and t_voice is None)):
        cam = parts["camera"]()
        if camera and t_cam is None and cam is not None and cam.status.state in ("ready", "error"):
            t_cam = (time.perf_counter() - T0, cam.status.state)
        lst = parts["listener"]() if "listener" in parts else None
        if mic and t_voice is None and lst is not None and lst.state in ("ready", "error"):
            t_voice = (time.perf_counter() - T0, lst.state)
        await asyncio.sleep(0.02)
    await asyncio.sleep(3.0)                       # settle
    tel.clear()
    c0, w0 = time.process_time(), time.perf_counter()
    await asyncio.sleep(idle_s)
    cpu = 100 * (time.process_time() - c0) / (time.perf_counter() - w0)
    ram = rss_mb()
    fps = [p["fps"] for p in tel if p.get("fps")]
    inf = [p["infer_ms"] for p in tel if p.get("infer_ms")]
    hand = sum(1 for p in tel if p.get("x") is not None) / max(1, len(tel))

    # API and WebSocket latency
    tok = parts["sessions"].issue_launch_token("dashboard")
    req = urllib.request.Request(base + "/api/session", json.dumps({"launch_token": tok}).encode(),
                                 {"Content-Type": "application/json", "Origin": base}, method="POST")
    with urllib.request.urlopen(req) as r:
        cookie = r.headers["set-cookie"].split(";")[0]
        csrf = json.loads(r.read())["csrf_token"]
    st = []
    for _ in range(100):
        t = time.perf_counter()
        urllib.request.urlopen(urllib.request.Request(base + "/api/status", headers={"Cookie": cookie, "Origin": base})).read()
        st.append(1000 * (time.perf_counter() - t))
    ws = await websockets.connect(f"ws://127.0.0.1:{port}/ws/events", origin=base, additional_headers={"Cookie": cookie})
    await ws.send(json.dumps({"type": "hello", "payload": {"csrf_token": csrf, "role": "dashboard"}}))
    rtt, ws_msgs = [], 0
    for _ in range(100):
        t = time.perf_counter()
        await ws.send(json.dumps({"type": "ping", "payload": {}}))
        while True:
            m = json.loads(await ws.recv())
            if m["type"] == "pong":
                break
            ws_msgs += 1
        rtt.append(1000 * (time.perf_counter() - t))
    # how many non-pong messages a dashboard receives per second while idle
    n, t = 0, time.perf_counter()
    try:
        while time.perf_counter() - t < 3:
            await asyncio.wait_for(ws.recv(), 3 - (time.perf_counter() - t))
            n += 1
    except (TimeoutError, asyncio.TimeoutError):
        pass
    await ws.close()
    srv.should_exit = True
    t_stop = time.perf_counter()
    while th.is_alive() and time.perf_counter() - t_stop < 15:   # lifespan shutdown: camera + mic released
        await asyncio.sleep(0.02)
    out(mode="app", camera=camera, mic=mic, import_s=round(t_import, 2), healthz_s=round(t_ready, 2),
        camera_ready_s=t_cam and round(t_cam[0], 2), camera_state=t_cam and t_cam[1],
        voice_ready_s=t_voice and round(t_voice[0], 2), voice_state=t_voice and t_voice[1],
        idle_cpu_pct=round(cpu, 1), ram_mb=round(ram), fps=med(fps), infer_ms=med(inf), hand_ratio=round(hand, 2),
        status_ms=med(st), status_p90=p90(st), ws_rtt_ms=med(rtt), ws_rtt_p90=p90(rtt), idle_ws_msgs_per_s=round(n / 3, 1),
        shutdown_s=round(time.perf_counter() - t_stop, 2))


# ---------------------------------------------------------------------------------------------- gemini
async def bench_gemini(runs: int) -> None:
    from backend.config import Settings
    from backend.llm.gemini_client import CallBudget, GeminiClient, GeminiError
    from backend.orchestrator.prompts import INTERPRET_SYSTEM, interpret_user
    from backend.security.privacy import ConsentStore, EgressGuard

    repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    s = Settings(_env_file=os.path.join(repo, ".env"), whisphand_mode="local", gemini_max_rpm=60)   # same key + model for every tree
    consent = ConsentStore()
    consent.set("transcripts_to_llm", True, None)
    g = GeminiClient(s, EgressGuard(consent))
    lat, intents, fails = [], [], 0
    for i in range(runs):
        t = time.perf_counter()
        try:
            r = await g.interpret(INTERPRET_SYSTEM, interpret_user("search for weather in Pune", None), None, CallBudget(3), with_target=False)
            lat.append(1000 * (time.perf_counter() - t))
            intents.append(r.intent)
        except GeminiError as e:
            fails += 1
            intents.append("ERR:" + e.code)
        await asyncio.sleep(1.0)
    out(mode="gemini", model=s.gemini_model, runs=runs, ok=len(lat), fails=fails, first_ms=round(lat[0]) if lat else None,
        median_ms=med(lat), min_ms=round(min(lat)) if lat else None, max_ms=round(max(lat)) if lat else None,
        intents=sorted(set(intents)))


QUALITY = [  # (command, target metadata or None, expected intent, expected tools after the grammar)
    ("search for weather in Pune", None, "search_browser", ["search_browser"]),
    ("open gmail", None, "open_app", ["open_application"]),
    ("open chrome", None, "open_app", ["open_application"]),
    ("draft an email to my professor asking for an extension", None, "compose_email", ["request_confirmation", "create_email_draft"]),
    ("send an email to bob@example.com saying I will be late", None, "compose_email", ["request_confirmation", "create_email_draft"]),
    ("reply to this", {"app": "gmail", "target_kind": "email_row", "element_text": "Rescheduling office hours"}, "reply_email", ["read_email"]),
    ("what is the meaning of life", None, "unknown", []),
]


async def bench_quality(level: str) -> None:
    from backend.config import Settings
    from backend.llm.gemini_client import CallBudget, GeminiClient, GeminiError
    from backend.orchestrator.grammar import build_plan_steps, with_confirmation
    from backend.orchestrator.prompts import INTERPRET_SYSTEM, interpret_user
    from backend.security.privacy import ConsentStore, EgressGuard

    repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    s = Settings(_env_file=os.path.join(repo, ".env"), whisphand_mode="local", gemini_max_rpm=60, breaker_failures=1000,
                 **({"gemini_thinking_level": level} if "gemini_thinking_level" in Settings.model_fields else {}))
    consent = ConsentStore()
    consent.set("transcripts_to_llm", True, None)
    g = GeminiClient(s, EgressGuard(consent))
    ok, rows, lat = 0, [], []
    for text, meta, want_intent, want_tools in QUALITY:
        t = time.perf_counter()
        try:
            r = await g.interpret(INTERPRET_SYSTEM, interpret_user(text, meta), None, CallBudget(3), with_target=meta is not None)
            lat.append(1000 * (time.perf_counter() - t))
            try:
                tools = [st.tool for st in with_confirmation(build_plan_steps(r))]
            except Exception as e:  # grammar rejection
                tools = ["GRAMMAR:" + type(e).__name__]
            # the compose grammar allows one optional open_application("gmail") step before the draft
            core = tools[1:] if want_intent == "compose_email" and tools[:1] == ["open_application"] else tools
            good = r.intent == want_intent and core == want_tools
            ok += good
            rows.append((text[:30], r.intent, tools, good))
        except GeminiError as e:
            rows.append((text[:30], "ERR:" + e.code, [], False))
        await asyncio.sleep(1.0)
    out(mode="quality", thinking_level=level or "(model default)", correct=f"{ok}/{len(QUALITY)}", median_ms=med(lat),
        rows=[f"{a} -> {b} {c} {'OK' if d else 'WRONG'}" for a, b, c, d in rows])


async def bench_gemini_ab(rounds: int) -> None:
    """Interleaved, so every variant sees the same service load. 'new client, default' = the baseline behaviour."""
    import logging

    from backend.config import Settings
    from backend.llm.gemini_client import CallBudget, GeminiClient, GeminiError
    from backend.orchestrator.prompts import INTERPRET_SYSTEM, interpret_user
    from backend.security.privacy import ConsentStore, EgressGuard

    n503 = {"n": 0}

    class _Count(logging.Handler):
        def emit(self, rec):
            if "503" in rec.getMessage() or "UNAVAILABLE" in rec.getMessage():
                n503["n"] += 1
    logging.getLogger("whisphand.llm").addHandler(_Count())
    repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    consent = ConsentStore()
    consent.set("transcripts_to_llm", True, None)

    def settings(level):
        return Settings(_env_file=os.path.join(repo, ".env"), whisphand_mode="local", gemini_max_rpm=60,
                        breaker_failures=1000, gemini_thinking_level=level)
    reused = {"default": GeminiClient(settings(""), EgressGuard(consent)), "minimal": GeminiClient(settings("minimal"), EgressGuard(consent))}
    variants = [("new client, default (baseline)", lambda: GeminiClient(settings(""), EgressGuard(consent))),
                ("reused client, default", lambda: reused["default"]),
                ("new client, minimal", lambda: GeminiClient(settings("minimal"), EgressGuard(consent))),
                ("reused client, minimal", lambda: reused["minimal"])]
    lat = {name: [] for name, _ in variants}
    errs = {name: 0 for name, _ in variants}
    for _ in range(rounds):
        for name, make in variants:
            g = make()
            t = time.perf_counter()
            try:
                await g.interpret(INTERPRET_SYSTEM, interpret_user("search for weather in Pune", None), None, CallBudget(3), with_target=False)
                lat[name].append(1000 * (time.perf_counter() - t))
            except GeminiError:
                errs[name] += 1
            await asyncio.sleep(1.5)
    out(mode="gemini_ab", rounds=rounds, http_503_retries=n503["n"],
        results={k: {"ok": len(v), "failed": errs[k], "median_ms": med(v), "min_ms": round(min(v)) if v else None,
                     "max_ms": round(max(v)) if v else None} for k, v in lat.items()})


# ----------------------------------------------------------------------------------------------- micro
def bench_micro() -> None:
    from backend.vision.cursor_controller import CursorMapper
    from backend.vision.gesture_recognizer import GestureRecognizer

    def hand(ox=0.5, oy=0.6):
        lm = [(ox, oy, 0)] * 21
        lm = list(lm)
        lm[9], lm[5] = (ox, oy - 0.2, 0), (ox, oy - 0.18, 0)
        for tip, pip, ext, dx in ((8, 6, True, 0), (12, 10, False, .03), (16, 14, False, .06), (20, 18, False, .09)):
            lm[pip], lm[tip] = (ox + dx, oy - .18, 0), (ox + dx, oy - (.32 if ext else .12), 0)
        lm[4] = (ox - .15, oy - .1, 0)
        return lm

    frames = [hand(0.4 + 0.2 * (i % 50) / 50, 0.6) for i in range(500)]
    r, m = GestureRecognizer(), CursorMapper(2880, 1920)
    t = time.perf_counter()
    for i, lm in enumerate(frames * 4):
        xy = m.update(lm[8][0], lm[8][1], i / 30)
        r.update(lm, 0.95, i / 30, xy)
    per = (time.perf_counter() - t) / 2000 * 1e6
    out(mode="micro", gesture_plus_cursor_us_per_frame=round(per, 1))


if __name__ == "__main__":
    if MODE == "app":
        asyncio.run(bench_app(sys.argv[3] == "1", sys.argv[4] == "1", float(sys.argv[5]) if len(sys.argv) > 5 else 20))
    elif MODE == "gemini":
        asyncio.run(bench_gemini(int(sys.argv[3]) if len(sys.argv) > 3 else 5))
    elif MODE == "gemini_ab":
        asyncio.run(bench_gemini_ab(int(sys.argv[3]) if len(sys.argv) > 3 else 5))
    elif MODE == "quality":
        asyncio.run(bench_quality(sys.argv[3] if len(sys.argv) > 3 else ""))
    else:
        bench_micro()
