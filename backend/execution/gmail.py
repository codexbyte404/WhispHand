"""Gmail helper (plan 9.5). Whitelisted actions only. There is NO Send locator and NO keyboard shortcut anywhere.

Locators use roles and aria-labels. Non-ARIA attributes are used only for identity and are the named constants
below. Text is entered with `fill` and read back. A click helper refuses anything whose name contains "send".
"""

from __future__ import annotations

import re

SENDER_ADDRESS_ATTR = "email"            # Gmail puts the sender address in span[email]
THREAD_ID_ATTR = "data-legacy-thread-id"  # identity only
MESSAGE_ID_ATTR = "data-message-id"       # identity only
ROW_SELECTOR = '[role="main"] [role="row"]'
MESSAGE_SELECTOR = '[role="listitem"]'
_SEND_NAME = re.compile(r"\bsend\b", re.I)


class GmailError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def is_gmail(url: str) -> bool:
    return url.startswith("https://mail.google.com/") or url.startswith("http://127.0.0.1") and "gmail_like" in url


async def _safe_click(locator) -> None:
    name = ((await locator.get_attribute("aria-label")) or "") + " " + ((await locator.get_attribute("data-tooltip")) or "")
    text = (await locator.inner_text(timeout=2000)) if await locator.count() else ""
    if _SEND_NAME.search(name) or _SEND_NAME.search(text or ""):
        raise GmailError("tool_exception")  # refuse: WhispHand never clicks a Send control
    await locator.click(timeout=8000)


class GmailPage:
    def __init__(self, page) -> None:
        self.p = page

    def _check(self) -> None:
        if "accounts.google.com" in self.p.url:
            raise GmailError("login_required")
        if not is_gmail(self.p.url):
            raise GmailError("unsupported_target")

    async def open_inbox(self, url: str) -> None:
        await self.p.goto(url, timeout=10000, wait_until="domcontentloaded")
        self._check()
        await self.p.wait_for_selector(ROW_SELECTOR, timeout=10000)

    async def rows(self):
        return self.p.locator(ROW_SELECTOR)

    async def locate_row(self, row_index: int | None, sender_text: str | None, subject_text: str | None):
        self._check()
        rows = self.p.locator(ROW_SELECTOR)
        n = await rows.count()
        if row_index is None or not (0 <= row_index < n):
            raise GmailError("email_inaccessible")
        row = rows.nth(row_index)  # positional use is the email index from the resolved target, not a CSS chain
        text = " ".join((await row.inner_text(timeout=3000)).lower().split())
        for snippet in (sender_text, subject_text):
            if snippet and " ".join(snippet.lower().split()) not in text:
                raise GmailError("stale_target")
        return row

    async def open_thread(self, row) -> None:
        await row.click(timeout=8000)
        await self.p.wait_for_selector(MESSAGE_SELECTOR, timeout=10000)

    async def read_thread(self) -> dict:
        self._check()
        data = await self.p.evaluate(
            """([msgSel, addrAttr]) => {
              const items = Array.from(document.querySelectorAll(msgSel));
              const subjEl = document.querySelector('[role="main"] h2');
              const msgs = items.map(li => {
                const s = li.querySelector('[' + addrAttr + ']');
                const body = li.querySelector('[role="document"]') || li;
                return {sender: s ? s.getAttribute(addrAttr) : '', name: s ? (s.getAttribute('name') || s.textContent) : '',
                        sent_at: null, text: (body.innerText || '').trim()};
              }).filter(m => m.text);
              const acct = document.querySelector('[aria-label*="@"][aria-label*="Google Account"], [data-account-email]');
              let me = acct ? (acct.getAttribute('data-account-email') || (acct.getAttribute('aria-label').match(/[\\w.+-]+@[\\w.-]+/) || [''])[0]) : '';
              return {subject: subjEl ? subjEl.textContent.trim() : '', messages: msgs, user_address: me,
                      thread_id: (location.hash.split('/').pop() || null)};
            }""",
            [MESSAGE_SELECTOR, SENDER_ADDRESS_ATTR],
        )
        if not data.get("messages"):
            raise GmailError("email_inaccessible")
        return data

    async def open_reply(self) -> None:
        btn = self.p.get_by_role("button", name=re.compile(r"^Reply$", re.I)).first
        await _safe_click(btn)

    async def open_compose(self) -> None:
        btn = self.p.get_by_role("button", name=re.compile(r"^Compose$", re.I)).first
        await _safe_click(btn)

    async def fill_to(self, value: str) -> None:
        box = self.p.get_by_role("combobox", name=re.compile(r"^To", re.I)).last
        await box.fill(value, timeout=8000)

    async def fill_subject(self, value: str) -> None:
        box = self.p.get_by_role("textbox", name=re.compile(r"^Subject$", re.I)).last
        await box.fill(value, timeout=8000)
        if (await box.input_value()) != value:
            raise GmailError("tool_exception")

    async def fill_body(self, value: str) -> None:
        box = self.p.get_by_role("textbox", name=re.compile(r"^Message Body$", re.I)).last
        await box.fill(value, timeout=8000)
        got = (await box.inner_text(timeout=3000)).strip()
        if " ".join(got.split()) != " ".join(value.split()):
            raise GmailError("tool_exception")

    async def wait_draft_saved(self, timeout_s: float = 10.0) -> bool:
        try:
            await self.p.get_by_text(re.compile(r"^Draft saved", re.I)).first.wait_for(timeout=timeout_s * 1000)
            return True
        except Exception:
            return False
