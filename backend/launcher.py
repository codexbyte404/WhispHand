"""Start WhispHand on Windows: backend (loopback), control panel in a Chrome app window, ghost overlay (Electron).

    .venv\\Scripts\\python -m backend.launcher

One-time launch tokens are passed by URL fragment (dashboard) and environment (overlay); never written to disk.
"""

from __future__ import annotations

import os
import pathlib
import subprocess
import sys
import threading
import time
import urllib.request

from backend.execution.coordinates import set_dpi_awareness

set_dpi_awareness()  # before PyAutoGUI is imported anywhere: all coordinates are physical pixels

import uvicorn  # noqa: E402

from backend.config import ENV_FILE, Settings, enforce_startup  # noqa: E402
from backend.execution.browser import find_chrome  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
ELECTRON = ROOT / "overlay" / "node_modules" / "electron" / "dist" / "electron.exe"
_T0 = time.perf_counter()


def step(msg: str, err: bool = False) -> None:
    print(f"[whisphand {time.perf_counter() - _T0:5.1f}s] {msg}", file=sys.stderr if err else sys.stdout, flush=True)


def _stop_stale_overlays() -> int:
    """Terminate leftover ghost overlays of THIS project (same electron.exe path). A leftover keeps the global
    Ctrl+Alt+X hotkey, so the new overlay could not register the emergency-stop shortcut."""
    import ctypes
    import ctypes.wintypes as wt

    k32, psapi = ctypes.windll.kernel32, ctypes.windll.psapi
    k32.OpenProcess.restype = wt.HANDLE
    pids = (wt.DWORD * 4096)()
    needed = wt.DWORD()
    if not psapi.EnumProcesses(pids, ctypes.sizeof(pids), ctypes.byref(needed)):
        return 0
    target, stopped = str(ELECTRON).lower(), 0
    for pid in pids[: needed.value // ctypes.sizeof(wt.DWORD)]:
        h = k32.OpenProcess(0x1000 | 0x0001, False, pid)        # QUERY_LIMITED_INFORMATION | TERMINATE
        if not h:
            continue
        try:
            buf, n = ctypes.create_unicode_buffer(1024), wt.DWORD(1024)
            if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)) and buf.value.lower() == target:
                stopped += bool(k32.TerminateProcess(h, 0))
        finally:
            k32.CloseHandle(h)
    return stopped


def _kill_with_launcher(proc: subprocess.Popen) -> None:
    """Put the overlay in a Job Object that is killed when this launcher exits for ANY reason (terminal closed,
    crash), so no orphaned overlay is left behind. Only the overlay: Chrome is the user's browser."""
    import ctypes
    import ctypes.wintypes as wt

    class _Basic(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wt.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wt.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wt.DWORD), ("SchedulingClass", wt.DWORD)]

    class _Extended(ctypes.Structure):
        _fields_ = [("Basic", _Basic), ("Io", ctypes.c_uint64 * 6), ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t)]

    k32 = ctypes.windll.kernel32
    k32.CreateJobObjectW.restype = wt.HANDLE
    k32.OpenProcess.restype = wt.HANDLE
    job = k32.CreateJobObjectW(None, None)
    info = _Extended()
    info.Basic.LimitFlags = 0x2000                                    # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
    h = k32.OpenProcess(0x0100 | 0x0001, False, proc.pid)             # SET_QUOTA | TERMINATE
    ok = bool(h) and bool(k32.AssignProcessToJobObject(job, h))
    if h:
        k32.CloseHandle(h)
    if not ok:
        step("could not tie the overlay to the launcher; close it manually if the launcher is killed", err=True)
    globals()["_JOB"] = job                                           # keep the handle open for our lifetime


def _report_modules(app, timeout_s: float = 20.0) -> None:
    """After start-up: one line per hardware module once it has settled, so a failure is visible in the terminal."""
    parts = app.state.parts
    t_end = time.perf_counter() + timeout_s
    done: dict[str, str] = {}
    printed: set[str] = set()
    while time.perf_counter() < t_end and len(printed) < 3:
        cam = parts["camera"]()
        settings = parts["local_settings"]
        if "camera" not in done:
            if not settings.get("camera_enabled"):
                done["camera"] = "off (enable it in the dashboard)"
            elif cam is not None and cam.status.state in ("ready", "error"):
                done["camera"] = cam.status.state + (f" ({cam.status.detail})" if cam.status.detail else "")
        lst = parts["listener"]()
        if "voice" not in done:
            if not settings.get("mic_enabled"):
                done["voice"] = "off (enable the microphone in the dashboard)"
            elif lst is None:
                done["voice"] = "on-device listener unavailable (vosk or its model missing): browser speech is used"
            elif lst.state in ("ready", "error"):
                done["voice"] = lst.state
        if "dashboard" not in done and parts["sessions"].has_role("dashboard"):
            done["dashboard"] = "connected"
        for name, state in done.items():               # each module is reported as soon as it has settled
            if name not in printed:
                printed.add(name)
                step(f"{name}: {state}", err=not state.startswith(("ready", "off", "on-device", "connected")))
        time.sleep(0.2)
    for name, problem in (("camera", f"still starting after {timeout_s:.0f} s"), ("voice", f"still starting after {timeout_s:.0f} s"),
                          ("dashboard", "the WhispHand window did not sign in (was it closed, or did Chrome fail to open it?). "
                                        "Restart WhispHand to get a new window.")):
        if name not in printed:
            step(f"{name}: {problem}", err=True)


