"""列出当前可见窗口及其几何特征，用于设计自动识别规则。"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pinchzoom import winapi  # noqa: E402

rows = []
for hwnd, title, cls in winapi.enumerate_windows(visible_only=True):
    if not title.strip():
        continue
    left, top, right, bottom = winapi.get_window_rect(hwnd)
    w, h = right - left, bottom - top
    if w < 150 or h < 150 or w > 4000 or h > 4000:
        continue
    rows.append((w / max(1, h), w, h, cls, title))

rows.sort()
print("aspect     W     H  class                        title")
for ar, w, h, cls, title in rows:
    mark = "   <== 手机比例" if 0.38 < ar < 0.52 else ""
    print(f"{ar:>6.3f} {w:>5} {h:>5}  {cls[:26]:<26} {title[:58]}{mark}")
