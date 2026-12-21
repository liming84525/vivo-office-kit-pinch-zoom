"""开发期检查：全局鼠标钩子能否安装、Ctrl+滚轮能否被正确识别。

需要在有桌面会话的 Windows 上运行：
    python tests/hook_check.py
"""

from __future__ import annotations

import ctypes
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pinchzoom.winhook import MSLLHOOKSTRUCT, MouseWheelHook  # noqa: E402

user32 = ctypes.WinDLL("user32")
KEYEVENTF_KEYUP = 0x0002
VK_CONTROL = 0x11


def press_ctrl(down: bool) -> None:
    user32.keybd_event(VK_CONTROL, 0, 0 if down else KEYEVENTF_KEYUP, 0)


def make_wheel(x: int, y: int, delta: int) -> MSLLHOOKSTRUCT:
    data = MSLLHOOKSTRUCT()
    data.pt.x = x
    data.pt.y = y
    data.mouseData = (delta & 0xFFFF) << 16
    return data


def main() -> int:
    seen: list[tuple[int, int, int]] = []

    def on_wheel(x, y, delta):
        seen.append((x, y, delta))
        return True

    hook = MouseWheelHook(on_wheel)
    hook.start()
    print("钩子安装: OK")

    data = make_wheel(120, 240, 120)
    l_param = ctypes.addressof(data)

    press_ctrl(True)
    consumed = hook._handle_wheel(l_param)
    press_ctrl(False)
    not_consumed = hook._handle_wheel(l_param)

    hook.stop()

    ok = True
    if consumed != 1:
        print(f"[FAIL] 按住 Ctrl 时应吞掉滚轮, 实际={consumed}")
        ok = False
    else:
        print("[OK] 按住 Ctrl 时吞掉滚轮")

    if not_consumed == 1:
        print("[FAIL] 未按 Ctrl 时不应吞掉滚轮")
        ok = False
    else:
        print("[OK] 未按 Ctrl 时放行滚轮")

    if len(seen) != 1:
        print(f"[FAIL] 回调应触发 1 次, 实际 {len(seen)} 次")
        ok = False
    else:
        x, y, delta = seen[0]
        if (x, y, delta) != (120, 240, 120):
            print(f"[FAIL] 回调参数不对: {(x, y, delta)}")
            ok = False
        else:
            print("[OK] 回调参数正确 (x, y, delta)")

    print("ALL OK" if ok else "RESULT: FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
