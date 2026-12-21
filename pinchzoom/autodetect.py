"""自动发现：找出可用的手机设备，和正在显示手机画面的投屏窗口。

设备侧：
  - USB 设备：adb devices -l
  - 无线调试设备：adb mdns services 找到 _adb-tls-connect._tcp 后自动 adb connect
    （已配对过才能直接连上；没配对会失败，需要走一次配对码流程）

窗口侧：
  vivo 办公套件的投屏窗口标题不一定含 "vivo"（实际窗口叫「手机投屏」/「vivoScreen」），
  所以主要判据是**客户区宽高比是否与手机屏幕一致**——手机画面窗口会严格等比铺满。
  标题与类名只作为辅助加分项。
"""

from __future__ import annotations

from dataclasses import dataclass

from . import winapi
from .adbutil import Adb, AdbError

# 投屏窗口常见的标题/类名特征（辅助打分）
_TITLE_HINTS = ("投屏", "screen", "vivo", "镜像", "mirror", "手机", "phone", "cast")
_CLASS_HINTS = ("qt", "scrcpy", "mirror")
# 明显不是投屏窗口的
_TITLE_BLOCK = ("pinchzoom", "命令面板", "powertoys", "设置", "文件资源管理器")


@dataclass
class DeviceCandidate:
    serial: str
    source: str        # "usb" | "wireless"
    state: str

    @property
    def online(self) -> bool:
        return self.state == "device"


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


def scan_devices(adb: Adb, auto_connect: bool = True) -> list[DeviceCandidate]:
    """扫描可用设备（USB + 无线调试），返回在线的优先。"""
    candidates: dict[str, DeviceCandidate] = {}

    def source_of(serial: str) -> str:
        if ":" in serial or "_adb-tls-" in serial:
            return "wireless"
        return "usb"

    try:
        for dev in adb.devices():
            serial = dev["serial"]
            candidates[serial] = DeviceCandidate(serial, source_of(serial), dev["state"])
    except AdbError:
        pass

    if auto_connect:
        try:
            _pairing, connect = adb.find_wireless_debug()
            if connect and connect not in candidates:
                res = adb.connect(connect)
                state = "device" if res.ok and "connected" in (res.stdout or "").lower() else "offline"
                candidates[connect] = DeviceCandidate(connect, "wireless", state)
        except AdbError:
            pass

    return sorted(candidates.values(), key=lambda c: (not c.online, c.source, c.serial))


def pick_device(candidates: list[DeviceCandidate]) -> DeviceCandidate | None:
    online = [c for c in candidates if c.online]
    if not online:
        return None
    # USB 优先（更稳），其次无线
    for source in ("usb", "wireless"):
        for c in online:
            if c.source == source:
                return c
    return online[0]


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
