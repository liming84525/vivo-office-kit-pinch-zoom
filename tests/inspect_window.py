"""细看候选投屏窗口的客户区几何，用于设计自动识别与自动标定规则。"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pinchzoom import winapi  # noqa: E402

TARGETS = ["手机投屏", "vivoScreen"]


def describe(hwnd: int) -> str:
    wl, wt, wr, wb = winapi.get_window_rect(hwnd)
    cl, ct, cr, cb = winapi.get_client_rect(hwnd)
    cw, ch = cr - cl, cb - ct
    ox, oy = winapi.client_to_screen(hwnd, 0, 0)
    title = winapi.get_window_text(hwnd)
    cls = winapi.get_window_class(hwnd)
    phone_ar = 1260 / 2800
    win_ar = cw / max(1, ch)
    lines = [
        f"窗口   {title!r}  class={cls}  hwnd=0x{hwnd:X}",
        f"  外框 {wr - wl}x{wb - wt}  客户区 {cw}x{ch}  客户区左上屏幕坐标 ({ox},{oy})",
        f"  客户区宽高比 {win_ar:.4f}   手机宽高比 {phone_ar:.4f}   差 {abs(win_ar - phone_ar):.4f}",
    ]
    if win_ar > phone_ar:
        # 画面按宽度适配 -> 上下留黑边
        h = cw / phone_ar
        lines.append(f"  => 等比适配: 画面 {cw:.0f}x{h:.0f}，上下各留 {(ch - h) / 2:.0f}px 黑边")
    else:
        w = ch * phone_ar
        lines.append(f"  => 等比适配: 画面 {w:.0f}x{ch}，左右各留 {(cw - w) / 2:.0f}px 黑边")
    return "\n".join(lines)


def main() -> int:
    for hwnd, title, _cls in winapi.enumerate_windows(visible_only=True):
        if title in TARGETS:
            print(describe(hwnd))
            print("-" * 60)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
