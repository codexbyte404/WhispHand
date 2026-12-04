"""Real OS input check (local dev tool): the app's PyAutoGuiMouse drives the real Windows cursor against a local test
page in its own Chrome window, and the page reports what it actually received. Clicks land only on that page.

Checks: cursor moves in all four directions (OS cursor position read back), a click lands on the target button,
wheel scroll down and up move the page, and a spoken-style double click registers. Takes ~10 s; the mouse moves.

    .\\.venv\\Scripts\\python.exe -m backend.devtools.os_input_check
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import sys
import tempfile
import time

from backend.execution.coordinates import set_dpi_awareness

set_dpi_awareness()

from backend.vision.cursor_controller import PyAutoGuiMouse  # noqa: E402

PAGE = """<!doctype html><meta charset=utf-8><title>WhispHand input check</title>
<style>body{margin:0;font:16px sans-serif;background:#1a1426;color:#eee} #b{position:fixed;left:200px;top:150px;width:240px;height:120px}
#tall{height:5000px}</style>
<button id=b>target</button><div id=tall></div><script>
window.clicks = 0; window.dbl = 0; window.lastMove = null;
document.getElementById('b').onclick = () => window.clicks++;
document.getElementById('b').ondblclick = () => window.dbl++;
addEventListener('mousemove', e => window.lastMove = [e.clientX, e.clientY]);
window.downs = []; addEventListener('mousedown', e => window.downs.push([e.clientX, e.clientY, e.target.id || e.target.tagName]));
</script>"""


def cursor():
    pt = ctypes.wintypes.POINT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def main() -> int:
    from playwright.sync_api import sync_playwright

    m = PyAutoGuiMouse()
    w, h = m.size()
    print("screen (physical):", (w, h))
    ok_all = True

    def check(name, ok, detail=""):
        nonlocal ok_all
        ok_all &= bool(ok)
        print(f"[{'PASS' if ok else 'FAIL'}] {name}  {detail}")

    # 1. directions: the OS cursor goes exactly where commanded
    m.move(w // 2, h // 2)
    c0 = cursor()
    for name, (dx, dy) in {"right": (300, 0), "left": (-300, 0), "down": (0, 300), "up": (0, -300)}.items():
        m.move(w // 2 + dx, h // 2 + dy)
        c = cursor()
        check(f"cursor moves {name}", (c[0] - c0[0], c[1] - c0[1]) == (dx, dy), f"OS cursor {c}")

    # 2. speed of one move call (the camera loop calls this every frame)
    t = time.perf_counter()
    for i in range(200):
        m.move(w // 2 + (i % 50), h // 2)
    per = (time.perf_counter() - t) / 200 * 1000
    check("move call cost < 1 ms", per < 1.0, f"{per:.3f} ms per move")

    with tempfile.TemporaryDirectory() as prof, sync_playwright() as p:
        # no_viewport: keep Chrome's real devicePixelRatio (Playwright otherwise emulates 1.0 and client coords lie)
        ctx = p.chromium.launch_persistent_context(prof, channel="chrome", headless=False, no_viewport=True,
                                                   args=["--window-position=0,0", "--window-size=900,700"])
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.route("http://127.0.0.1:8764/**", lambda r: r.fulfill(status=200, content_type="text/html", body=PAGE))
        page.goto("http://127.0.0.1:8764/")
        page.bring_to_front()
        time.sleep(1.0)
        time.sleep(1.5)
        dpr = page.evaluate("devicePixelRatio")
        # client -> screen from the window geometry (CSS px): side borders split evenly, the rest of the height is chrome
        g = page.evaluate("[screenX, screenY, outerWidth, outerHeight, innerWidth, innerHeight]")
        border = (g[2] - g[4]) / 2
        off = (g[0] + border, g[1] + (g[3] - g[5]) - border)
        probe, cm = None, g
        bx, by = page.evaluate("(() => { const r = document.getElementById('b').getBoundingClientRect(); return [r.x + r.width/2, r.y + r.height/2]; })()")
        target = (int((bx + off[0]) * dpr), int((by + off[1]) * dpr))
        u = ctypes.windll.user32
        hwnd = u.FindWindowW(None, "WhispHand input check - Google Chrome") or u.FindWindowW(None, "WhispHand input check")
        if hwnd:   # topmost for the duration of the test (needs no foreground rights); undone below
            u.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
            time.sleep(0.5)

        def under(pt):
            h = u.WindowFromPoint(ctypes.wintypes.POINT(*pt))
            root = u.GetAncestor(h, 2)
            buf = ctypes.create_unicode_buffer(256)
            u.GetWindowTextW(root, buf, 256)
            return buf.value
        print("   window under the target point:", repr(under(target)), "| test window found:", bool(hwnd))
        scroll_pt = (int((600 + off[0]) * dpr), int((450 + off[1]) * dpr))
        if not under(target).startswith("WhispHand input check") or not under(scroll_pt).startswith("WhispHand input check"):
            check("test window is on top (refusing to click into another window)", False)
            ctx.close()
            return 1
        m.move(*target)
        time.sleep(0.1)
        m.click(*target)
        time.sleep(0.3)
        check("pinch-style click lands on the target button", page.evaluate("window.clicks") == 1,
              f"clicks={page.evaluate('window.clicks')} target(client)={[round(bx), round(by)]} mousedowns={page.evaluate('window.downs')} "
              f"probe={probe} lastMove={cm} dpr={dpr}")
        m.click(*target)
        m.click(*target)
        time.sleep(0.4)
        check("'open this' double click registers", page.evaluate("window.dbl") >= 1, f"dblclicks={page.evaluate('window.dbl')}")
        m.move(*scroll_pt)
        for _ in range(6):
            m.scroll(-6)
            time.sleep(0.05)
        time.sleep(0.6)
        down = page.evaluate("scrollY")
        check("scroll down moves the page", down > 0, f"scrollY={down}")
        for _ in range(3):
            m.scroll(6)
            time.sleep(0.05)
        time.sleep(0.6)
        up = page.evaluate("scrollY")
        check("scroll up moves the page back", up < down, f"scrollY={up}")
        if hwnd:
            u.SetWindowPos(hwnd, -2, 0, 0, 0, 0, 0x0001 | 0x0002)   # not topmost any more
        ctx.close()
    m.move(w // 2, h // 2)
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
