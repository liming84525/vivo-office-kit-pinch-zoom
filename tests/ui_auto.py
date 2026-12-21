"""验证 GUI 里「一键开始」的完整路径：自动找设备 -> 连接 -> 自动找窗口 -> 建立映射。

弹窗被替换为空操作，避免阻塞。
"""

from __future__ import annotations

import os
import sys
from tkinter import messagebox

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

messagebox.showinfo = lambda *a, **k: None      # noqa: E731
messagebox.showwarning = lambda *a, **k: None   # noqa: E731
messagebox.showerror = lambda *a, **k: None     # noqa: E731

from pinchzoom.ui import PinchZoomApp  # noqa: E402


def main() -> int:
    app = PinchZoomApp()
    app.root.after(300, app._auto_start)
    app.root.after(9000, app._on_close)
    app.root.mainloop()

    ok = True
    if app.injector is None:
        print("[FAIL] 控制通道未建立")
        ok = False
    else:
        print("[OK] 控制通道已建立")
    if app.target_hwnd is None:
        print("[FAIL] 投屏窗口未自动识别")
        ok = False
    else:
        title = app.var_target.get()
        print(f"[OK] 自动识别到投屏窗口: {title}")
    if app.mapper is None:
        print("[FAIL] 坐标映射未建立")
        ok = False
    else:
        print(f"[OK] 映射已建立: 画面矩形 {app.mapper.content.as_tuple()}")
    print("ALL OK" if ok else "RESULT: FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
