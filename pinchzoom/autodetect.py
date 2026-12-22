"""自动发现：找出可用的手机设备，和正在显示手机画面的投屏窗口。

设备侧（多路兜底，任何一路通就能用）：

  1. USB          `adb devices -l` 里状态为 device 且序列号不含 ':'
  2. 固定端口     配置里存的 <IP>:5555（用 USB 跑过一次 `adb tcpip 5555` 之后，
                  手机用普通 TCP 监听，不再受无线调试开关 / TLS 配对影响）
  3. 上次地址     配置里存的上一次成功地址（端口没变时直接可用）
  4. mDNS         手机开着的无线调试广播出来的地址（端口每次开关都会变，只能靠这里重找）

  第 4 路会先体检 adb 自带的 mDNS 响应器：它挂掉的时候 `adb mdns services` 会
  静默返回空（无线调试设备就再也发现不了了），此时自动重启 adb 服务再试一次。

窗口侧：
  vivo 办公套件的投屏窗口标题不一定含 "vivo"（实际窗口叫「手机投屏」/「vivoScreen」），
  所以主要判据是**客户区宽高比是否与手机屏幕一致**——手机画面窗口会严格等比铺满。
  标题与类名只作为辅助加分项。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import netutil, winapi
from .adbutil import Adb, AdbError

# 投屏窗口常见的标题/类名特征（辅助打分）
_TITLE_HINTS = ("投屏", "screen", "vivo", "镜像", "mirror", "手机", "phone", "cast")
_CLASS_HINTS = ("qt", "scrcpy", "mirror")
# 明显不是投屏窗口的
_TITLE_BLOCK = ("pinchzoom", "命令面板", "powertoys", "设置", "文件资源管理器")

# 设备来源的优先级（越靠前越稳）
SOURCE_PRIORITY = ("usb", "fixed", "wireless", "mdns", "cached")


@dataclass
class DeviceCandidate:
    serial: str
    source: str        # "usb" | "wireless" | "fixed" | "cached" | "mdns"
    state: str
    note: str = ""
    reason: str = ""   # "" | "refused" | "unpaired" | "offline" | "unknown"

    @property
    def online(self) -> bool:
        return self.state == "device"

    @property
    def is_wireless(self) -> bool:
        return ":" in self.serial


@dataclass
class Discovery:
    """一次设备发现的结果 + 诊断信息。"""

    devices: list[DeviceCandidate] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    pair_addr: str | None = None
    connect_addr: str | None = None
    mdns_repaired: bool = False

    @property
    def online(self) -> list[DeviceCandidate]:
        return [d for d in self.devices if d.online]

    @property
    def unpaired(self) -> bool:
        """端口是通的、但握手被拒 —— 说明手机重置了无线调试配对。"""
        return any(d.reason == "unpaired" for d in self.devices)

    @property
    def usb_connected(self) -> bool:
        return any(d.online and d.source == "usb" for d in self.devices)


@dataclass
class WindowCandidate:
    hwnd: int
    title: str
    cls: str
    client_size: tuple[int, int]
    aspect: float
    score: float
    reason: str


# ---------------------------------------------------------------- 设备


def classify_connect_output(out: str) -> str:
    """把 `adb connect` 的输出归类。纯函数，方便单测。

    返回 "ok" / "already" / "refused" / "failed"
    """
    low = (out or "").lower()
    if "already connected" in low:
        return "already"
    if "connected to" in low:
        return "ok"
    if "failed to connect" in low or "cannot connect" in low or "connection refused" in low:
        return "refused"
    return "failed"


def _split_host_port(address: str) -> tuple[str, int] | None:
    host, _, port = address.rpartition(":")
    if not host or not port.isdigit():
        return None
    return host, int(port)


def try_connect(adb: Adb, address: str, source: str,
                probe_timeout: float = 0.6) -> DeviceCandidate:
    """尝试连接一个地址，失败时顺带判断原因。"""
    try:
        res = adb.connect(address)
    except AdbError as exc:
        return DeviceCandidate(address, source, "failed", str(exc), "unknown")

    out = ((res.stdout or "") + " " + (res.stderr or "")).strip()
    state = classify_connect_output(out)
    if state in ("ok", "already"):
        return DeviceCandidate(address, source, "device", out)

    # 连不上：看看端口本身通不通
    reason = "refused"
    note = out or "连接失败"
    parts = _split_host_port(address)
    if parts and netutil.tcp_probe(parts[0], parts[1], probe_timeout):
        # 端口开着但握手被拒 —— 手机上无线调试的配对关系已经失效了
        reason = "unpaired"
        note = f"{note}（端口是通的，但手机拒绝了配对证书：需要重新配对一次）"
    return DeviceCandidate(address, source, "failed", note, reason)


def discover_devices(adb: Adb, auto_connect: bool = True, last_addr: str = "",
                     fixed_addr: str = "", log=None,
                     probe_timeout: float = 0.6) -> Discovery:
    """多路兜底地找手机。"""
    disc = Discovery()
    devices: dict[str, DeviceCandidate] = {}

    def say(msg: str) -> None:
        disc.notes.append(msg)
        if log:
            log(msg)

    # 1) 已经连上的（USB 或已建立的无线连接）
    try:
        for dev in adb.devices():
            serial = dev["serial"]
            if serial in devices:
                continue
            source = "wireless" if (":" in serial or "_adb-tls-" in serial) else "usb"
            devices[serial] = DeviceCandidate(serial, source, dev["state"])
    except AdbError as exc:
        say(f"读取设备列表失败: {exc}")

    # 2) 固定端口  3) 上次地址
    for address, source in ((fixed_addr, "fixed"), (last_addr, "cached")):
        if not address or address in devices:
            continue
        cand = try_connect(adb, address, source, probe_timeout=probe_timeout)
        devices[address] = cand
        if cand.online:
            say(f"{'固定端口' if source == 'fixed' else '上次地址'} {address} 连接成功")
        else:
            say(f"{'固定端口' if source == 'fixed' else '上次地址'} {address} 连接失败: {cand.note}")

    # 4) mDNS 重发现（无线调试每次开关端口都会变，只能靠这里）
    if auto_connect:
        try:
            if not adb.mdns_available():
                say("adb 的 mDNS 响应器不可用（无线调试设备会因此完全发现不到），正在重启 adb 服务…")
                adb.restart_server()
                disc.mdns_repaired = True
        except AdbError as exc:
            say(f"检查 mDNS 失败: {exc}")

        try:
            services = adb.mdns_services()
        except AdbError as exc:
            services = []
            say(f"mDNS 扫描失败: {exc}")

        connect_addrs: list[str] = []
        pair_addr = None
        for _name, service, address in services:
            if service == "_adb-tls-pairing._tcp":
                pair_addr = pair_addr or address
            elif service == "_adb-tls-connect._tcp":
                connect_addrs.append(address)
        disc.pair_addr = pair_addr
        disc.connect_addr = connect_addrs[0] if connect_addrs else None

        if pair_addr:
            say(f"mDNS 发现配对地址 {pair_addr}")
        for address in connect_addrs:
            if address in devices:
                continue
            cand = try_connect(adb, address, "mdns", probe_timeout=probe_timeout)
            devices[address] = cand
            if cand.online:
                say(f"mDNS 发现 {address}，连接成功")
            else:
                say(f"mDNS 发现 {address}，连接失败: {cand.note}")

    disc.devices = sorted(
        devices.values(),
        key=lambda c: (not c.online, SOURCE_PRIORITY.index(c.source)
                       if c.source in SOURCE_PRIORITY else 99, c.serial),
    )
    return disc


def scan_devices(adb: Adb, auto_connect: bool = True) -> list[DeviceCandidate]:
    """扫描可用设备（兼容旧调用：只返回列表）。"""
    return discover_devices(adb, auto_connect=auto_connect).devices


def pick_device(candidates: list[DeviceCandidate]) -> DeviceCandidate | None:
    """在线设备里挑一个：USB > 固定端口 > 无线 > mDNS > 上次地址。"""
    online = [c for c in candidates if c.online]
    if not online:
        return None
    for source in SOURCE_PRIORITY:
        for c in online:
            if c.source == source:
                return c
    return online[0]


def find_fixed_port_device(hosts: list[str], port: int = 5555,
                           timeout: float = 0.35) -> str | None:
    """手机 IP 被 DHCP 改了以后，按固定端口扫一遍局域网把它找回来。"""
    found = netutil.scan_port(hosts, port, timeout=timeout)
    return found[0] if found else None


# ---------------------------------------------------------------- 窗口


def score_window(title: str, cls: str, client_size: tuple[int, int],
                 device_size: tuple[int, int]) -> tuple[float, str] | None:
    """给一个窗口打分，返回 (得分, 说明)；明显不是投屏窗口时返回 None。

    纯函数，不依赖真实窗口，方便单测。
    """
    cw, ch = client_size
    if cw < 200 or ch < 300:
        return None

    phone_ar = device_size[0] / max(1, device_size[1])
    aspect = cw / ch
    delta = abs(aspect - phone_ar)

    low_title = title.lower()
    low_cls = cls.lower()

    if any(h in low_title for h in _TITLE_BLOCK):
        return None

    score = 0.0
    signals = 0
    reasons: list[str] = []

    # 主判据：宽高比匹配手机屏幕（手机画面窗口会严格等比铺满）
    if delta < 0.01:
        score += 10.0
        signals += 1
        reasons.append("宽高比与手机一致")
    elif delta < 0.03:
        score += 6.0
        signals += 1
        reasons.append("宽高比接近手机")
    elif delta < 0.08:
        score += 2.0
        signals += 1
        reasons.append("宽高比大致接近")

    # 辅助：标题与类名
    if any(h in low_title for h in _TITLE_HINTS):
        score += 3.0
        signals += 1
        reasons.append("标题像投屏窗口")
    if any(h in low_cls for h in _CLASS_HINTS):
        score += 2.0
        signals += 1
        reasons.append("类名像投屏程序")

    # 没有任何实质信号的窗口（例如普通浏览器窗口）直接排除
    if signals == 0:
        return None

    # 尺寸合理性：手机画面窗口通常窄高
    if 0.3 < aspect < 0.75:
        score += 1.5
    if cw < 1400:
        score += 0.5

    return score, "、".join(reasons)


def _classify_window(hwnd: int, title: str, cls: str, device_size: tuple[int, int]) -> WindowCandidate | None:
    try:
        left, top, right, bottom = winapi.get_client_rect(hwnd)
    except Exception:
        return None
    cw, ch = right - left, bottom - top
    scored = score_window(title, cls, (cw, ch), device_size)
    if scored is None:
        return None
    score, reason = scored
    return WindowCandidate(hwnd, title, cls, (cw, ch), cw / ch, score, reason)


def find_mirror_windows(device_size: tuple[int, int],
                        keywords: list[str] | None = None) -> list[WindowCandidate]:
    """找出所有像「手机画面窗口」的候选，按可能性从高到低排序。"""
    found: list[WindowCandidate] = []
    for hwnd, title, cls in winapi.enumerate_windows(visible_only=True):
        if not title.strip():
            continue
        candidate = _classify_window(hwnd, title, cls, device_size)
        if candidate is None:
            continue
        if keywords:
            low = title.lower()
            if any(k.lower() in low for k in keywords if k):
                candidate.score += 4.0
                candidate.reason += "、命中关键字"
        found.append(candidate)

    # 分数高的优先；同分时优先宽高比更接近的
    found.sort(key=lambda c: (-c.score, abs(c.aspect - device_size[0] / max(1, device_size[1]))))
    return found


def pick_window(candidates: list[WindowCandidate]) -> WindowCandidate | None:
    return candidates[0] if candidates else None
