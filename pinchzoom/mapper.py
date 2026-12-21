"""投屏窗口坐标 <-> 手机屏幕坐标的映射。

投屏工具（vivo 办公套件）把手机画面画在窗口里的某个矩形区域，本模块负责
把「鼠标在窗口里的位置」换算成「手机屏幕像素位置」。

映射由两部分组成：
  content: 手机画面在窗口客户区里的矩形（客户区坐标，左上原点）
  device : 手机当前方向下的显示尺寸（设备像素）
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Rect:
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return max(1, self.right - self.left)

    @property
    def height(self) -> int:
        return max(1, self.bottom - self.top)

    def as_tuple(self) -> tuple[int, int, int, int]:
        return self.left, self.top, self.right, self.bottom

    @classmethod
    def from_tuple(cls, values) -> "Rect":
        left, top, right, bottom = values
        return cls(int(left), int(top), int(right), int(bottom))


class ScreenMapper:
    def __init__(self, content: Rect, client_size: tuple[int, int],
                 device_size: tuple[int, int]):
        self.content = content
        self.client_size = client_size
        self.device_size = device_size

    # -- 构造 -------------------------------------------------------------
    @classmethod
    def fit(cls, client_size: tuple[int, int], device_size: tuple[int, int]) -> "ScreenMapper":
        """按等比适配（letterbox）推算手机画面在客户区里的位置。"""
        cw, ch = client_size
        dw, dh = device_size
        if cw <= 0 or ch <= 0 or dw <= 0 or dh <= 0:
            return cls(Rect(0, 0, 1, 1), client_size, device_size)
        scale = min(cw / dw, ch / dh)
        w = dw * scale
        h = dh * scale
        left = (cw - w) / 2
        top = (ch - h) / 2
        return cls(
            Rect(int(round(left)), int(round(top)),
                 int(round(left + w)), int(round(top + h))),
            client_size, device_size,
        )

    @classmethod
    def stretch(cls, client_size: tuple[int, int], device_size: tuple[int, int]) -> "ScreenMapper":
        """画面被拉伸铺满客户区时的映射。"""
        cw, ch = client_size
        return cls(Rect(0, 0, cw, ch), client_size, device_size)

    # -- 换算 -------------------------------------------------------------
    def to_device(self, client_x: float, client_y: float) -> tuple[int, int]:
        rect = self.content
        dw, dh = self.device_size
        # 用 (width-1)/(height-1) 归一化，画面首末像素能精确对上设备首末像素
        fx = (client_x - rect.left) / max(1, rect.width - 1)
        fy = (client_y - rect.top) / max(1, rect.height - 1)
        fx = min(max(fx, 0.0), 1.0)
        fy = min(max(fy, 0.0), 1.0)
        dx = int(round(fx * (dw - 1)))
        dy = int(round(fy * (dh - 1)))
        return dx, dy

    def to_client(self, device_x: float, device_y: float) -> tuple[float, float]:
        rect = self.content
        dw, dh = self.device_size
        cx = rect.left + (device_x / max(1, dw - 1)) * rect.width
        cy = rect.top + (device_y / max(1, dh - 1)) * rect.height
        return cx, cy

    def contains_client_point(self, x: float, y: float) -> bool:
        r = self.content
        return r.left <= x < r.right and r.top <= y < r.bottom
