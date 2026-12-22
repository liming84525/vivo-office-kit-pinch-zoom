"""配置持久化（存 %APPDATA%\\PinchZoom\\config.json）。"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

DEFAULTS: dict[str, Any] = {
    "adb_path": "",                 # 留空=自动发现
    "serial": "",                   # adb 设备序列号
    "last_addr": "",                # 上一次连成功的地址（IP:端口），端口没变时直接可用
    "fixed_addr": "",               # USB 固定端口 <IP>:5555，连过就不受无线调试开关影响
    "window_keywords": "vivo",      # 投屏窗口标题关键字（逗号分隔）
    "zoom_step": 1.12,              # 每个滚轮刻度的倍率
    "angle_deg": 0.0,               # 捏合方向：0=水平，45=对角
    "frames": 14,
    "duration_ms": 260,
    "center_mode": "cursor",        # cursor=鼠标位置 / window=窗口中心
    "hook_enabled": True,
    "calibration": None,            # {"rect": [l,t,r,b]} 客户区坐标
}


def config_dir() -> Path:
    base = os.environ.get("APPDATA")
    if base:
        return Path(base) / "PinchZoom"
    return Path.home() / ".pinchzoom"


def config_path() -> Path:
    return config_dir() / "config.json"


def load_config() -> dict[str, Any]:
    data = dict(DEFAULTS)
    path = config_path()
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for key in DEFAULTS:
                    if key in raw:
                        data[key] = raw[key]
        except Exception:
            pass
    return data


def save_config(data: dict[str, Any]) -> None:
    path = config_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass
