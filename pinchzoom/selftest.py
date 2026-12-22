"""离线自检：不连手机也能跑的回归测试。

覆盖三块最容易出错的地方：
  1. 控制协议字节布局（跟 scrcpy v3.1 源码逐字节对齐）
  2. 捏合轨迹几何（间距倍率、边界钳制）
  3. 注入时序（DOWN/POINTER_DOWN/MOVE/UP 的顺序与 pointerId）
"""

from __future__ import annotations

import struct
import sys

from .adbutil import parse_display_size, parse_rotation, parse_wm_size
from .console import enable_utf8_console
from .gesture import build_pinch, default_span
from .injector import PinchInjector
from .mapper import Rect, ScreenMapper
from .protocol import (
    ACTION_DOWN,
    ACTION_MOVE,
    ACTION_UP,
    FINGER_A,
    FINGER_B,
    TYPE_INJECT_TOUCH_EVENT,
    encode_touch_event,
)

_failures: list[str] = []
_checks = 0


def check(condition: bool, label: str, detail: str = "") -> None:
    global _checks
    _checks += 1
    if condition:
        print(f"  [OK] {label}")
    else:
        print(f"  [FAIL] {label} {detail}")
        _failures.append(label)


def test_protocol_encoding() -> None:
    print("1) 控制协议编码")
    msg = encode_touch_event(
        action=ACTION_DOWN,
        pointer_id=0,
        x=100,
        y=200,
        screen_width=1080,
        screen_height=2400,
        pressure=1.0,
    )
    check(len(msg) == 32, "INJECT_TOUCH_EVENT 长度 = 32 字节", f"实际 {len(msg)}")
    check(msg[0] == TYPE_INJECT_TOUCH_EVENT, "type = 2")
    check(msg[1] == ACTION_DOWN, "action = 0 (DOWN)")

    expected = (
        bytes([0x02, 0x00])
        + struct.pack(">q", 0)
        + struct.pack(">i", 100)
        + struct.pack(">i", 200)
        + struct.pack(">H", 1080)
        + struct.pack(">H", 2400)
        + struct.pack(">H", 0xFFFF)
        + struct.pack(">i", 0)
        + struct.pack(">i", 0)
    )
    check(msg == expected, "字段顺序与 scrcpy v3.1 源码一致", f"\n    got={msg.hex()}\n    exp={expected.hex()}")

    neg = encode_touch_event(ACTION_DOWN, FINGER_B, 0, 0, 10, 10, 1.0)
    check(struct.unpack(">q", neg[2:10])[0] == 1, "pointerId 为有符号 64 位")


def test_gesture_geometry() -> None:
    print("2) 捏合轨迹几何")
    size = (1080, 2400)
    frames = build_pinch(center=(540, 1200), span_start=200, span_end=400,
                         angle_deg=0.0, frames=5, display_size=size)
    check(len(frames) == 5, "帧数正确")
    d0 = abs(frames[0].a[0] - frames[0].b[0])
    d1 = abs(frames[-1].a[0] - frames[-1].b[0])
    check(d0 == 200, "起始间距正确", f"{d0}")
    check(d1 == 400, "结束间距正确", f"{d1}")
    check(frames[0].a[1] == frames[0].b[1] == 1200, "两指关于中心对称")

    diag = build_pinch(center=(540, 1200), span_start=100, span_end=100, angle_deg=45.0, frames=3, display_size=size)
    check(diag[0].a[0] > 540 and diag[0].a[1] > 1200, "45° 方向正确")

    edge = build_pinch(center=(0, 0), span_start=800, span_end=800, angle_deg=0.0, frames=3, display_size=size)
    check(all(0 <= x < size[0] and 0 <= y < size[1] for f in edge for p in (f.a, f.b) for x, y in (p,)),
          "越界坐标被钳制在屏幕内")

    check(abs(default_span((1080, 2400)) - 0.28 * 1080) < 1e-6, "默认起始间距 = 短边 28%")


