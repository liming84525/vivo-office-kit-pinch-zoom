"""端到端验证自动流程：自动找设备 -> 自动找投屏窗口 -> 映射坐标 -> 注入捏合。

用法:
    python tests/auto_flow.py --serial <serial> [--out live_auto]
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pinchzoom.adbutil import Adb  # noqa: E402
from pinchzoom.autodetect import discover_devices, find_mirror_windows, pick_device, pick_window  # noqa: E402
from pinchzoom.config import load_config  # noqa: E402
from pinchzoom.deviceinfo import query_display_info  # noqa: E402
from pinchzoom.injector import PinchInjector  # noqa: E402
from pinchzoom.mapper import ScreenMapper  # noqa: E402
from pinchzoom.server import ScrcpyServerSession, find_server_jar  # noqa: E402

ADB = None  # 留空=自动发现 adb.exe


def screenshot(adb: Adb, path: str) -> None:
    with open(path, "wb") as fh:
        subprocess.run(
            [adb.adb_path, "-s", adb.serial, "exec-out", "screencap", "-p"],
            stdout=fh, stderr=subprocess.DEVNULL, check=False, timeout=60,
        )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--serial", default=None)
    ap.add_argument("--out", default="live_auto")
    ap.add_argument("--factor", type=float, default=1.6)
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    adb = Adb(ADB, args.serial)

    print("1) 自动扫描设备")
    cfg = load_config()
    disc = discover_devices(
        adb,
        last_addr=cfg.get("last_addr", ""),
        fixed_addr=cfg.get("fixed_addr", ""),
        log=lambda msg: print(f"   · {msg}"),
    )
    devices = disc.devices
    for d in devices:
        print(f"   {d.serial}  来源={d.source}  状态={d.state}")
    device = pick_device(devices)
    if device is None:
        print("没有可用设备")
        if disc.unpaired:
            print("   原因：手机重置了无线调试配对，需要重新配对一次")
        return 2
    adb.serial = device.serial
    print(f"   -> 选中 {device.serial}")

    print("2) 建立控制通道")
    session = ScrcpyServerSession(adb, find_server_jar())
    connection = session.start()
    info = query_display_info(adb)
    print(f"   手机显示 {info.width}x{info.height}")

    print("3) 自动识别投屏窗口")
    candidates = find_mirror_windows(info.size)
    for c in candidates[:4]:
        print(f"   {c.title!r} 得分={c.score:.1f} 客户区={c.client_size} [{c.reason}]")
    best = pick_window(candidates)
    if best is None:
        print("   没有找到投屏窗口")
        session.stop()
        return 2
    print(f"   -> 选中 {best.title!r}")

    print("4) 建立窗口->设备映射")
    mapper = ScreenMapper.fit(best.client_size, info.size)
    print(f"   画面矩形 {mapper.content.as_tuple()}  客户区 {best.client_size}  设备 {info.size}")

    # 取窗口客户区正中央对应的设备坐标
    cw, ch = best.client_size
    device_point = mapper.to_device(cw / 2, ch / 2)
    print(f"   窗口中心 -> 设备坐标 {device_point}")

    before = os.path.join(args.out, "before.png")
    after = os.path.join(args.out, "after.png")
    screenshot(adb, before)

    print(f"5) 在该点注入 {args.factor}x 捏合")
    injector = PinchInjector(connection=connection, display_size=info.size)
    injector.start()
    injector.zoom(device_point, args.factor)
    time.sleep(1.2)
    injector.stop()
    screenshot(adb, after)
    session.stop()

    print(f"截图: {before} / {after}")
    print("OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
