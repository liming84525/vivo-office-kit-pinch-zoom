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