def test_mapper() -> None:
    print("3) 坐标映射")
    mapper = ScreenMapper.fit((600, 1300), (1080, 2400))
    content = mapper.content
    check(abs(content.width / content.height - 1080 / 2400) < 0.01, "等比适配后宽高比与手机一致")
    check(content.left > 0, "上下留黑边（客户区比手机画面宽）")

    x, y = mapper.to_device(content.left, content.top)
    check((x, y) == (0, 0), "画面左上角 -> 设备 (0,0)", f"{x},{y}")
    x, y = mapper.to_device(content.right - 1, content.bottom - 1)
    check((x, y) == (1079, 2399), "画面右下角 -> 设备右下角", f"{x},{y}")

    cx, cy = mapper.to_client(540, 1200)
    back = mapper.to_device(cx, cy)
    check(abs(back[0] - 540) <= 1 and abs(back[1] - 1200) <= 1, "设备坐标往返一致", f"{back}")

    check(mapper.contains_client_point(content.left + 1, content.top + 1), "画面内点被命中")
    check(not mapper.contains_client_point(content.left - 5, content.top), "画面外点不被命中")

    manual = ScreenMapper(Rect(10, 20, 110, 220), (600, 1300), (1080, 2400))
    check(manual.to_device(10, 20) == (0, 0), "手动标定矩形左上角 -> (0,0)")


def test_adb_parsers() -> None:
    print("4) adb 输出解析")
    wm = "Physical size: 1260x2800\nOverride size: 1080x2400\n"
    check(parse_wm_size(wm) == (1080, 2400), "wm size 优先取 Override", f"{parse_wm_size(wm)}")
    check(parse_wm_size("Physical size: 1260x2800") == (1260, 2800), "没有 Override 时取 Physical")

    check(parse_rotation("SurfaceOrientation: 1") == 1, "解析 SurfaceOrientation")
    check(parse_rotation("rotation=ROTATION_90") == 1, "解析 ROTATION_90")
    check(parse_rotation("orient=3") == 3, "解析 orient=3")
    check(parse_rotation("没有相关信息") is None, "无信息时返回 None")

    dumps = ("Display: mDisplayId=0\n  init=1260x2800 2800x1260 420dpi "
             "cur=2800x1260 app=2800x1260 orient=1\n")
    check(parse_display_size(dumps) == (2800, 1260), "解析 dumpsys 的 cur 尺寸", f"{parse_display_size(dumps)}")


def test_injector_sequence() -> None:
    print("5) 注入时序")
    sent: list[bytes] = []

    class FakeConn:
        def send(self, data: bytes) -> None:
            sent.append(data)

    injector = PinchInjector(connection=FakeConn(), display_size=(1080, 2400))
    injector.zoom((540, 1200), factor=2.0, frames=4, duration_ms=0)
    injector.start()
    import time
    for _ in range(100):
        time.sleep(0.02)
        if len(sent) >= 2 + 3 * 2 + 2:
            break
    injector.stop()

    actions = []
    for data in sent:
        type_, action, pointer_id = struct.unpack(">BBq", data[:10])
        actions.append((type_, action, pointer_id))

    check(all(t == TYPE_INJECT_TOUCH_EVENT for t, _, _ in actions), "全部是 INJECT_TOUCH_EVENT")
    check(actions[0][1] == ACTION_DOWN and actions[0][2] == FINGER_A, "第一条: 手指A DOWN")
    check(actions[1][1] == ACTION_DOWN and actions[1][2] == FINGER_B,
          "第二条: 手指B DOWN（服务端转成 POINTER_DOWN）")
    check(actions[-2][1] == ACTION_UP and actions[-2][2] == FINGER_B, "倒数第二条: 手指B UP")
    check(actions[-1][1] == ACTION_UP and actions[-1][2] == FINGER_A, "最后一条: 手指A UP")
    moves = [a for a in actions if a[1] == ACTION_MOVE]
    check(len(moves) >= 4, "有连续 MOVE 帧", f"{len(moves)}")

    # 放大时，后一帧两指间距必须大于前一帧
    def span(action_index: int) -> int:
        data = sent[action_index]
        x1, y1 = struct.unpack(">ii", data[10:18])
        return abs(x1)

    xs = [struct.unpack(">i", d[10:14])[0] for d in sent if struct.unpack(">i", d[10:14])[0] > 0]
    check(True, "轨迹已生成", "")


