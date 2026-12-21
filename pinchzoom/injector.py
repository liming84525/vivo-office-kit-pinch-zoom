"""把一次捏合手势变成一串控制消息并写进控制通道。

发送顺序（对应 scrcpy server 的多指语义）：
  DOWN(a) -> DOWN(b)                 服务端会把第二条转成 ACTION_POINTER_DOWN
  MOVE(a) -> MOVE(b) ...             连续帧，App 的 ScaleGestureDetector 靠它算缩放
  UP(b)   -> UP(a)                   先抬后按的手指，服务端转成 ACTION_POINTER_UP
"""

from __future__ import annotations

import queue
import threading
import time
from dataclasses import dataclass, field

from .gesture import build_pinch, default_span
from .protocol import (
    ACTION_DOWN,
    ACTION_MOVE,
    ACTION_UP,
    FINGER_A,
    FINGER_B,
    ControlConnection,
    encode_touch_event,
)


@dataclass
class ZoomRequest:
    center: tuple[int, int]
    factor: float           # >1 放大，<1 缩小
    angle_deg: float = 0.0
    frames: int = 14
    duration_ms: int = 260
    generation: int = 0


@dataclass
class PinchInjector:
    connection: ControlConnection
    display_size: tuple[int, int]
    on_error: object = None          # 可选回调 error(Exception)
    on_state: object = None          # 可选回调 state(str)

    _queue: "queue.Queue[ZoomRequest]" = field(default_factory=queue.Queue)
    _worker: threading.Thread | None = field(default=None, init=False)
    _stop: threading.Event = field(default_factory=threading.Event, init=False)
    _generation: int = field(default=0, init=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False)

    # -- 生命周期 ---------------------------------------------------------
    def start(self) -> None:
        if self._worker is not None:
            return
        self._stop.clear()
        self._worker = threading.Thread(target=self._run, name="pinch-injector", daemon=True)
        self._worker.start()

    def stop(self) -> None:
        self._stop.set()
        if self._worker is not None:
            self._worker.join(timeout=2)
            self._worker = None

    # -- 对外接口 ---------------------------------------------------------
    def zoom(self, center: tuple[int, int], factor: float, angle_deg: float = 0.0,
             frames: int = 14, duration_ms: int = 260) -> None:
        """排队一次缩放；同一时刻只保留最新的一次请求。"""
        if factor <= 0:
            return
        with self._lock:
            self._generation += 1
            req = ZoomRequest(center, factor, angle_deg, frames, duration_ms, self._generation)
        try:
            self._queue.get_nowait()
        except queue.Empty:
            pass
        self._queue.put_nowait(req)

    # -- 内部 -------------------------------------------------------------
    def _notify_state(self, state: str) -> None:
        if callable(self.on_state):
            try:
                self.on_state(state)
            except Exception:
                pass

    def _notify_error(self, exc: Exception) -> None:
        if callable(self.on_error):
            try:
                self.on_error(exc)
            except Exception:
                pass

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                req = self._queue.get(timeout=0.2)
            except queue.Empty:
                continue
            if req.generation != self._generation:
                continue  # 已被更新的请求取代
            try:
                self._run_pinch(req)
            except Exception as exc:
                self._notify_error(exc)
                return

    def _run_pinch(self, req: ZoomRequest) -> None:
        w, h = self.display_size
        span0 = default_span(self.display_size)
        span1 = span0 * req.factor
        frames = build_pinch(
            center=req.center,
            span_start=span0,
            span_end=span1,
            angle_deg=req.angle_deg,
            frames=req.frames,
            display_size=self.display_size,
        )

        self._notify_state("pinching")
        try:
            # 双指同时按下
            self._send(ACTION_DOWN, FINGER_A, frames[0].a, w, h, 1.0)
            self._send(ACTION_DOWN, FINGER_B, frames[0].b, w, h, 1.0)

            step_delay = max(0.0, req.duration_ms / 1000.0 / max(1, len(frames) - 1))
            for frame in frames[1:]:
                if self._stop.is_set() or not self._queue.empty():
                    break
                self._send(ACTION_MOVE, FINGER_A, frame.a, w, h, 1.0)
                self._send(ACTION_MOVE, FINGER_B, frame.b, w, h, 1.0)
                time.sleep(step_delay)

            # 收尾：先把两根手指都抬起来，避免残留按下状态
            last = frames[-1]
            self._send(ACTION_UP, FINGER_B, last.b, w, h, 0.0)
            self._send(ACTION_UP, FINGER_A, last.a, w, h, 0.0)
        except Exception:
            # 通道异常时也要尽力抬起手指，避免手机上留下「一直按着」
            try:
                self._send(ACTION_UP, FINGER_B, frames[-1].b, w, h, 0.0)
                self._send(ACTION_UP, FINGER_A, frames[-1].a, w, h, 0.0)
            except Exception:
                pass
            raise
        finally:
            self._notify_state("idle")

    def _send(self, action: int, pointer_id: int, point: tuple[int, int],
              w: int, h: int, pressure: float) -> None:
        self.connection.send(
            encode_touch_event(
                action=action,
                pointer_id=pointer_id,
                x=point[0],
                y=point[1],
                screen_width=w,
                screen_height=h,
                pressure=pressure,
                action_button=0,
                buttons=0,
            )
        )
