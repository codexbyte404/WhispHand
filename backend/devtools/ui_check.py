"""Control-panel UI check (local dev tool): the real local app + the real panel in headless Chrome.

Signs in with a launch token like the launcher does, then drives real state changes (wake, dismiss, a typed command
with scripted Gemini and simulated tools, approval) and captures screenshots of the panel only (no desktop), plus
JS errors. Screenshots go to %TEMP%\\whisp_ui_*.png and should be deleted after viewing.

    .\\.venv\\Scripts\\python.exe -m backend.devtools.ui_check
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time

_TMP = tempfile.mkdtemp(prefix="whisp_ui_")
os.environ["LOCALAPPDATA"] = _TMP

import uvicorn  # noqa: E402

from backend.app_local import create_local_app  # noqa: E402
from backend.config import Settings  # noqa: E402

PORT = 8794


async def scripted(system, user, model, timeout):
    if model.__name__ == "LlmInterpretation":
        return json.dumps({"intent": "compose_email", "goal": "Draft an email to the professor", "clarification": None,
                           "steps": [{"action": "Create the draft", "tool": "create_email_draft", "to": "prof@example.edu",
                                      "subject": "Extension request", "body": "Dear Professor,\n\nCould I have a short extension?\n\nThank you."}]})
    return json.dumps({"body": "Thanks!"})


def wait_js(page, expr: str, timeout: int = 10000) -> None:
    t0 = time.monotonic()
    while not page.evaluate(expr):
        if time.monotonic() - t0 > timeout / 1000:
            raise TimeoutError(expr)
        time.sleep(0.1)


def main() -> int:
    from playwright.sync_api import sync_playwright

    s = Settings(_env_file=None, whisphand_mode="local", tool_mode="simulated", input_path="fusion", port=PORT,
                 gemini_api_key="scripted", gemini_model="scripted")
    app = create_local_app(s, transport=scripted, start_hardware=False)
    parts = app.state.parts
    parts["consent"].set("transcripts_to_llm", True, None)
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning"))
    threading.Thread(target=srv.run, daemon=True).start()
    while not srv.started:
        time.sleep(0.1)
    shots, errors = [], []
    out = tempfile.gettempdir()
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", headless=True)
        # bypass_csp: only so Playwright's polling helpers can run; the page itself is unchanged
        page = b.new_page(viewport={"width": 1100, "height": 820}, device_scale_factor=1, bypass_csp=True)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "Failed to load resource" not in m.text else None)
        page.on("response", lambda r: errors.append(f"HTTP {r.status} {r.url}") if r.status >= 400 and not r.url.endswith("/favicon.ico") else None)
        page.goto(f"http://127.0.0.1:{PORT}/app/#launch={parts['sessions'].issue_launch_token('dashboard')}")
        wait_js(page, "document.getElementById('conn').textContent === 'Connected'", timeout=10000)

        def snap(name, wait_state=None):
            if wait_state:
                wait_js(page, f"document.getElementById('hero').dataset.state === '{wait_state}'", timeout=10000)
            page.wait_for_timeout(700)
            path = os.path.join(out, f"whisp_ui_{name}.png")
            page.screenshot(path=path)
            st = page.evaluate("[document.getElementById('hero').dataset.state, document.getElementById('micLabel').textContent,"
                               " document.getElementById('voiceState').textContent]")
            shots.append((name, path, st))

        snap("idle")
        page.click("#wakeBtn")
        snap("listening", "listening")
        page.click("#wakeBtn")                     # second click dismisses
        snap("dismissed", "idle")
        page.fill("#typedText", "draft an email to my professor asking for an extension")
        page.click("#typed button[type=submit]")
        page.wait_for_selector("#permModal:not([hidden])", timeout=10000)
        snap("confirming", "confirming")
        page.click("#permApprove")
        snap("success", "success")
        page.set_viewport_size({"width": 400, "height": 760})
        snap("narrow")
        b.close()
    srv.should_exit = True
    for name, path, st in shots:
        print(f"{name:10} state={st[0]!r:13} mic={st[1]!r:24} caption={st[2]!r}  -> {path}")
    print("JS errors:", errors or "none")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
