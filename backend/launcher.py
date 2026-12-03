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
        print("backend did not start", file=sys.stderr)
        return 3

    chrome = find_chrome()
    dash_token = sessions.issue_launch_token("dashboard")
    url = f"{base}/app/#launch={dash_token}"
    if chrome:
        subprocess.Popen([chrome, f"--app={url}", "--new-window"])
    else:
        print("Chrome not found: open this URL in Chrome:", url)

    electron = ROOT / "overlay" / "node_modules" / "electron" / "dist" / "electron.exe"
    overlay_proc = None
    if electron.exists():
        env = {**os.environ, "WHISPHAND_BASE_URL": base, "WHISPHAND_LAUNCH_TOKEN": sessions.issue_launch_token("overlay"),
               "GHOST_SIZE_PX": str(s.ghost_size_px)}
        overlay_proc = subprocess.Popen([str(electron), str(ROOT / "overlay")], env=env)
    else:
        print("Electron is missing: run `npm install` in overlay/. The ghost will not appear.")

    print(f"WhispHand is running at {base}. Press Ctrl+C here to quit. Emergency stop: Ctrl+Alt+X.")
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
