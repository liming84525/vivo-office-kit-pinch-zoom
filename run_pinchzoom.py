"""PinchZoom 的独立入口脚本（PyInstaller 打包用）。

与 `python -m pinchzoom` 的区别：
  - 用绝对导入，冻结成 exe 后依然可用
  - GUI 模式下自动隐藏黑色控制台窗口；带子命令时保留控制台以便看输出
  - 崩溃时把堆栈写到 %APPDATA%\\PinchZoom\\error.log，并弹窗提示
"""

from __future__ import annotations

import os
import sys
import traceback


def _hide_console() -> None:
    """GUI 模式下隐藏控制台窗口（PyInstaller 以 --console 打包时需要）。

    只有当这个进程**独占**控制台时才隐藏：双击启动会分配一个新控制台（该隐藏）；
    而从 PowerShell/cmd 里启动时控制台是共享的（隐藏会把用户的终端一起关掉）。
    """
    if os.name != "nt":
        return
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.windll.kernel32
        user32 = ctypes.windll.user32

        pid = kernel32.GetCurrentProcessId()
        pids = (wintypes.DWORD * 16)()
        count = kernel32.GetConsoleProcessList(pids, 16)
        if count <= 1:
            hwnd = kernel32.GetConsoleWindow()
            if hwnd:
                user32.ShowWindow(hwnd, 0)  # SW_HIDE
    except Exception:
        pass


def _log_error(exc: BaseException) -> str:
    """把异常写到日志文件，返回日志路径。"""
    try:
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
        log_dir = os.path.join(base, "PinchZoom")
        os.makedirs(log_dir, exist_ok=True)
        path = os.path.join(log_dir, "error.log")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(traceback.format_exc())
        return path
    except Exception:
        return ""


def _show_error(message: str) -> None:
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, message, "PinchZoom", 0x10)
    except Exception:
        print(message)


def main() -> int:
    # 带子命令时保留控制台；纯 GUI 模式隐藏它
    if len(sys.argv) <= 1:
        _hide_console()

    from pinchzoom.__main__ import main as run

    try:
        return run(sys.argv[1:])
    except SystemExit:
        raise
    except BaseException as exc:  # noqa: BLE001 - 兜底，别让 exe 静默退出
        path = _log_error(exc)
        _show_error(
            "PinchZoom 运行出错。\n\n"
            f"{exc}\n\n"
            + (f"详细日志：\n{path}" if path else "")
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
