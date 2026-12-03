"""Screen -> page coordinate mapping for the WhispHand Chrome window (plan 9.4). Windows only, ctypes only.

1. WindowFromPoint(x, y) -> root window; it must be the WhispHand Chrome window (title matches the page title).
2. Viewport rectangle = Chrome_RenderWidgetHostHWND child rect (physical px; the process is per-monitor DPI aware).
3. scale = rect.width / window.innerWidth  (OS scaling x browser zoom); page = (screen - rect.topleft) / scale.
"""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from dataclasses import dataclass


class MapError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass
class Rect:
    left: int
    top: int
    width: int
    height: int


def forward(x: int, y: int, rect: Rect, scale: float) -> tuple[float, float]:
    return (x - rect.left) / scale, (y - rect.top) / scale


def inverse(px: float, py: float, rect: Rect, scale: float) -> tuple[float, float]:
    return rect.left + px * scale, rect.top + py * scale


def _user32():
    if sys.platform != "win32":
        raise MapError("coordinate_mapping_unavailable")
    return ctypes.windll.user32


def root_window_at(x: int, y: int) -> int:
    u = _user32()
    u.WindowFromPoint.restype = wintypes.HWND
    u.WindowFromPoint.argtypes = [wintypes.POINT]
    hwnd = u.WindowFromPoint(wintypes.POINT(x, y))
    if not hwnd:
        raise MapError("unsupported_target")
    u.GetAncestor.restype = wintypes.HWND
    return u.GetAncestor(hwnd, 2) or hwnd  # GA_ROOT


def window_title(hwnd: int) -> str:
    u = _user32()
    buf = ctypes.create_unicode_buffer(512)
    u.GetWindowTextW(hwnd, buf, 512)
    return buf.value


def window_class(hwnd: int) -> str:
    u = _user32()
    buf = ctypes.create_unicode_buffer(256)
    u.GetClassNameW(hwnd, buf, 256)
    return buf.value


def render_widget_rect(root: int) -> Rect:
    u = _user32()
    found: list[int] = []
    proc_t = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(h, _):
        if window_class(h) == "Chrome_RenderWidgetHostHWND" and u.IsWindowVisible(h):
            found.append(h)
        return True

    u.EnumChildWindows(root, proc_t(cb), 0)
    if not found or u.IsIconic(root):
        raise MapError("coordinate_mapping_unavailable")
    r = wintypes.RECT()
    u.GetWindowRect(found[0], ctypes.byref(r))
    return Rect(r.left, r.top, r.right - r.left, r.bottom - r.top)


async def map_point(x: int, y: int, page) -> tuple[float, float, float, Rect]:
    """Return (page_x, page_y, scale, rect) or raise MapError."""
    root = root_window_at(x, y)
    if window_class(root) != "Chrome_WidgetWin_1":
        raise MapError("unsupported_target")
    title = await page.title()
    if title and title not in window_title(root):
        raise MapError("unsupported_target")
    rect = render_widget_rect(root)
    inner = await page.evaluate("window.innerWidth")
    if not inner or rect.width <= 0:
        raise MapError("coordinate_mapping_unavailable")
    scale = rect.width / float(inner)
    px, py = forward(x, y, rect, scale)
    if not (0 <= px < rect.width / scale and 0 <= py < rect.height / scale):
        raise MapError("target_resolution_failed")
    return px, py, scale, rect


def set_dpi_awareness() -> None:
    if sys.platform == "win32":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)  # per-monitor DPI aware
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass
