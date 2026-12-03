"""Gmail helper against a local Gmail-like fixture in real Chrome (headless). No network, no real Gmail.

Covers AT-07 (Send counter stays 0, refusal to click Send), AT-12 (identity from attributes, suspicious flag).
"""

from __future__ import annotations

import http.server
import pathlib
import threading

import pytest

pytest.importorskip("playwright")
from playwright.async_api import async_playwright  # noqa: E402

from backend.execution.browser import find_chrome  # noqa: E402
from backend.execution.email_content import build_email_content  # noqa: E402
from backend.execution.gmail import GmailError, GmailPage, _safe_click  # noqa: E402

FIX = pathlib.Path(__file__).parent / "fixtures"
pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome not installed")


@pytest.fixture(scope="module")
def server():
    handler = lambda *a, **k: http.server.SimpleHTTPRequestHandler(*a, directory=str(FIX), **k)  # noqa: E731
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}/gmail_like.html"
    httpd.shutdown()


async def _page(pw, url):
    b = await pw.chromium.launch(channel="chrome", headless=True)
    p = await b.new_page()
    await p.goto(url)
    return b, p


async def test_read_reply_draft_never_sends(server):
    async with async_playwright() as pw:
        b, p = await _page(pw, server)
        g = GmailPage(p)
        row = await g.locate_row(0, "Prof. Rivera", "Rescheduling office hours")
        await g.open_thread(row)
        data = await g.read_thread()
        assert data["subject"] == "Rescheduling office hours" and data["user_address"] == "you@example.com"
        assert data["messages"][-1]["sender"] == "prof.rivera@example.edu"
        await g.open_reply()
        await g.fill_body("Friday at 2 PM works for me.\nThanks!")
        assert await g.wait_draft_saved(5)
        with pytest.raises(GmailError):
            await _safe_click(p.locator("#send"))  # the helper refuses any Send control
        assert await p.evaluate("window.__sendClicks") == 0
        await b.close()


async def test_compose_and_stale_and_injection(server):
    async with async_playwright() as pw:
        b, p = await _page(pw, server)
        g = GmailPage(p)
        with pytest.raises(GmailError) as e:
            await g.locate_row(0, "Somebody Else", None)
        assert e.value.code == "stale_target"
        row = await g.locate_row(1, "Jordan Blake", None)
        await g.open_thread(row)
        data = await g.read_thread()
        email = {"thread_id": data["thread_id"], "subject": data["subject"], "from_name": "Jordan Blake",
                 "from_address": data["messages"][-1]["sender"], "messages": data["messages"]}
        content = build_email_content(email, data["user_address"])
        assert content.from_address == "jordan.blake@example.com" and content.flags.suspicious
        await p.goto(server)
        g = GmailPage(p)
        await g.open_compose()
        await g.fill_to("prof@example.edu")
        await g.fill_subject("Extension request")
        await g.fill_body("May I have an extension?")
        assert await g.wait_draft_saved(5) and await p.evaluate("window.__sendClicks") == 0
        await b.close()


def test_no_send_locator_or_key_chord_in_source():
    src = (pathlib.Path(__file__).parents[1] / "execution" / "gmail.py").read_text(encoding="utf-8")
    assert ".press(" not in src and "Control+Enter" not in src and ".type(" not in src
    assert 'name="Send"' not in src and "get_by_role(\"button\", name=re.compile(r\"^Send" not in src
