"""Launcher start-up helpers: dashboard sign-in detection and the leftover-overlay cleanup (no windows opened)."""

from __future__ import annotations

import pathlib
import subprocess
import sys

from backend.security.local_session import LocalSessionManager


def test_has_role_is_true_only_after_the_dashboard_signed_in():
    sm = LocalSessionManager(8000)
    tok = sm.issue_launch_token("dashboard")
    assert not sm.has_role("dashboard")                 # a token alone does not mean the window opened
    assert sm.exchange(tok, "http://127.0.0.1:8000") is not None
    assert sm.has_role("dashboard") and not sm.has_role("overlay")


def test_stale_overlay_cleanup_only_matches_this_projects_electron(monkeypatch, tmp_path):
    import backend.launcher as launcher

    # a process that is NOT electron (this Python) must survive; with a path that matches nothing, nothing is stopped
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        monkeypatch.setattr(launcher, "ELECTRON", pathlib.Path(tmp_path) / "node_modules" / "electron" / "dist" / "electron.exe")
        assert launcher._stop_stale_overlays() == 0
        assert child.poll() is None
    finally:
        child.kill()
