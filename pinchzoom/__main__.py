"""命令行入口。

  python -m pinchzoom                 启动图形界面
  python -m pinchzoom selftest        离线自检（不需要手机）
  python -m pinchzoom probe           打印设备信息（需要 adb 设备）
  python -m pinchzoom pinch --x 500 --y 800 --factor 1.5
"""

from __future__ import annotations

import argparse
import sys


def _selftest() -> int:
    from .selftest import run_all
    return 0 if run_all() else 1


def _probe(args) -> int:
    from .adbutil import Adb, AdbError
    from .deviceinfo import query_display_info
    from .server import find_server_jar

    try:
        adb = Adb(args.adb, args.serial)
        print(f"adb: {adb.adb_path}")
        devices = adb.devices()
        if not devices:
            print("没有 adb 设备。请开启手机「开发者选项 → 无线调试」并配对。")
            return 2
        for dev in devices:
            print(f"  {dev['serial']}  {dev['state']}")
        online = [d for d in devices if d["state"] == "device"]
        if not online:
            return 2
        adb.serial = args.serial or online[0]["serial"]
        info = query_display_info(adb)
        print(f"设备: {adb.serial}")
        print(f"显示: {info.width}x{info.height}  旋转 {info.rotation * 90}°  物理 {info.natural_width}x{info.natural_height}")
        print(f"server jar: {find_server_jar()}")
    except (AdbError, RuntimeError) as exc:
        print(f"错误: {exc}")
        return 2
    return 0


def _pinch(args) -> int:
    from .adbutil import Adb, AdbError
    from .deviceinfo import query_display_info
    from .injector import PinchInjector
    from .protocol import ControlConnection
    from .server import ScrcpyServerSession, find_server_jar

    try:
        adb = Adb(args.adb, args.serial)
        online = [d for d in adb.devices() if d["state"] == "device"]
        if not online:
            print("没有可用的 adb 设备")
            return 2
        adb.serial = args.serial or online[0]["serial"]
        session = ScrcpyServerSession(adb, find_server_jar())
        connection = session.start()
        info = query_display_info(adb)
        injector = PinchInjector(connection=connection, display_size=info.size)
        injector.start()
        injector.zoom((args.x, args.y), args.factor, angle_deg=args.angle)
        import time
        time.sleep(1.0)
        injector.stop()
        session.stop()
        print(f"已注入 {args.factor}x 捏合 @ ({args.x}, {args.y})")
    except (AdbError, RuntimeError) as exc:
        print(f"错误: {exc}")
        return 2
    return 0


def _pair(args) -> int:
    from .adbutil import Adb, AdbError, explain_pair_failure

    try:
        adb = Adb(args.adb)
        res = adb.pair(args.addr, args.code)
        print(f"配对 {args.addr}: {(res.stdout or res.stderr).strip()}")
        if not res.ok:
            print(explain_pair_failure((res.stderr or res.stdout).strip()))
            return 2
        target = args.connect or args.addr
        cres = adb.connect(target)
        print(f"连接 {target}: {(cres.stdout or cres.stderr).strip()}")
        if not cres.ok:
            return 2
        for dev in adb.devices():
            print(f"  {dev['serial']}  {dev['state']}")
    except (AdbError, RuntimeError) as exc:
        print(f"错误: {exc}")
        return 2
    return 0


def _discover(args) -> int:
    """多路兜底地找手机，并把每一步的结果打印出来（排查用）。"""
    from .adbutil import Adb, AdbError
    from .autodetect import discover_devices, pick_device
    from .config import load_config

    cfg = load_config()
    try:
        adb = Adb(args.adb)
        adb.start_server()
        print(f"adb: {adb.adb_path}")
        disc = discover_devices(
            adb,
            last_addr=cfg.get("last_addr", ""),
            fixed_addr=cfg.get("fixed_addr", ""),
            log=lambda msg: print(f"  · {msg}"),
        )
        print("设备：")
        for dev in disc.devices:
            print(f"  {dev.serial}  来源={dev.source}  状态={dev.state}  {dev.note}")
        if disc.pair_addr:
            print(f"配对地址: {disc.pair_addr}")
        if disc.connect_addr:
            print(f"连接地址: {disc.connect_addr}")
        device = pick_device(disc.devices)
        if device is None:
            print("没找到可用设备。")
            if disc.unpaired:
                print("原因：手机重置了无线调试配对 —— 需要重新配对一次（手机「使用配对码配对设备」）。")
            elif disc.mdns_repaired:
                print("原因：mDNS 响应器刚重启过，再点一次「一键开始」即可。")
            return 2
        print(f"选中: {device.serial}")
        return 0
    except (AdbError, RuntimeError) as exc:
        print(f"错误: {exc}")
        return 2


def _version(_args) -> int:
    from . import __version__

    print(f"PinchZoom {__version__}")
    return 0


def main(argv: list[str] | None = None) -> int:
    from .console import enable_utf8_console

    enable_utf8_console()
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "selftest":
        return _selftest()
    if argv and argv[0] == "version":
        return _version(argv[1:])
    if argv and argv[0] == "discover":
        ap = argparse.ArgumentParser(prog="discover")
        ap.add_argument("--adb", default=None)
        return _discover(ap.parse_args(argv[1:]))
    if argv and argv[0] == "probe":
        ap = argparse.ArgumentParser(prog="probe")
        ap.add_argument("--adb", default=None)
        ap.add_argument("--serial", default=None)
        return _probe(ap.parse_args(argv[1:]))
    if argv and argv[0] == "pair":
        ap = argparse.ArgumentParser(prog="pair")
        ap.add_argument("--addr", required=True, help="配对码界面的 IP:端口")
        ap.add_argument("--code", required=True, help="6 位配对码")
        ap.add_argument("--connect", default=None, help="无线调试主界面的 IP:端口")
        ap.add_argument("--adb", default=None)
        return _pair(ap.parse_args(argv[1:]))
    if argv and argv[0] == "pinch":
        ap = argparse.ArgumentParser(prog="pinch")
        ap.add_argument("--adb", default=None)
        ap.add_argument("--serial", default=None)
        ap.add_argument("--x", type=int, required=True)
        ap.add_argument("--y", type=int, required=True)
        ap.add_argument("--factor", type=float, default=1.5)
        ap.add_argument("--angle", type=float, default=0.0)
        return _pinch(ap.parse_args(argv[1:]))

    from .ui import PinchZoomApp
    PinchZoomApp().run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
