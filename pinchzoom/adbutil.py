"""adb 命令行封装。

只依赖本机已有的 adb.exe，不做额外安装；支持自动发现常见安装位置。
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path


class AdbError(RuntimeError):
    pass


def _candidate_paths() -> list[Path]:
    cands: list[Path] = []

    def add(p: str | Path | None) -> None:
        if not p:
            return
        path = Path(p)
        if path.is_file() and path.name.lower() in ("adb.exe", "adb"):
            cands.append(path)

    for env in ("ANDROID_HOME", "ANDROID_SDK_ROOT", "ANDROID_SDK_HOME"):
        root = os.environ.get(env)
        if root:
            add(Path(root) / "platform-tools" / "adb.exe")
            add(Path(root) / "platform-tools" / "adb")

    local = os.environ.get("LOCALAPPDATA")
    if local:
        add(Path(local) / "Android" / "Sdk" / "platform-tools" / "adb.exe")

    home = os.environ.get("USERPROFILE")
    if home:
        add(Path(home) / "Desktop" / "platform-tools" / "adb.exe")
        add(Path(home) / "Downloads" / "platform-tools" / "adb.exe")
        add(Path(home) / "AppData" / "Local" / "Android" / "Sdk" / "platform-tools" / "adb.exe")

    which = shutil.which("adb")
    if which:
        add(which)

    # 去重，保持顺序
    seen: set[str] = set()
    uniq = []
    for c in cands:
        key = str(c).lower()
        if key not in seen:
            seen.add(key)
            uniq.append(c)
    return uniq


def find_adb(explicit: str | None = None) -> str:
    """定位 adb.exe，找不到就抛 AdbError。"""
    if explicit:
        p = Path(explicit)
        if p.is_file():
            return str(p)
        found = shutil.which(explicit)
        if found:
            return found
        raise AdbError(f"找不到指定的 adb: {explicit}")

    for cand in _candidate_paths():
        return str(cand)

    raise AdbError(
        "本机没有找到 adb.exe。请安装 Android platform-tools，"
        "或在设置里手动填写 adb.exe 的完整路径。"
    )


@dataclass
class AdbResult:
    returncode: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.returncode == 0


class Adb:
    """对 adb 命令行的一层薄封装（统一 serial / 超时 / 输出采集）。"""

    def __init__(self, adb_path: str | None = None, serial: str | None = None,
                 timeout: float = 30.0):
        self.adb_path = find_adb(adb_path)
        self.serial = serial
        self.timeout = timeout

    # -- 底层执行 ---------------------------------------------------------
    def run(self, *args: str, timeout: float | None = None,
            check: bool = False) -> AdbResult:
        cmd = [self.adb_path]
        if self.serial:
            cmd += ["-s", self.serial]
        cmd += list(args)
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout if timeout is not None else self.timeout,
            )
        except subprocess.TimeoutExpired as exc:
            raise AdbError(f"adb 命令超时: {' '.join(args)}") from exc
        result = AdbResult(proc.returncode, proc.stdout or "", proc.stderr or "")
        if check and not result.ok:
            raise AdbError(
                f"adb {' '.join(args)} 失败 (code={result.returncode}):\n"
                f"{result.stderr.strip() or result.stdout.strip()}"
            )
        return result

    def popen(self, *args: str) -> subprocess.Popen:
        cmd = [self.adb_path]
        if self.serial:
            cmd += ["-s", self.serial]
        cmd += list(args)
        return subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )

    # -- 常用操作 ---------------------------------------------------------
    def start_server(self) -> None:
        self.run("start-server", timeout=20)

    def devices(self) -> list[dict[str, str]]:
        res = self.run("devices", "-l", timeout=20)
        out: list[dict[str, str]] = []
        for line in res.stdout.splitlines()[1:]:
            line = line.strip()
            if not line or line.startswith("*"):
                continue
            parts = line.split()
            if len(parts) < 2:
                continue
            entry = {"serial": parts[0], "state": parts[1]}
            for token in parts[2:]:
                if ":" in token:
                    k, v = token.split(":", 1)
                    entry[k] = v
            out.append(entry)
        return out

    def connect(self, address: str) -> AdbResult:
        return self.run("connect", address, timeout=20)

    def disconnect(self, address: str) -> AdbResult:
        return self.run("disconnect", address, timeout=20)

    def pair(self, address: str, code: str) -> AdbResult:
        # 配对码是纯数字，直接走 stdin，避免出现在进程命令行里
        try:
            proc = subprocess.run(
                [self.adb_path, "pair", address],
                input=code + "\n",
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
        except subprocess.TimeoutExpired as exc:
            raise AdbError("adb pair 超时") from exc
        return AdbResult(proc.returncode, proc.stdout or "", proc.stderr or "")

    def push(self, local: str, remote: str) -> AdbResult:
        return self.run("push", local, remote, timeout=60)

    def shell(self, command: str, timeout: float | None = None) -> AdbResult:
        return self.run("shell", command, timeout=timeout)

    def forward(self, local: str, remote: str) -> AdbResult:
        return self.run("forward", local, remote, timeout=20)

    def forward_remove(self, local: str) -> AdbResult:
        return self.run("forward", "--remove", local, timeout=20)

    def mdns_services(self) -> list[tuple[str, str, str]]:
        """通过 mDNS 发现无线调试服务。

        返回 [(服务名, 服务类型, 地址:端口), ...]，服务类型形如
        `_adb-tls-pairing._tcp` / `_adb-tls-connect._tcp`。
        """
        res = self.run("mdns", "services", timeout=20)
        found: list[tuple[str, str, str]] = []
        for line in res.stdout.splitlines():
            parts = line.split()
            if len(parts) < 3:
                continue
            name, service, address = parts[0], parts[1], parts[2]
            if service.startswith("_adb-tls-") and ":" in address:
                found.append((name, service, address))
        return found

    def find_wireless_debug(self) -> tuple[str | None, str | None]:
        """返回 (配对地址, 连接地址)。找不到返回 (None, None)。"""
        pairing = None
        connect = None
        for _name, service, address in self.mdns_services():
            if service == "_adb-tls-pairing._tcp":
                pairing = pairing or address
            elif service == "_adb-tls-connect._tcp":
                connect = connect or address
        return pairing, connect


_DEVICE_SIZE_RE = re.compile(r"(Physical|Override) size:\s*(\d+)x(\d+)")


def parse_wm_size(text: str) -> tuple[int, int] | None:
    """解析 `wm size` 输出，优先 Override。"""
    override = None
    physical = None
    for kind, w, h in _DEVICE_SIZE_RE.findall(text):
        pair = (int(w), int(h))
        if kind == "Override":
            override = pair
        else:
            physical = pair
    return override or physical


_ROTATION_BY_DEGREE = {0: 0, 90: 1, 180: 2, 270: 3}


def parse_rotation(text: str) -> int | None:
    """从 dumpsys 输出里解析屏幕旋转（0/1/2/3 -> 0/90/180/270 度）。"""
    m = re.search(r"SurfaceOrientation:\s*(\d)", text)
    if m:
        return int(m.group(1)) % 4
    m = re.search(r"rotation=ROTATION_(\d+)", text)
    if m:
        # ROTATION_90 -> 1（序号），不是度数本身
        return _ROTATION_BY_DEGREE.get(int(m.group(1)) % 360, 0)
    m = re.search(r"\borient=(\d)\b", text)
    if m:
        return int(m.group(1)) % 4
    return None


def parse_display_size(text: str) -> tuple[int, int] | None:
    """从 `dumpsys window displays` 里解析当前方向下的显示尺寸 cur=WxH。"""
    # 只取 mDisplayId=0 的块
    blocks = re.split(r"(?=Display: mDisplayId=)", text)
    target = None
    for block in blocks:
        if "mDisplayId=0" in block.split("\n")[0]:
            target = block
            break
    if target is None:
        target = text
    m = re.search(r"cur=(\d+)x(\d+)", target)
    if m:
        return int(m.group(1)), int(m.group(2))
    return None
