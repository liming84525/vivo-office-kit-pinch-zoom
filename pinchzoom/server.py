"""在手机上拉起 scrcpy server（仅控制通道），并建立 PC 侧的控制连接。

手机端只会多出一个临时文件 /data/local/tmp/scrcpy-server.jar：
  - 由 adb push 写入（不是安装 APK）
  - server 以 cleanup=true 启动，进程结束时自动删除自身
"""

from __future__ import annotations

import random
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

from .adbutil import Adb, AdbError
from .protocol import ControlConnection

SERVER_VERSION = "3.1"
DEVICE_SERVER_PATH = "/data/local/tmp/scrcpy-server.jar"

_FORWARD_PORT_RE = re.compile(r"^(\d+)\s*$")


class ServerError(RuntimeError):
    pass


class ScrcpyServerSession:
    """管理一次 scrcpy-server 生命周期 + 一条控制通道。"""

    def __init__(self, adb: Adb, server_local_path: str | Path):
        self.adb = adb
        self.server_local_path = str(server_local_path)
        self.scid = random.getrandbits(31)
        self.forward_spec = ""
        self.process: subprocess.Popen | None = None
        self.connection: ControlConnection | None = None
        self._log_lines: list[str] = []
        self._log_lock = threading.Lock()
        self._reader: threading.Thread | None = None

    # -- 日志 -------------------------------------------------------------
    @property
    def logs(self) -> list[str]:
        with self._log_lock:
            return list(self._log_lines)

    def _append_log(self, line: str) -> None:
        line = line.rstrip()
        if not line:
            return
        with self._log_lock:
            self._log_lines.append(line)
            if len(self._log_lines) > 200:
                del self._log_lines[:-200]

    # -- 生命周期 ---------------------------------------------------------
    def start(self, connect_attempts: int = 60, delay: float = 0.15) -> ControlConnection:
        self._push_server()
        port = self._setup_forward()
        self._spawn_server()
        self._connect(port, connect_attempts, delay)
        assert self.connection is not None
        return self.connection

    def _push_server(self) -> None:
        res = self.adb.push(self.server_local_path, DEVICE_SERVER_PATH)
        if not res.ok:
            raise ServerError(f"推送 scrcpy server 失败:\n{res.stderr.strip() or res.stdout.strip()}")

    def _setup_forward(self) -> int:
        self.forward_spec = f"tcp:0"
        res = self.adb.forward(self.forward_spec, f"localabstract:scrcpy_{self.scid:08x}")
        if not res.ok:
            raise ServerError(f"adb forward 失败:\n{res.stderr.strip() or res.stdout.strip()}")
        m = _FORWARD_PORT_RE.match(res.stdout.strip())
        if not m:
            raise ServerError(f"无法解析 adb forward 分配的端口: {res.stdout!r}")
        port = int(m.group(1))
        self.forward_spec = f"tcp:{port}"
        return port

    def _spawn_server(self) -> None:
        args = [
            "shell",
            f"CLASSPATH={DEVICE_SERVER_PATH}",
            "app_process",
            "/",
            "com.genymobile.scrcpy.Server",
            SERVER_VERSION,
            f"scid={self.scid:08x}",
            "log_level=info",
            "video=false",
            "audio=false",
            "control=true",
            "tunnel_forward=true",
            "send_device_meta=false",
            "send_dummy_byte=true",
            "cleanup=true",
            "power_on=false",
        ]
        self.process = self.adb.popen(*args)
        self._reader = threading.Thread(target=self._drain_output, daemon=True)
        self._reader.start()

    def _drain_output(self) -> None:
        proc = self.process
        if proc is None or proc.stdout is None:
            return
        try:
            for line in proc.stdout:
                self._append_log(line)
        except Exception:  # pragma: no cover - 输出流结束时忽略
            pass

    def _connect(self, port: int, attempts: int, delay: float) -> None:
        last_error: Exception | None = None
        for _ in range(attempts):
            if self.process is not None and self.process.poll() is not None:
                logs = "\n".join(self.logs[-8:])
                raise ServerError(f"scrcpy server 启动失败:\n{logs}")
            conn = ControlConnection("127.0.0.1", port)
            try:
                conn.connect()
                self.connection = conn
                return
            except (OSError, ConnectionError) as exc:
                last_error = exc
                conn.close()
                time.sleep(delay)
        raise ServerError(f"连接 scrcpy 控制通道失败: {last_error}")

    def stop(self) -> None:
        if self.connection is not None:
            self.connection.close()
            self.connection = None
        if self.process is not None:
            try:
                self.process.terminate()
                self.process.wait(timeout=5)
            except Exception:
                try:
                    self.process.kill()
                except Exception:
                    pass
            self.process = None
        if self.forward_spec:
            self.adb.forward_remove(self.forward_spec)
            self.forward_spec = ""


def find_server_jar() -> Path:
    """定位随工具分发的 scrcpy-server jar。

    源码运行时在项目目录的 vendor/ 下；PyInstaller 冻结成 exe 后，
    资源被解包到 sys._MEIPASS，jar 在那里。
    """
    here = Path(__file__).resolve().parent
    roots: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        roots.append(Path(meipass) / "vendor")
    roots.append(here.parent / "vendor")
    roots.append(here / "vendor")

    names = [f"scrcpy-server-v{SERVER_VERSION}.jar", "scrcpy-server.jar"]
    for root in roots:
        for name in names:
            candidate = root / name
            if candidate.is_file():
                return candidate

    raise ServerError(
        "找不到 scrcpy-server jar，请确认工具目录下的 vendor/ 里存在 "
        f"scrcpy-server-v{SERVER_VERSION}.jar"
    )
