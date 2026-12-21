"""scrcpy 控制协议（v3.1）客户端侧的编码与连接。

协议依据 scrcpy v3.1 源码核实：
  app/src/control_msg.c            -> 消息序列化字节布局
  server/.../control/ControlMessageReader.java -> 服务端解析顺序
  server/.../device/DesktopConnection.java     -> 正向隧道握手
  server/.../control/Controller.java + PointersState.java -> 多指语义

控制通道消息（client -> server）:
  INJECT_TOUCH_EVENT = type(1) + action(1) + pointerId(8)
                     + x(4) + y(4) + screenWidth(2) + screenHeight(2)
                     + pressure(2) + actionButton(4) + buttons(4)   = 32 字节
"""

from __future__ import annotations

import socket
import struct

# --- 控制消息类型 ---------------------------------------------------------
TYPE_INJECT_KEYCODE = 0
TYPE_INJECT_TEXT = 1
TYPE_INJECT_TOUCH_EVENT = 2
TYPE_INJECT_SCROLL_EVENT = 3
TYPE_BACK_OR_SCREEN_ON = 4

# --- MotionEvent action ---------------------------------------------------
ACTION_DOWN = 0
ACTION_UP = 1
ACTION_MOVE = 2
ACTION_CANCEL = 3
ACTION_OUTSIDE = 4
ACTION_POINTER_DOWN = 5
ACTION_POINTER_UP = 6

# 服务端保留的 pointerId（scrcpy 协议语义）
POINTER_ID_MOUSE = -1
POINTER_ID_GENERIC_FINGER = -2
POINTER_ID_VIRTUAL_FINGER = -3

# 本工具自用的两根手指 id（必须互不相同，且非负 -> 服务端按普通手指处理）
FINGER_A = 0
FINGER_B = 1

_TOUCH_STRUCT = struct.Struct(">BBqiiHHHii")
assert _TOUCH_STRUCT.size == 32


def u16_fixed_point(value: float) -> int:
    """把 0..1 的浮点转成 scrcpy 使用的 u16 定点数（1.0 -> 0xFFFF）。"""
    if value < 0:
        value = 0.0
    elif value > 1:
        value = 1.0
    return int(round(value * 0xFFFF))


def encode_touch_event(
    action: int,
    pointer_id: int,
    x: int,
    y: int,
    screen_width: int,
    screen_height: int,
    pressure: float = 1.0,
    action_button: int = 0,
    buttons: int = 0,
) -> bytes:
    """编码一条 INJECT_TOUCH_EVENT 控制消息。"""
    return _TOUCH_STRUCT.pack(
        TYPE_INJECT_TOUCH_EVENT,
        action,
        pointer_id,
        int(x),
        int(y),
        int(screen_width) & 0xFFFF,
        int(screen_height) & 0xFFFF,
        u16_fixed_point(pressure),
        int(action_button),
        int(buttons),
    )


class ControlConnection:
    """已连上 scrcpy server 控制通道的最小客户端。

    正向隧道（tunnel_forward=true）下：
      1. PC 连接 adb forward 出来的本地端口
      2. server 接受连接后先写 1 个 dummy 字节（send_dummy_byte=true）
      3. 之后即可直接发送控制消息（v3.x 没有 client meta 阶段）
    """

    def __init__(self, host: str = "127.0.0.1", port: int = 0, timeout: float = 10.0):
        self.host = host
        self.port = port
        self.timeout = timeout
        self._sock: socket.socket | None = None

    # -- 连接 -------------------------------------------------------------
    def connect(self) -> None:
        sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        sock.settimeout(self.timeout)
        # server 写来的 dummy 字节：读掉它才能确认链路真的通了
        dummy = sock.recv(1)
        if not dummy:
            sock.close()
            raise ConnectionError("scrcpy server 未返回握手字节，连接无效")
        self._sock = sock

    def close(self) -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            finally:
                self._sock = None

    @property
    def connected(self) -> bool:
        return self._sock is not None

    # -- 发送 -------------------------------------------------------------
    def send(self, data: bytes) -> None:
        if self._sock is None:
            raise ConnectionError("控制通道未连接")
        self._sock.sendall(data)

    def send_touch(self, *args, **kwargs) -> None:
        self.send(encode_touch_event(*args, **kwargs))