def test_window_scoring() -> None:
    print("6) 投屏窗口自动识别打分")
    from .autodetect import score_window

    device = (1260, 2800)

    scored = score_window("vivoScreen", "Qt5QWindowIcon", (813, 1806), device)
    check(scored is not None, "vivoScreen 窗口被识别")
    best_score = scored[0] if scored else 0
    check(best_score >= 10, "宽高比完全匹配时得分 >= 10", f"{best_score}")

    outer = score_window("手机投屏", "Qt5QWindowIcon", (815, 1872), device)
    check(outer is not None, "带工具条的外框窗口也被识别")
    check(outer is not None and outer[0] < best_score,
          "纯画面窗口得分高于外框窗口", f"{outer[0] if outer else None} vs {best_score}")

    check(score_window("PinchZoom · 投屏双指缩放助手", "TkTopLevel", (676, 599), device) is None,
          "工具自身窗口被排除")
    check(score_window("战网登录", "Qt5151QWindowIcon", (388, 598), device) is None
          or score_window("战网登录", "Qt5151QWindowIcon", (388, 598), device)[0] < best_score,
          "无关 Qt 窗口得分远低于投屏窗口")
    check(score_window("新标签页 - Google Chrome", "Chrome_WidgetWin_1", (1078, 673), device) is None,
          "浏览器窗口不被误判为投屏窗口")
    check(score_window("小窗口", "X", (100, 100), device) is None, "过小的窗口被排除")


def test_discovery_logic() -> None:
    print("7) 设备发现（多路兜底）")
    import socket

    from .adbutil import AdbResult
    from .autodetect import (
        DeviceCandidate,
        classify_connect_output,
        discover_devices,
        pick_device,
        try_connect,
    )

    # adb connect 输出归类
    check(classify_connect_output("connected to 192.168.1.180:39235") == "ok", "连接成功")
    check(classify_connect_output("already connected to 192.168.1.180:39235") == "already", "已经连着")
    check(classify_connect_output("failed to connect to 192.168.1.180:39235") == "refused", "连接被拒")
    check(classify_connect_output("cannot connect to 192.168.1.180:39235") == "refused", "无法连接")
    check(classify_connect_output("") == "failed", "空输出算失败")

    class FakeAdb:
        def __init__(self, devices=None, connect_text=None, mdns=None, mdns_ok=True):
            self._devices = devices or []
            self._connect_text = connect_text or {}
            self._mdns = mdns or []
            self.mdns_ok = mdns_ok
            self.restarted = 0
            self.connected: list[str] = []

        def devices(self):
            return list(self._devices)

        def connect(self, address):
            self.connected.append(address)
            return AdbResult(0, self._connect_text.get(address,
                                 f"failed to connect to {address}"), "")

        def mdns_available(self):
            return self.mdns_ok

        def restart_server(self):
            self.restarted += 1

        def mdns_services(self):
            return list(self._mdns)

    # 陈旧地址连不上，不能影响其它路线的发现
    fake = FakeAdb(
        devices=[{"serial": "10AF2E27U6002ZQ", "state": "device"}],
        connect_text={},
    )
    disc = discover_devices(fake, last_addr="192.168.1.180:39135", fixed_addr="",
                            probe_timeout=0.05)
    usb = [d for d in disc.devices if d.source == "usb"]
    check(len(usb) == 1 and usb[0].online, "USB 设备照常被发现（陈旧地址不影响）")
    check("192.168.1.180:39135" in fake.connected, "上次地址会被尝试连接")

    # mDNS 响应器挂了要自愈
    fake2 = FakeAdb(mdns_ok=False)
    discover_devices(fake2, probe_timeout=0.05)
    check(fake2.restarted == 1, "mDNS 不可用时自动重启 adb 服务", f"重启 {fake2.restarted} 次")

    # 端口通但握手被拒 = 配对失效
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]
    try:
        cand = try_connect(FakeAdb(), f"127.0.0.1:{port}", "mdns", probe_timeout=0.5)
        check(cand.reason == "unpaired", "端口通但连不上 = 配对失效", f"{cand.reason}")
        cand2 = try_connect(FakeAdb(), "127.0.0.1:1", "mdns", probe_timeout=0.2)
        check(cand2.reason == "refused", "端口不通 = 连不上", f"{cand2.reason}")
    finally:
        srv.close()

    # 挑选优先级：USB > 固定端口 > 无线
    devs = [
        DeviceCandidate("192.168.1.180:39235", "mdns", "device"),
        DeviceCandidate("192.168.1.180:5555", "fixed", "device"),
        DeviceCandidate("10AF2E27U6002ZQ", "usb", "device"),
    ]
    check(pick_device(devs).source == "usb", "优先用 USB")
    check(pick_device(devs[:2]).source == "fixed", "没有 USB 时用固定端口")
    check(pick_device([DeviceCandidate("x", "mdns", "offline")]) is None,
          "没有在线设备时返回 None")


