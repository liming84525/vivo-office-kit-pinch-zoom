"""Windows 窗口相关的轻量封装（窗口枚举、标题、客户区、命中测试）。"""

from __future__ import annotations

import ctypes
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)

WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

GA_ROOT = 2

SW_SHOW = 5
SW_SHOWNORMAL = 1


def _rect_to_tuple(rect: wintypes.RECT) -> tuple[int, int, int, int]:
    return rect.left, rect.top, rect.right, rect.bottom


def get_window_text(hwnd: int) -> str:
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


def get_window_class(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def get_window_rect(hwnd: int) -> tuple[int, int, int, int]:
    rect = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    return _rect_to_tuple(rect)


def get_client_rect(hwnd: int) -> tuple[int, int, int, int]:
    rect = wintypes.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(rect))
    return _rect_to_tuple(rect)


def client_to_screen(hwnd: int, x: int, y: int) -> tuple[int, int]:
    pt = wintypes.POINT(x, y)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    return pt.x, pt.y


def screen_to_client(hwnd: int, x: int, y: int) -> tuple[int, int]:
    pt = wintypes.POINT(int(x), int(y))
    user32.ScreenToClient(hwnd, ctypes.byref(pt))
    return pt.x, pt.y


def is_window_visible(hwnd: int) -> bool:
    return bool(user32.IsWindowVisible(hwnd))


def is_window(hwnd: int) -> bool:
    return bool(user32.IsWindow(hwnd))


def get_root_window(hwnd: int) -> int:
    return int(user32.GetAncestor(hwnd, GA_ROOT) or hwnd)


def window_from_point(x: int, y: int) -> int:
    pt = wintypes.POINT(int(x), int(y))
    return int(user32.WindowFromPoint(pt) or 0)


def get_cursor_pos() -> tuple[int, int]:
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def enumerate_windows(visible_only: bool = True) -> list[tuple[int, str, str]]:
    """返回 [(hwnd, 标题, 类名), ...]。"""
    result: list[tuple[int, str, str]] = []

    def callback(hwnd, _lparam):
        if visible_only and not is_window_visible(hwnd):
            return True
        title = get_window_text(hwnd)
        cls = get_window_class(hwnd)
        if title or cls:
            result.append((int(hwnd), title, cls))
        return True

    proc = WNDENUMPROC(callback)
    user32.EnumWindows(proc, 0)
    return result


def find_windows_by_title(keywords: list[str]) -> list[tuple[int, str, str]]:
    """按标题关键字（不区分大小写）筛选窗口。"""
    keys = [k.lower() for k in keywords if k]
    if not keys:
        return []
    hits = []
    for hwnd, title, cls in enumerate_windows(visible_only=False):
        low = title.lower()
        if any(k in low for k in keys):
            hits.append((hwnd, title, cls))
    return hits


def set_foreground(hwnd: int) -> bool:
    return bool(user32.SetForegroundWindow(hwnd))
