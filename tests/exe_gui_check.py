"""验证打包后的 exe 能正常启动 GUI（并能优雅退出）。"""

from __future__ import annotations

import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pinchzoom import winapi  # noqa: E402

EXE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "dist", "PinchZoom.exe")
TITLE = "投屏双指缩放助手"


def find_window() -> tuple[int, str] | None:
    for hwnd, title, cls in winapi.enumerate_windows(visible_only=True):
        if TITLE in title:
            return hwnd, title
    return None


def main() -> int:
    if not os.path.isfile(EXE):
        print(f"[FAIL] 找不到 {EXE}")
        return 2

    proc = subprocess.Popen([EXE], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print(f"已启动 exe, pid={proc.pid}")

    found = None
    for _ in range(20):
        time.sleep(0.5)
        if proc.poll() is not None:
            print(f"[FAIL] exe 提前退出，返回码 {proc.returncode}")
            return 2
        found = find_window()
        if found:
            break

    ok = True
    if found:
        hwnd, title = found
        left, top, right, bottom = winapi.get_window_rect(hwnd)
        print(f"[OK] GUI 窗口已出现: {title!r}  位置 ({left},{top})  大小 {right-left}x{bottom-top}")
    else:
        print("[FAIL] 没有找到 GUI 窗口")
        ok = False

    if proc.poll() is None:
        print("[OK] 进程仍在运行")
    else:
        print(f"[FAIL] 进程已退出，返回码 {proc.returncode}")
        ok = False

    proc.terminate()
    try:
        proc.wait(timeout=10)
        print("[OK] 正常退出")
    except subprocess.TimeoutExpired:
        proc.kill()
        print("[WARN] 终止超时，已强杀")

    print("ALL OK" if ok else "RESULT: FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