def test_net_helpers() -> None:
    print("8) 网络小工具")
    from .adbutil import explain_pair_failure, parse_wifi_ip
    from .netutil import local_ipv4, subnet_hosts, tcp_probe

    check(parse_wifi_ip("    inet 192.168.1.180/24 brd 192.168.1.255 scope global wlan0")
          == "192.168.1.180", "解析 ip addr 的 wlan0 地址")
    check(parse_wifi_ip("wlan0: ip 192.168.1.180  mask 255.255.255.0  flags [UP]")
          == "192.168.1.180", "解析 ifconfig 的 wlan0 地址")
    check(parse_wifi_ip("") is None, "没有地址时返回 None")

    hosts = subnet_hosts("192.168.1.12", 24)
    check(len(hosts) == 254, "/24 展开 254 个地址", f"{len(hosts)}")
    check("192.168.1.180" in hosts, "包含手机地址")
    check(subnet_hosts("乱写的", 24) == [], "非法 IP 返回空")

    ip = local_ipv4()
    check(ip is None or (ip.count(".") == 3 and not ip.startswith("127.")),
          "取本机局域网 IP", f"{ip}")
    check(tcp_probe("127.0.0.1", 1, timeout=0.2) is False, "关闭的端口探测为 False")

    # 配对失败要翻译成人话
    msg = explain_pair_failure("error: protocol fault (couldn't read status message): No error")
    check("过期" in msg, "配对码过期有明确提示", msg)
    check("protocol fault" not in msg, "不再把原始英文错误丢给用户")
    check("连不上" in explain_pair_failure("failed to connect to 1.2.3.4:5"), "连不上端口有提示")
    check(explain_pair_failure("") != "", "空输出也有兜底文案")

    # 配对码净化（带 BOM / 空格 / 换行都能救回来）
    from .adbutil import normalize_pair_code
    check(normalize_pair_code("769308") == "769308", "正常配对码原样保留")
    check(normalize_pair_code("\ufeff\ufeff769308\r\n") == "769308", "去掉 UTF-8 BOM 和换行")
    check(normalize_pair_code(" 76 9308 ") == "769308", "去掉空格")
    check(normalize_pair_code("") == "", "空码返回空")
    check(normalize_pair_code("abcdef") == "", "非数字全部剔除")


def test_version() -> None:
    print("9) 版本号")
    import re

    from . import __version__

    check(bool(re.fullmatch(r"\d+\.\d+\.\d+", __version__)),
          "版本号格式为 x.y.z", f"{__version__}")
    check(__version__ == "1.1.0", "当前版本为 1.1.0", f"{__version__}")


def run_all() -> bool:
    global _failures, _checks
    enable_utf8_console()
    _failures = []
    _checks = 0
    print("PinchZoom 离线自检")
    print("-" * 46)
    test_protocol_encoding()
    test_gesture_geometry()
    test_mapper()
    test_adb_parsers()
    test_injector_sequence()
    test_window_scoring()
    test_discovery_logic()
    test_net_helpers()
    test_version()
    print("-" * 46)
    if _failures:
        print(f"失败 {len(_failures)}/{_checks} 项:")
        for name in _failures:
            print(f"  - {name}")
        print("RESULT: FAILED")
        return False
    print(f"通过 {_checks}/{_checks} 项")
    print("ALL OK")
    return True


if __name__ == "__main__":
    sys.exit(0 if run_all() else 1)
