"""全局低级鼠标钩子：捕捉 Ctrl + 滚轮，用于在投屏窗口上直接缩放。

用 WH_MOUSE_LL 低级钩子（不需要管理员权限），钩子跑在独立线程 + 自己的消息循环里。
回调里只做「取数据 + 塞队列」，真正的注入动作交给注入线程。
"""

from __future__ import annotations

import ctypes
import threading
from ctypes import wintypes
from typing import Callable

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WH_MOUSE_LL = 14
WM_MOUSEWHEEL = 0x020A
WM_QUIT = 0x0012
VK_CONTROL = 0x11
VK_LCONTROL = 0xA2
VK_RCONTROL = 0xA3

HC_ACTION = 0


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", wintypes.POINT),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_longlong, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

# 显式声明签名，避免 64 位下参数被截断
user32.SetWindowsHookExW.argtypes = [wintypes.INT, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = wintypes.HANDLE
user32.CallNextHookEx.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = ctypes.c_longlong
user32.UnhookWindowsHookEx.argtypes = [wintypes.HANDLE]
user32.UnhookWindowsHookEx.restype = wintypes.BOOL
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short


class MouseWheelHook:
    """监听 Ctrl + 滚轮。

    on_wheel 回调签名: (screen_x, screen_y, delta) -> bool
    返回 True 表示「吃掉这个滚轮事件」（不再传给投屏软件）。
    """

    def __init__(self, on_wheel: Callable[[int, int, int], bool]):
        self.on_wheel = on_wheel
        self._thread: threading.Thread | None = None
        self._thread_id: int | None = None
        self._hook_proc = None
        self._hook_handle = None
        self._ready = threading.Event()

    # -- 启停 -------------------------------------------------------------
    def start(self) -> None:
        if self._thread is not None:
            return
        self._ready.clear()
        self._error: Exception | None = None
        self._thread = threading.Thread(target=self._thread_main, name="mouse-wheel-hook", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=5)
        if self._error is not None:
            self._thread = None
            raise self._error

    def stop(self) -> None:
        if self._thread_id is not None:
            user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
        if self._thread is not None:
            self._thread.join(timeout=3)
            self._thread = None
            self._thread_id = None

    # -- 钩子线程 ---------------------------------------------------------
    def _thread_main(self) -> None:
        kernel32.SetThreadDescription(0, "PinchZoomHook") if hasattr(kernel32, "SetThreadDescription") else None
        self._thread_id = ctypes.windll.kernel32.GetCurrentThreadId()

        def hook_proc(n_code, w_param, l_param):
            if n_code == HC_ACTION and w_param == WM_MOUSEWHEEL:
                try:
                    return self._handle_wheel(l_param)
                except Exception:
                    return user32.CallNextHookEx(self._hook_handle, n_code, w_param, l_param)
            return user32.CallNextHookEx(self._hook_handle, n_code, w_param, l_param)

        self._hook_proc = HOOKPROC(hook_proc)
        try:
            # 低级鼠标钩子的回调就在本进程里执行，hmod 传 NULL 即可
            self._hook_handle = user32.SetWindowsHookExW(
                WH_MOUSE_LL, self._hook_proc, None, 0
            )
        except Exception as exc:
            self._error = exc
            self._ready.set()
            return
        if not self._hook_handle:
            self._error = ctypes.WinError(ctypes.get_last_error())
            self._ready.set()
            return

        self._ready.set()

        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        if self._hook_handle:
            user32.UnhookWindowsHookEx(self._hook_handle)
            self._hook_handle = None

    def _handle_wheel(self, l_param) -> int:
        if not (user32.GetAsyncKeyState(VK_CONTROL) & 0x8000):
            return user32.CallNextHookEx(self._hook_handle, HC_ACTION, WM_MOUSEWHEEL, l_param)

        data = ctypes.cast(l_param, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
        raw = (data.mouseData >> 16) & 0xFFFF
        delta = raw - 0x10000 if raw & 0x8000 else raw
        if delta == 0:
            return user32.CallNextHookEx(self._hook_handle, HC_ACTION, WM_MOUSEWHEEL, l_param)

        consumed = False
        try:
            consumed = bool(self.on_wheel(int(data.pt.x), int(data.pt.y), int(delta)))
        except Exception:
            consumed = False
        if consumed:
            return 1  # 吃掉事件，避免投屏软件自己再滚动一次
        return user32.CallNextHookEx(self._hook_handle, HC_ACTION, WM_MOUSEWHEEL, l_param)