def _report_gemini_config(s: Settings) -> None:
    """Startup check by name only: values are never printed."""
    if ENV_FILE.is_file() and ENV_FILE.read_bytes()[:2] in (b"\xff\xfe", b"\xfe\xff"):
        print(f"WARNING: {ENV_FILE} is saved as UTF-16 and cannot be read. Save it as UTF-8.", file=sys.stderr)
    missing = [n for n, v in (("GEMINI_API_KEY", s.gemini_key_value), ("GEMINI_MODEL", s.gemini_model.strip())) if not v]
    if missing:
        where = ENV_FILE if ENV_FILE.is_file() else f"{ENV_FILE} (file not found)"
        print(f"WARNING: {', '.join(missing)} not set in {where}. Commands cannot be planned until it is set.",
              file=sys.stderr)


def main() -> int:
    s = Settings(whisphand_mode="local", tool_mode=os.environ.get("TOOL_MODE", "live"),
                 input_path=os.environ.get("INPUT_PATH", "fusion"), bind_host="127.0.0.1")
    enforce_startup(s)
    step(f"starting WhispHand (tool mode: {s.tool_mode}, input: {s.input_path})")
    _report_gemini_config(s)
    from backend.app_local import create_local_app

    base = f"http://127.0.0.1:{s.port}"
    # Another process (usually an earlier WhispHand) on the port would answer /healthz and reject this instance's
    # launch tokens with 401 ("Session could not start"). Refuse to start instead of opening a broken dashboard.
    try:
        urllib.request.urlopen(base + "/healthz", timeout=1)
        print(f"Port {s.port} is already in use, most likely by a WhispHand that is still running. Close it "
              "(Ctrl+C in its terminal, or stop its python.exe process), then start WhispHand again.", file=sys.stderr)
        return 4
    except Exception:
        pass
    app = create_local_app(s)
    sessions = app.state.parts["sessions"]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=s.port, log_level="warning"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(100):  # ready means OUR server is listening, not just that something answers on the port
        if server.started:
            break
        if not t.is_alive():
            print(f"The backend could not start on 127.0.0.1:{s.port} (see the error above).", file=sys.stderr)
            return 3
        time.sleep(0.2)
    else:
        step("backend did not start within 20 s", err=True)
        return 3
    step(f"backend ready at {base}")

    chrome = find_chrome()
    dash_token = sessions.issue_launch_token("dashboard")
    url = f"{base}/app/#launch={dash_token}"
    if chrome:
        # autoplay: the short wake / done / error sounds play without a click first
        try:
            subprocess.Popen([chrome, f"--app={url}", "--new-window", "--autoplay-policy=no-user-gesture-required"])
            step("dashboard window opened in Chrome")
        except OSError as exc:
            step(f"could not start Chrome ({type(exc).__name__}); open this one-time URL in Chrome: {url}", err=True)
    else:
        step(f"Chrome not found: open this URL in Chrome: {url}", err=True)

    overlay_proc = None
    if ELECTRON.exists():
        stale = _stop_stale_overlays()
        if stale:
            step(f"closed {stale} leftover ghost overlay process(es) from an earlier run")
        env = {**os.environ, "WHISPHAND_BASE_URL": base, "WHISPHAND_LAUNCH_TOKEN": sessions.issue_launch_token("overlay"),
               "GHOST_SIZE_PX": str(s.ghost_size_px)}
        overlay_proc = subprocess.Popen([str(ELECTRON), str(ROOT / "overlay")], env=env)
        _kill_with_launcher(overlay_proc)
        step("ghost overlay started (appears after \"Hey Whisp\")")
    else:
        step("Electron is missing: run `npm install` in overlay/. The ghost will not appear.", err=True)

    _report_modules(app)
    if overlay_proc is not None and overlay_proc.poll() is not None:
        step(f"the ghost overlay exited early (code {overlay_proc.returncode})", err=True)
    step("WhispHand is running. Press Ctrl+C here to quit. Emergency stop: Ctrl+Alt+X.")
    try:
        while t.is_alive():
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    server.should_exit = True
    if overlay_proc:
        overlay_proc.terminate()
    t.join(timeout=5)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
