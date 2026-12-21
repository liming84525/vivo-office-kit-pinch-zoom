"""真机验证脚本：截图 -> 注入双指 -> 再截图，供人工/自动比对。

用法:
    python tests/live_check.py --serial <serial> [--out 目录] [--app web|gallery|none]
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pinchzoom.adbutil import Adb  # noqa: E402
from pinchzoom.deviceinfo import query_display_info  # noqa: E402
from pinchzoom.injector import PinchInjector  # noqa: E402
from pinchzoom.server import ScrcpyServerSession, find_server_jar  # noqa: E402

ADB = None  # 留空=自动发现 adb.exe


def screenshot(adb: Adb, path: str) -> None:
    with open(path, "wb") as fh:
        subprocess.run(
            [adb.adb_path, "-s", adb.serial, "exec-out", "screencap", "-p"],
            stdout=fh, stderr=subprocess.DEVNULL, check=False, timeout=60,
        )


def open_target(adb: Adb, app: str) -> None:
    if app == "web":
        adb.shell('am start -a android.intent.action.VIEW -d "https://example.com"')
    elif app == "gallery":
        adb.shell("am start -n com.vivo.gallery/.MainActivity")
    time.sleep(4)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--serial", required=True)
    ap.add_argument("--out", default="live_out")
    ap.add_argument("--app", default="web")
    ap.add_argument("--factor", type=float, default=1.6)
    ap.add_argument("--x", type=int, default=None)
    ap.add_argument("--y", type=int, default=None)
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    adb = Adb(ADB, args.serial)
    info = query_display_info(adb)
    print(f"设备 {adb.serial}  显示 {info.width}x{info.height} 旋转 {info.rotation * 90}°")

    if args.app != "none":
        open_target(adb, args.app)
        time.sleep(2)

    before = os.path.join(args.out, "before.png")
    after = os.path.join(args.out, "after.png")
    screenshot(adb, before)
    print(f"截图(前): {before}")

    session = ScrcpyServerSession(adb, find_server_jar())
    connection = session.start()
    print("控制通道已建立")

    injector = PinchInjector(connection=connection, display_size=info.size)
    injector.start()
    x = args.x if args.x is not None else info.width // 2
    y = args.y if args.y is not None else info.height // 2
    injector.zoom((x, y), args.factor)
    time.sleep(1.2)
    injector.stop()
    session.stop()

    screenshot(adb, after)
    print(f"截图(后): {after}")

    size_before = os.path.getsize(before)
    size_after = os.path.getsize(after)
    same = os.path.getsize(before) == os.path.getsize(after)
    print(f"文件大小 前={size_before} 后={size_after}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
