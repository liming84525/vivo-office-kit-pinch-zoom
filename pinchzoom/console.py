"""让命令行输出在任何控制台编码下都不崩。

Windows 控制台默认用 ANSI 代码页（中文系统 cp936、英文系统 cp1252），
Python 的 stdout 会继承它，于是打印中文时可能抛 UnicodeEncodeError。
这里统一把控制台切到 UTF-8，并给流加上 errors="replace" 兜底。
"""

from __future__ import annotations

import os
import sys


def enable_utf8_console() -> None:
    """把 stdout/stderr 切到 UTF-8 输出；任何一步失败都不影响主流程。"""
    if os.name == "nt":
        try:
            import ctypes

            ctypes.windll.kernel32.SetConsoleOutputCP(65001)
        except Exception:
            pass

    for stream in (sys.stdout, sys.stderr):
        try:
            if stream is None:
                continue
            enc = (getattr(stream, "encoding", "") or "").lower().replace("-", "")
            if enc in ("utf8", "utf8mb4"):
                stream.reconfigure(errors="replace")
            else:
                stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            # 老版本 Python 或特殊流，忽略即可（输出可能仍是本地编码）
            pass
