"""BrowserSession over a dedicated persistent Chrome profile (plan 9.3). Local mode only.

- Profile: %LOCALAPPDATA%\\WhispHand\\chrome-profile. Never the user's own Chrome profile, never inside the repo.
- Setup: Chrome is started as an ORDINARY process (no automation) so the user signs in to Gmail manually once.
- Runtime: Playwright launch_persistent_context(channel="chrome", headless=False, no_viewport).
- Credentials are never read, stored or logged. Every page action is bounded and cancellable by the caller.
"""

from __future__ import annotations

import asyncio
import logging
import os
import pathlib
import subprocess
import time
from collections.abc import Awaitable, Callable

from backend.core.types import BrowserStatus
from backend.security.local_settings import data_dir

log = logging.getLogger("whisphand.browser")
REPO = pathlib.Path(__file__).resolve().parents[2]
GMAIL = "https://mail.google.com/mail/u/0/#inbox"


def profile_dir() -> pathlib.Path:
    p = (data_dir() / "chrome-profile").resolve()
    if REPO in p.parents or p == REPO:
        raise RuntimeError("profile inside repository")
    return p


def find_chrome() -> str | None:
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"), os.environ.get("LOCALAPPDATA")):
        if base:
            c = pathlib.Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe"
            if c.exists():
                return str(c)
    return None


class BrowserSession:
    def __init__(self, publish: Callable[[BrowserStatus], Awaitable[None]] | None = None) -> None:
        self._publish = publish
        self.status = BrowserStatus(state="closed" if self._profile_exists() else "not_initialized")
        self._pw = None
        self._ctx = None
        self._page = None
        self._lock = asyncio.Lock()
        self._setup_proc: subprocess.Popen | None = None
        self.last_scroll_at = 0.0

    def _profile_exists(self) -> bool:
        try:
            return (profile_dir() / "Default").exists()
        except RuntimeError:
            return False

    async def _set(self, state: str, detail: str | None = None) -> None:
        self.status = BrowserStatus(state=state, detail=detail, since=time.time(), restart_count=self.status.restart_count)  # type: ignore[arg-type]
        if self._publish:
            await self._publish(self.status)

    # -- one-time manual sign-in ----------------------------------------------------------------
    async def setup(self) -> BrowserStatus:
        if self._setup_proc and self._setup_proc.poll() is None:
            return self.status
        chrome = find_chrome()
        if not chrome:
            await self._set(self.status.state if self.status.state != "launching" else "closed", "chrome_not_found")
            return self.status
        await self.close()
        prof = profile_dir()
        prof.mkdir(parents=True, exist_ok=True)
        # an ordinary Chrome process: no remote debugging, no automation flags
        self._setup_proc = subprocess.Popen([chrome, f"--user-data-dir={prof}", "--no-first-run", "--new-window", "https://mail.google.com/"])
        await self._set("needs_login", "setup_running")
        asyncio.get_running_loop().run_in_executor(None, self._setup_proc.wait)
        return self.status

    # -- runtime ------------------------------------------------------------------------------
    async def page(self):
        async with self._lock:
            if self._setup_proc and self._setup_proc.poll() is None:
                raise BrowserUnavailable("setup_running")
            if self._page is not None and not self._page.is_closed():
                return self._page
            await self._launch()
            return self._page

    async def _launch(self) -> None:
        from playwright.async_api import async_playwright

        await self._set("launching")
        try:
            if self._pw is None:
                self._pw = await async_playwright().start()
            self._ctx = await self._pw.chromium.launch_persistent_context(
                str(profile_dir()), channel="chrome", headless=False, no_viewport=True,
                args=["--no-first-run", "--disable-session-crashed-bubble"],
            )
        except Exception as e:
            log.warning("browser launch failed: %s", type(e).__name__)
            detail = "profile_in_use" if "ProcessSingleton" in str(e) or "already" in str(e).lower() else None
            await self._set("crashed", detail)
            raise BrowserUnavailable(detail or "launch_failed") from None
        await self._ctx.add_init_script("window.addEventListener('scroll', () => { window.__whScroll = Date.now(); }, true);")
        self._ctx.on("close", lambda *_: asyncio.ensure_future(self._closed()))
        pages = self._ctx.pages
        self._page = pages[0] if pages else await self._ctx.new_page()
        await self._set("ready")

    async def _closed(self) -> None:
        self._page = None
        self._ctx = None
        if self.status.state not in ("not_initialized",):
            await self._set("closed")

    async def goto(self, url: str, timeout_s: float = 10.0):
        page = await self.page()
        await page.goto(url, timeout=timeout_s * 1000, wait_until="domcontentloaded")
        if "accounts.google.com" in page.url:
            await self._set("needs_login", "login_expired")
            raise LoginRequired()
        return page

    async def scroll_time(self) -> float:
        if self._page is None:
            return 0.0
        try:
            ms = await self._page.evaluate("window.__whScroll || 0")
            return float(ms) / 1000.0
        except Exception:
            return 0.0

    async def close(self) -> None:
        try:
            if self._ctx is not None:
                await self._ctx.close()
        except Exception:
            pass
        self._ctx = self._page = None
        if self._pw is not None:
            try:
                await self._pw.stop()
            except Exception:
                pass
            self._pw = None


class BrowserUnavailable(Exception):
    pass


class LoginRequired(Exception):
    pass
