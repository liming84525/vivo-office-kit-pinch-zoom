"""双指捏合轨迹生成。

Android 的 ScaleGestureDetector 认的是「两根手指的间距变化」，所以这里生成的
轨迹必须是：两指同时按下 -> 同步匀速分开/靠拢 -> 同时抬起，中间给足 MOVE 帧。
"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass
class PinchFrame:
    """一帧里两根手指各自的位置（设备像素）。"""
    a: tuple[int, int]
    b: tuple[int, int]


def _clamp_point(point: tuple[float, float], size: tuple[int, int]) -> tuple[int, int]:
    w, h = size
    x = int(round(min(max(point[0], 0), max(0, w - 1))))
    y = int(round(min(max(point[1], 0), max(0, h - 1))))
    return x, y


def build_pinch(
    center: tuple[int, int],
    span_start: float,
    span_end: float,
    angle_deg: float = 0.0,
    frames: int = 14,
    display_size: tuple[int, int] = (1080, 2400),
) -> list[PinchFrame]:
    """生成一次捏合的逐帧轨迹。

    span_start / span_end 是两指之间的直线距离（像素）。
    frames 至少为 2；实际发送时首帧是双指按下，末帧是双指抬起。
    """
    frames = max(2, int(frames))
    theta = math.radians(angle_deg)
    ux, uy = math.cos(theta), math.sin(theta)

    cx, cy = float(center[0]), float(center[1])
    out: list[PinchFrame] = []
    for i in range(frames):
        t = i / (frames - 1)
        span = span_start + (span_end - span_start) * t
        half = span / 2.0
        p_a = (cx + ux * half, cy + uy * half)
        p_b = (cx - ux * half, cy - uy * half)
        out.append(PinchFrame(_clamp_point(p_a, display_size), _clamp_point(p_b, display_size)))
    return out


def default_span(display_size: tuple[int, int]) -> float:
    """一次捏合的默认起始间距：屏幕短边的 28%。"""
    w, h = display_size
    return 0.28 * min(w, h)


def span_for_factor(display_size: tuple[int, int], factor: float) -> float:
    """按缩放倍率算出目标间距（相对起始间距）。"""
    return default_span(display_size) * max(0.05, factor)
