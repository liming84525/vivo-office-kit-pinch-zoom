"""投屏双指缩放助手 —— 主界面（Tkinter）。

工作方式：
  1. 通过 adb（无线调试）连上手机
  2. 拉起 scrcpy server 的「纯控制通道」，拿到一条可注入多点触控的链路
  3. 标定 vivo 办公套件投屏窗口里手机画面的位置
  4. 在投屏窗口上 Ctrl+滚轮  ->  以鼠标位置为中心注入一次真·双指捏合
"""

from __future__ import annotations

import queue
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

from . import __version__, winapi
from .adbutil import Adb, AdbError, explain_pair_failure, normalize_pair_code
from .autodetect import (
    Discovery,
    discover_devices,
    find_mirror_windows,
    pick_device,
    pick_window,
)
from .config import load_config, save_config
from .deviceinfo import DisplayInfo, query_display_info
from .injector import PinchInjector
from .mapper import Rect, ScreenMapper
from .server import ScrcpyServerSession, ServerError, find_server_jar
from .winhook import MouseWheelHook

class CalibrationOverlay(tk.Toplevel):
    """全屏半透明遮罩，让用户框选投屏窗口里的手机画面区域。"""

    def __init__(self, master: tk.Tk, on_done):
        super().__init__(master)
        self.on_done = on_done
        self.start_point: tuple[int, int] | None = None
        self.rect_id = None

        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.attributes("-alpha", 0.25)
        self.geometry(f"{self.winfo_screenwidth()}x{self.winfo_screenheight()}+0+0")
        self.configure(bg="#1b1b1b", cursor="crosshair")

        self.canvas = tk.Canvas(self, bg="#1b1b1b", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.create_text(
            24, 24, anchor="nw", fill="#ffffff",
            text="拖动鼠标框选：投屏窗口里手机画面的区域（按 Esc 取消）",
        )
        self.canvas.bind("<Button-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Escape>", lambda _e: self._cancel())
        self.focus_force()

    def _on_press(self, event):
        self.start_point = (event.x_root, event.y_root)
        if self.rect_id is not None:
            self.canvas.delete(self.rect_id)
        self.rect_id = self.canvas.create_rectangle(
            event.x_root, event.y_root, event.x_root, event.y_root,
            outline="#4fc3f7", width=3,
        )

    def _on_drag(self, event):
        if self.start_point and self.rect_id is not None:
            x0, y0 = self.start_point
            self.canvas.coords(self.rect_id, x0, y0, event.x_root, event.y_root)

    def _on_release(self, event):
        if not self.start_point:
            return
        x0, y0 = self.start_point
        x1, y1 = event.x_root, event.y_root
        self._cancel()
        left, right = sorted((x0, x1))
        top, bottom = sorted((y0, y1))
        if right - left < 20 or bottom - top < 20:
            return
        self.on_done((left, top, right, bottom))

    def _cancel(self):
        try:
            self.destroy()
        except tk.TclError:
            pass


class WindowPicker(tk.Toplevel):
    """从候选窗口里挑一个投屏窗口。"""

    def __init__(self, master: tk.Tk, candidates: list[tuple[int, str, str]]):
        super().__init__(master)
        self.title("选择投屏窗口")
        self.result: int | None = None
        self.candidates = candidates
        self.geometry("560x320")

        listbox = tk.Listbox(self, font=("Microsoft YaHei UI", 10))
        for hwnd, title, cls in candidates:
            listbox.insert("end", f"{title}   [{cls}]")
        listbox.pack(fill="both", expand=True, padx=10, pady=10)
        listbox.bind("<Double-Button-1>", self._pick)

        row = ttk.Frame(self)
        row.pack(pady=(0, 10))
        ttk.Button(row, text="确定", command=self._pick_current).pack(side="left")
        ttk.Button(row, text="取消", command=self.destroy).pack(side="left", padx=8)
        self.listbox = listbox

    def _pick_current(self):
        selection = self.listbox.curselection()
        if selection:
            self.result = self.candidates[selection[0]][0]
            self.destroy()

    def _pick(self, _event):
        self._pick_current()


class PinchZoomApp:
    def __init__(self):
        self.config = load_config()
        self.adb: Adb | None = None
        self.session: ScrcpyServerSession | None = None
        self.connection = None
        self.injector: PinchInjector | None = None
        self.display: DisplayInfo | None = None
        self.target_hwnd: int | None = None
        self.mapper: ScreenMapper | None = None
        self.hook: MouseWheelHook | None = None
        self._events: queue.Queue = queue.Queue()
        self._lock = threading.Lock()
        self._mdns_connect: str | None = None
        self._discovery = Discovery()
        self._pair_var: tk.StringVar | None = None

        self.root = tk.Tk()
        self.root.title(f"PinchZoom v{__version__} · 投屏双指缩放助手")
        self.root.geometry("660x560")
        self.root.minsize(620, 480)

        self._build_ui()
        self._load_config_to_ui()
        self._start_hook()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(100, self._poll_events)
        self.root.after(400, self._scan_devices_only)
        self.log("就绪。点「一键开始」会自动找手机和投屏窗口。")

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        pad = {"padx": 8, "pady": 4}

        # 一键开始
        top = ttk.LabelFrame(self.root, text="开始")
        top.pack(fill="x", **pad)
        row0 = ttk.Frame(top)
        row0.pack(fill="x", padx=6, pady=(6, 2))
        ttk.Button(row0, text="① 一键开始（自动找手机 + 自动找投屏窗口）",
                   command=self._auto_start).pack(side="left")
        self.var_ready = tk.StringVar(value="用法：鼠标移到投屏窗口的手机画面上，按住 Ctrl 滚轮 = 放大/缩小")
        ttk.Label(top, textvariable=self.var_ready, foreground="#1a5fb4").pack(
            fill="x", padx=10, pady=(0, 4))

        # 设备
        dev = ttk.LabelFrame(self.root, text="1 · 设备连接")
        dev.pack(fill="x", **pad)
        row1 = ttk.Frame(dev)
        row1.pack(fill="x", padx=6, pady=4)
        ttk.Label(row1, text="adb:").pack(side="left")
        self.var_adb = tk.StringVar()
        ttk.Entry(row1, textvariable=self.var_adb, width=26).pack(side="left", padx=4)
        ttk.Button(row1, text="自动", command=self._auto_adb).pack(side="left")
        ttk.Button(row1, text="无线调试配对", command=self._pair_dialog).pack(side="left", padx=4)
        ttk.Button(row1, text="用 USB 固定端口", command=self._fix_port_usb).pack(side="left", padx=4)

        row2 = ttk.Frame(dev)
        row2.pack(fill="x", padx=6, pady=4)
        ttk.Label(row2, text="序列号:").pack(side="left")
        self.var_serial = tk.StringVar()
        ttk.Entry(row2, textvariable=self.var_serial, width=26).pack(side="left", padx=4)
        ttk.Button(row2, text="刷新设备", command=self._refresh_devices).pack(side="left")
        ttk.Button(row2, text="连接", command=self._connect).pack(side="left", padx=4)
        ttk.Button(row2, text="断开", command=self._disconnect).pack(side="left")

        # 投屏窗口
        win = ttk.LabelFrame(self.root, text="2 · 投屏窗口")
        win.pack(fill="x", **pad)
        row3 = ttk.Frame(win)
        row3.pack(fill="x", padx=6, pady=4)
        ttk.Label(row3, text="标题关键字:").pack(side="left")
        self.var_keywords = tk.StringVar()
        ttk.Entry(row3, textvariable=self.var_keywords, width=26).pack(side="left", padx=4)
        ttk.Button(row3, text="选择窗口", command=self._pick_window).pack(side="left")
        ttk.Button(row3, text="框选标定", command=self._calibrate).pack(side="left", padx=4)
        self.var_target = tk.StringVar(value="（未选择）")
        ttk.Label(win, textvariable=self.var_target).pack(fill="x", padx=10, pady=(0, 4))

        # 缩放参数
        zoom = ttk.LabelFrame(self.root, text="3 · 缩放")
        zoom.pack(fill="x", **pad)
        row4 = ttk.Frame(zoom)
        row4.pack(fill="x", padx=6, pady=4)
        ttk.Label(row4, text="每档倍率:").pack(side="left")
        self.var_step = tk.StringVar()
        ttk.Entry(row4, textvariable=self.var_step, width=7).pack(side="left", padx=4)
        ttk.Label(row4, text="角度(度):").pack(side="left", padx=(10, 0))
        self.var_angle = tk.StringVar()
        ttk.Entry(row4, textvariable=self.var_angle, width=7).pack(side="left", padx=4)
        ttk.Label(row4, text="中心:").pack(side="left", padx=(10, 0))
        self.var_center = tk.StringVar()
        self.cb_center = ttk.Combobox(row4, textvariable=self.var_center, width=10,
                                      values=("鼠标位置", "窗口中心"), state="readonly")
        self.cb_center.pack(side="left", padx=4)

        row5 = ttk.Frame(zoom)
        row5.pack(fill="x", padx=6, pady=4)
        self.var_hook = tk.BooleanVar()
        ttk.Checkbutton(row5, text="在投屏窗口上 Ctrl+滚轮 即缩放（吞掉原滚轮事件）",
                        variable=self.var_hook).pack(side="left")
        row6 = ttk.Frame(zoom)
        row6.pack(fill="x", padx=6, pady=(0, 6))
        ttk.Button(row6, text="放大", command=lambda: self._zoom_button(1)).pack(side="left")
        ttk.Button(row6, text="缩小", command=lambda: self._zoom_button(-1)).pack(side="left", padx=6)
        ttk.Button(row6, text="测试双指(屏幕中心)", command=self._zoom_test).pack(side="left")
        self.var_status = tk.StringVar(value="状态：未连接")
        ttk.Label(zoom, textvariable=self.var_status).pack(fill="x", padx=10, pady=(0, 4))

        # 日志
        logf = ttk.LabelFrame(self.root, text="日志")
        logf.pack(fill="both", expand=True, **pad)
        self.log_text = tk.Text(logf, height=10, font=("Consolas", 9), wrap="none")
        sb = ttk.Scrollbar(logf, orient="vertical", command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=sb.set)
        self.log_text.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

    def _load_config_to_ui(self):
        self.var_adb.set(self.config.get("adb_path", ""))
        self.var_serial.set(self.config.get("serial", ""))
        self.var_keywords.set(self.config.get("window_keywords", "vivo"))
        self.var_step.set(str(self.config.get("zoom_step", 1.12)))
        self.var_angle.set(str(self.config.get("angle_deg", 0.0)))
        self.var_center.set("鼠标位置" if self.config.get("center_mode", "cursor") == "cursor" else "窗口中心")
        self.var_hook.set(bool(self.config.get("hook_enabled", True)))

    def _collect_config(self) -> None:
        try:
            self.config["adb_path"] = self.var_adb.get().strip()
            self.config["serial"] = self.var_serial.get().strip()
            self.config["window_keywords"] = self.var_keywords.get().strip() or "vivo"
            self.config["zoom_step"] = max(1.01, min(3.0, float(self.var_step.get())))
            self.config["angle_deg"] = float(self.var_angle.get())
            self.config["center_mode"] = "cursor" if self.var_center.get() == "鼠标位置" else "window"
            self.config["hook_enabled"] = bool(self.var_hook.get())
        except Exception:
            pass
        save_config(self.config)

    # ------------------------------------------------------------- 日志/状态
    def log(self, message: str) -> None:
        self._events.put(("log", message))

    def set_status(self, message: str) -> None:
        self._events.put(("status", message))

    def _poll_events(self) -> None:
        try:
            while True:
                kind, payload = self._events.get_nowait()
                if kind == "log":
                    self.log_text.insert("end", payload + "\n")
                    self.log_text.see("end")
                elif kind == "status":
                    self.var_status.set(f"状态：{payload}")
                elif kind == "pair_addr":
                    var = getattr(self, "_pair_var", None)
                    if var is not None:
                        var.set(payload)
                        self.log(f"自动填上配对地址: {payload}")
        except queue.Empty:
            pass
        self.root.after(100, self._poll_events)

    # ------------------------------------------------------------- 设备连接
    def _auto_adb(self):
        try:
            from .adbutil import find_adb
            self.var_adb.set(find_adb(self.var_adb.get().strip() or None))
            self.log(f"adb: {self.var_adb.get()}")
        except AdbError as exc:
            messagebox.showerror("adb", str(exc))

    def _make_adb(self) -> Adb:
        return Adb(self.var_adb.get().strip() or None, self.var_serial.get().strip() or None)

    def _mdns_services(self, adb: Adb) -> list[tuple[str, str, str]]:
        """mDNS 扫描；响应器挂掉时自动重启 adb 服务再试一次。

        adb 服务长时间运行会把自带的 mDNS 响应器搞挂，这时 `adb mdns services`
        静默返回空 —— 无线调试设备就再也发现不了了，表现为「第二天突然找不到手机」。
        """
        try:
            if not adb.mdns_available():
                self.log("adb 的 mDNS 响应器不可用，正在重启 adb 服务…")
                adb.restart_server()
                self.log("adb 服务已重启，重新扫描无线调试设备…")
        except AdbError as exc:
            self.log(f"检查 mDNS 失败: {exc}")
        try:
            return adb.mdns_services()
        except AdbError as exc:
            self.log(f"mDNS 扫描失败: {exc}")
            return []

    def _refresh_devices(self):
        try:
            adb = self._make_adb()
            disc = self._discover_devices(adb)
            self._discovery = disc
            if not disc.devices:
                self.log("没有检测到 adb 设备。手机需开启「开发者选项 → 无线调试」并配对。")
                return
            for dev in disc.devices:
                self.log(f"设备: {dev.serial}  来源={dev.source}  状态={dev.state}  {dev.note}")
            device = pick_device(disc.devices)
            if device is not None and not self.var_serial.get().strip():
                self.var_serial.set(device.serial)
        except AdbError as exc:
            self.log(f"错误: {exc}")

    def _discover_devices(self, adb: Adb) -> Discovery:
        """多路兜底找设备（USB / 固定端口 / 上次地址 / mDNS）。"""
        return discover_devices(
            adb,
            last_addr=self.config.get("last_addr", ""),
            fixed_addr=self.config.get("fixed_addr", ""),
            log=self.log,
        )

    def _pair_dialog(self):
        dlg = tk.Toplevel(self.root)
        dlg.title("无线调试配对")
        dlg.geometry("470x300")
        ttk.Label(dlg, text="手机：设置 → 开发者选项 → 无线调试 → 点「使用配对码配对设备」\n"
                            "手机会弹出一个 IP 地址和端口 + 6 位配对码\n"
                            "IP:端口 点「自动发现」自动填，配对码照着手机输入").pack(
            anchor="w", padx=10, pady=(10, 4))
        row = ttk.Frame(dlg)
        row.pack(fill="x", padx=10)
        ttk.Label(row, text="IP:端口").pack(side="left")
        var_addr = tk.StringVar(value=self._discovery.pair_addr or "")
        self._pair_var = var_addr
        ttk.Entry(row, textvariable=var_addr, width=24).pack(side="left", padx=4)
        ttk.Button(row, text="自动发现", command=lambda: self._discover(dlg, var_addr)).pack(side="left")
        row2 = ttk.Frame(dlg)
        row2.pack(fill="x", padx=10, pady=6)
        ttk.Label(row2, text="配对码").pack(side="left")
        var_code = tk.StringVar()
        ttk.Entry(row2, textvariable=var_code, width=24).pack(side="left", padx=4)
        row3 = ttk.Frame(dlg)
        row3.pack(fill="x", padx=10, pady=8)
        ttk.Button(row3, text="配对", command=lambda: self._do_pair(dlg, var_addr.get(), var_code.get())).pack(side="left")
        if var_addr.get():
            ttk.Label(dlg, text="（已自动填好配对地址，只要填配对码就行）",
                      foreground="#1a5fb4").pack(anchor="w", padx=10)
        else:
            ttk.Label(dlg, text="（正在自动找配对地址，找到后会自动填上）",
                      foreground="#1a5fb4").pack(anchor="w", padx=10)
            threading.Thread(target=self._scan_pair_addr, daemon=True).start()

    def _scan_pair_addr(self) -> None:
        """后台等手机的配对广播出现，填进配对窗口。

        手机只有在打开「使用配对码配对设备」弹窗时才会广播配对端口，
        所以这个扫描要重试几次。
        """
        for attempt in range(6):
            try:
                adb = self._make_adb()
                services = self._mdns_services(adb)
                for _name, service, address in services:
                    if service == "_adb-tls-pairing._tcp":
                        self._events.put(("pair_addr", address))
                        return
            except Exception:
                pass
            if attempt < 5:
                time.sleep(1.5)
        self.log("没等到手机的配对广播，可以手动填 IP:端口 或再点一次「自动发现」")

    def _discover(self, dlg, var_addr) -> None:
        """用 adb 的 mDNS 发现手机广播出来的无线调试地址。"""
        try:
            adb = self._make_adb()
            services = self._mdns_services(adb)
            pairing = None
            connect = None
            for _name, service, address in services:
                if service == "_adb-tls-pairing._tcp":
                    pairing = pairing or address
                elif service == "_adb-tls-connect._tcp":
                    connect = connect or address
            self._mdns_connect = connect
            if pairing:
                var_addr.set(pairing)
                self.log(f"自动发现: 配对地址 {pairing}，连接地址 {connect}")
                messagebox.showinfo("自动发现", f"已找到配对地址：\n{pairing}\n\n请填写手机上的 6 位配对码。")
            else:
                messagebox.showwarning(
                    "自动发现",
                    "没发现配对地址。\n\n请确认：\n"
                    "1. 手机「开发者选项 → 无线调试」已打开\n"
                    "2. 手机上点了「使用配对码配对设备」，弹窗还开着\n"
                    "3. 手机和电脑连的是同一个 Wi-Fi",
                )
        except AdbError as exc:
            messagebox.showerror("自动发现失败", str(exc))

    def _do_pair(self, dlg, address: str, code: str):
        address = address.strip()
        code = normalize_pair_code(code)
        self._pair_var = None
        if not address or not code:
            messagebox.showwarning("配对", "请填写 IP:端口 和配对码")
            return
        if len(code) != 6:
            messagebox.showwarning("配对", f"配对码应该是 6 位数字，现在识别到 {len(code)} 位：{code}")
            return
        try:
            adb = self._make_adb()
            res = adb.pair(address, code)
            raw = (res.stdout or res.stderr or "").strip()
            self.log(f"配对 {address}: {raw}")
            if not res.ok:
                messagebox.showerror("配对失败", explain_pair_failure(raw))
                return
            dlg.destroy()
            self._auto_connect_after_pair()
        except AdbError as exc:
            messagebox.showerror("配对失败", str(exc))

    def _auto_connect_after_pair(self):
        """配对完直接连上：重新发现连接地址，连上并记下来。"""
        try:
            adb = self._make_adb()
            services = self._mdns_services(adb)
            connect = None
            for _name, service, address in services:
                if service == "_adb-tls-connect._tcp":
                    connect = connect or address
                    break
            if connect:
                self.var_serial.set(connect)
                self.config["last_addr"] = connect
                save_config(self.config)
                res = adb.connect(connect)
                self.log(f"连接 {connect}: {(res.stdout or res.stderr).strip()}")
                if self._connect_device(quiet=True):
                    self._auto_pick_window(quiet=False)
                    return
        except AdbError as exc:
            self.log(f"自动连接失败: {exc}")
        self._connect_dialog()

    def _connect_dialog(self):
        """用无线调试主界面的 IP:端口 执行 adb connect。"""
        dlg = tk.Toplevel(self.root)
        dlg.title("连接设备")
        dlg.geometry("400x170")
        ttk.Label(dlg, text="「无线调试」主界面显示的 IP 地址和端口").pack(anchor="w", padx=10, pady=(10, 4))
        row = ttk.Frame(dlg)
        row.pack(fill="x", padx=10)
        var_addr = tk.StringVar(value=self._mdns_connect or "")
        ttk.Entry(row, textvariable=var_addr, width=24).pack(side="left", padx=4)
        ttk.Button(row, text="自动发现", command=lambda: self._discover_connect(var_addr)).pack(side="left")
        row2 = ttk.Frame(dlg)
        row2.pack(fill="x", padx=10, pady=8)
        ttk.Button(row2, text="连接", command=lambda: self._do_connect(dlg, var_addr.get())).pack(side="left")

    def _discover_connect(self, var_addr) -> None:
        try:
            adb = self._make_adb()
            services = self._mdns_services(adb)
            connect = None
            for _name, service, address in services:
                if service == "_adb-tls-connect._tcp":
                    connect = connect or address
                    break
            if connect:
                var_addr.set(connect)
                self._mdns_connect = connect
                self.config["last_addr"] = connect
                save_config(self.config)
                self.log(f"自动发现连接地址: {connect}")
            else:
                messagebox.showwarning("自动发现", "没发现无线调试的连接地址。")
        except AdbError as exc:
            messagebox.showerror("自动发现失败", str(exc))

    def _do_connect(self, dlg, address: str):
        address = address.strip()
        if not address:
            messagebox.showwarning("连接", "请填写 IP 地址和端口")
            return
        try:
            adb = self._make_adb()
            res = adb.connect(address)
            out = (res.stdout or res.stderr).strip()
            self.log(f"连接 {address}: {out}")
            if res.ok and "connected" in out.lower():
                dlg.destroy()
                self._refresh_devices()
            else:
                messagebox.showerror("连接失败", out)
        except AdbError as exc:
            messagebox.showerror("连接失败", str(exc))

    def _connect(self):
        self._connect_device(quiet=False)

    def _connect_device(self, quiet: bool = False) -> bool:
        """建立控制通道。quiet=True 时不弹窗（供一键流程使用）。"""
        self._collect_config()
        try:
            adb = self._make_adb()
            adb.start_server()
            devices = [d for d in adb.devices() if d["state"] == "device"]
            if not devices:
                self.set_status("未连接：没有可用的 adb 设备")
                if not quiet:
                    messagebox.showwarning(
                        "连接",
                        "没有可用的 adb 设备。\n\n"
                        "请在手机上打开：设置 → 开发者选项 → 无线调试，"
                        "然后点「无线调试配对」完成一次配对。",
                    )
                return False
            serial = self.var_serial.get().strip()
            online_serials = [d["serial"] for d in devices]
            if serial and serial not in online_serials:
                # 存的序列号已经失效（手机换了端口 / 没连上），不能让它卡住整个流程
                self.log(f"序列号 {serial} 当前不在线，改用已连上的设备")
                self.var_serial.set("")
                serial = ""
            if not serial:
                serial = devices[0]["serial"]
                self.var_serial.set(serial)
            adb.serial = serial
            self.adb = adb

            self.set_status("正在启动控制通道…")
            self.log(f"连接设备 {serial}")
            session = ScrcpyServerSession(adb, find_server_jar())
            connection = session.start()
            self.session = session
            self.connection = connection

            self.display = query_display_info(adb)
            self.log(f"显示尺寸 {self.display.width}x{self.display.height}  旋转 {self.display.rotation * 90}°")

            self.injector = PinchInjector(
                connection=connection,
                display_size=self.display.size,
                on_error=lambda exc: self.log(f"注入错误: {exc}"),
                on_state=lambda state: None,
            )
            self.injector.start()
            self.set_status(f"已连接 {serial}")
            if ":" in serial:
                # 记下这个地址，明天端口没变的话可以直接用
                self.config["last_addr"] = serial
                save_config(self.config)
            self._update_mapper()
            return True
        except (AdbError, ServerError, RuntimeError) as exc:
            self.set_status("连接失败")
            self.log(f"错误: {exc}")
            if not quiet:
                messagebox.showerror("连接失败", str(exc))
            return False

    # ------------------------------------------------------- 一键自动化
    def _auto_start(self):
        """一键开始：自动找设备 -> 自动连接 -> 自动找投屏窗口。"""
        self.set_status("正在自动查找手机…")
        self.log("=== 一键开始 ===")
        try:
            adb = self._make_adb()
            adb.start_server()
            disc = self._discover_devices(adb)
            self._discovery = disc
            for cand in disc.devices:
                self.log(f"发现设备 {cand.serial}  来源={cand.source}  状态={cand.state}  {cand.note}")
            device = pick_device(disc.devices)
            if device is None:
                self.set_status("未找到手机")
                self._show_no_device_guide(disc)
                return
            self.var_serial.set(device.serial)
            self.log(f"选中设备 {device.serial}")

            if not self._connect_device(quiet=True):
                messagebox.showerror("连接失败", "自动连接没有成功，详情见日志。")
                return

            self._auto_pick_window(quiet=False)
        except (AdbError, ServerError, RuntimeError) as exc:
            self.set_status("自动启动失败")
            self.log(f"错误: {exc}")
            messagebox.showerror("自动启动失败", str(exc))

    def _show_no_device_guide(self, disc: Discovery | None = None):
        """找不到手机时，给出三条照着做就能连上的路。"""
        dlg = tk.Toplevel(self.root)
        dlg.title("没找到手机 —— 照着做就行")
        dlg.geometry("640x470")
        dlg.attributes("-topmost", True)

        reason = ""
        if disc is not None:
            if disc.mdns_repaired:
                reason = "（已自动重启 adb 服务修好 mDNS）"
            elif disc.unpaired:
                reason = "（手机把无线调试的配对关系重置了，要重新配对一次）"
            elif disc.connect_addr:
                reason = "（找到了手机地址但连不上，手机可能还没开无线调试）"
        ttk.Label(dlg, text=f"没找到手机 {reason}",
                  font=("Microsoft YaHei UI", 11, "bold")).pack(anchor="w", padx=14, pady=(12, 6))

        body = tk.Text(dlg, font=("Microsoft YaHei UI", 10), height=15, wrap="word")
        body.pack(fill="both", expand=True, padx=14)
        body.insert("1.0", (
            "① 只用无线（跟昨天一样的用法）\n"
            "    手机：设置 → 开发者选项 → 无线调试 → 点「使用配对码配对设备」\n"
            "    手机会弹出一个「IP 地址和端口」和 6 位配对码\n"
            "    点下面「重新配对」→ IP:端口 点「自动发现」自动填好，配对码照抄手机\n\n"
            "② 最省事（弄一次，以后天天都能连，不用再配对）\n"
            "    用数据线把手机插到电脑 → 手机「开发者选项」里打开「USB 调试」→\n"
            "    手机上弹「允许 USB 调试吗」点允许 → 点下面「用 USB 固定端口」\n\n"
            "③ 手动填地址\n"
            "    把手机「无线调试」主界面显示的 IP 地址和端口填进上面的「序列号」框，点「连接」"
        ))
        body.configure(state="disabled")

        row = ttk.Frame(dlg)
        row.pack(fill="x", padx=14, pady=10)
        ttk.Button(row, text="重新配对",
                   command=lambda: (dlg.destroy(), self._pair_dialog())).pack(side="left")
        ttk.Button(row, text="用 USB 固定端口",
                   command=lambda: (dlg.destroy(), self._fix_port_usb())).pack(side="left", padx=8)
        ttk.Button(row, text="手动填地址",
                   command=lambda: (dlg.destroy(), self._connect_dialog())).pack(side="left")
        ttk.Button(row, text="关闭", command=dlg.destroy).pack(side="right")

    def _fix_port_usb(self):
        """用 USB 把手机切成固定 TCP 端口 5555，以后每天直接连这个地址。

        普通 TCP 不走无线调试那套 TLS 配对，手机重启过、无线调试关掉都不影响。
        """
        try:
            adb = self._make_adb()
            adb.start_server()
            devices = [d for d in adb.devices() if d["state"] == "device"]
            usb = [d for d in devices if ":" not in d["serial"]]
            if not usb:
                messagebox.showwarning(
                    "USB 固定端口",
                    "没检测到用数据线连着的手机。\n\n"
                    "请按顺序做：\n"
                    "1. 用数据线把手机插到电脑\n"
                    "2. 手机：设置 → 开发者选项 → 打开「USB 调试」\n"
                    "3. 手机上弹「允许 USB 调试吗」→ 点「允许」\n"
                    "4. 回到这里再点一次「用 USB 固定端口」",
                )
                return
            serial = usb[0]["serial"]
            self.log(f"USB 设备: {serial}")
            ip = adb.wifi_ip(serial=serial)
            self.log(f"手机 WiFi IP: {ip or '取不到'}")

            res = adb.tcpip(5555, serial=serial)
            out = (res.stdout or res.stderr or "").strip()
            self.log(f"adb tcpip 5555: {out}")

            addr = None
            for _ in range(24):
                time.sleep(0.5)
                for d in adb.devices():
                    if d["state"] == "device" and d["serial"].endswith(":5555"):
                        addr = d["serial"]
                        break
                if addr:
                    break
            if not addr and ip:
                addr = f"{ip}:5555"
                cres = adb.connect(addr)
                self.log(f"连接 {addr}: {(cres.stdout or cres.stderr).strip()}")
                time.sleep(0.5)
                online = any(d["serial"] == addr and d["state"] == "device" for d in adb.devices())
                if not online:
                    addr = None
            if not addr:
                messagebox.showerror("USB 固定端口", "切换端口没有成功，详情看日志。")
                return

            self.config["fixed_addr"] = addr
            save_config(self.config)
            self.log(f"已固定端口 {addr}：以后直接连它，不用再开无线调试，也不用再配对")
            self.var_serial.set(addr)
            messagebox.showinfo(
                "USB 固定端口",
                f"搞定！\n\n以后直接连 {addr} 就行，\n"
                "不用再开手机的无线调试，也不用再配对了。\n\n"
                "（手机重启过以后需要再插一次 USB 重来这一步）",
            )
            self._auto_start()
        except (AdbError, RuntimeError) as exc:
            self.log(f"错误: {exc}")
            messagebox.showerror("USB 固定端口", str(exc))

    def _auto_pick_window(self, quiet: bool = False):
        """按「客户区宽高比是否匹配手机屏幕」自动找出投屏窗口。"""
        if self.display is None:
            return None
        keywords = [k.strip() for k in self.var_keywords.get().replace("，", ",").split(",") if k.strip()]
        candidates = find_mirror_windows(self.display.size, keywords)
        for cand in candidates[:5]:
            self.log(f"候选窗口 {cand.title!r} 得分={cand.score:.1f} 客户区={cand.client_size} [{cand.reason}]")
        best = pick_window(candidates)
        if best is None:
            self.log("没有找到像投屏窗口的窗口")
            if not quiet:
                messagebox.showwarning(
                    "没找到投屏窗口",
                    "请确认 vivo 办公套件的投屏窗口已经打开，然后点「框选标定」手动指定。",
                )
            return None
        self.target_hwnd = best.hwnd
        self.var_target.set(f"当前窗口: {best.title}  ({best.client_size[0]}×{best.client_size[1]})")
        self._update_mapper()
        self.log(f"自动选中投屏窗口: {best.title!r}  得分={best.score:.1f}  [{best.reason}]")
        if not quiet:
            messagebox.showinfo(
                "已就绪",
                f"自动找到投屏窗口：{best.title}\n\n"
                "现在把鼠标移到投屏窗口里的手机画面上，\n"
                "按住 Ctrl 滚动滚轮 = 放大 / 缩小。",
            )
        self.set_status(f"就绪：{best.title}，Ctrl+滚轮即可缩放")
        return best

    def _scan_devices_only(self):
        """启动时自动扫描一次设备，把已连接的设备填上。"""
        try:
            adb = self._make_adb()
            disc = self._discover_devices(adb)
            self._discovery = disc
            device = pick_device(disc.devices)
            if device is not None and not self.var_serial.get().strip():
                self.var_serial.set(device.serial)
                self.log(f"自动发现设备: {device.serial}（{device.source}）")
        except Exception:
            pass

    def _disconnect(self):
        if self.injector is not None:
            self.injector.stop()
            self.injector = None
        if self.session is not None:
            self.session.stop()
            self.session = None
        self.connection = None
        self.set_status("已断开")
        self.log("已断开")

    # ------------------------------------------------------------- 投屏窗口
    def _pick_window(self):
        """手动选择窗口：自动识别的候选排在前面。"""
        candidates: list[tuple[int, str, str]] = []

        if self.display is not None:
            keywords = [k.strip() for k in self.var_keywords.get().replace("，", ",").split(",") if k.strip()]
            for cand in find_mirror_windows(self.display.size, keywords):
                label = f"{cand.title}   [{cand.client_size[0]}×{cand.client_size[1]}]"
                candidates.append((cand.hwnd, label, f"自动识别 得分{cand.score:.1f} · {cand.reason}"))

        keywords = [k.strip() for k in self.var_keywords.get().replace("，", ",").split(",") if k.strip()]
        for hwnd, title, cls in winapi.find_windows_by_title(keywords):
            if not any(h == hwnd for h, _, _ in candidates):
                candidates.append((hwnd, title, cls))

        if not candidates:
            messagebox.showinfo("选择窗口", f"没找到标题包含 {keywords} 的窗口。\n请确认投屏窗口已打开，并调整关键字。")
            return
        picker = WindowPicker(self.root, candidates)
        self.root.wait_window(picker)
        if picker.result:
            self.target_hwnd = picker.result
            self.var_target.set(f"当前窗口: {winapi.get_window_text(self.target_hwnd)}")
            self._update_mapper()

    def _calibrate(self):
        if self.target_hwnd is None:
            messagebox.showinfo("框选标定", "请先「选择窗口」。")
            return

        def done(screen_rect):
            left, top, right, bottom = screen_rect
            x0, y0 = winapi.screen_to_client(self.target_hwnd, left, top)
            x1, y1 = winapi.screen_to_client(self.target_hwnd, right, bottom)
            rect = Rect(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
            self.config["calibration"] = list(rect.as_tuple())
            save_config(self.config)
            self.log(f"标定完成: 客户区矩形 {rect.as_tuple()}")
            self._update_mapper()

        CalibrationOverlay(self.root, done)

    def _update_mapper(self):
        if self.target_hwnd is None or self.display is None:
            return
        client = winapi.get_client_rect(self.target_hwnd)
        client_size = (client[2] - client[0], client[3] - client[1])
        calib = self.config.get("calibration")
        if calib:
            rect = Rect.from_tuple(calib)
        else:
            rect = ScreenMapper.fit(client_size, self.display.size).content
        self.mapper = ScreenMapper(rect, client_size, self.display.size)
        self.log(f"映射: 画面矩形 {rect.as_tuple()}  客户区 {client_size}  设备 {self.display.size}")

    # ------------------------------------------------------------- 缩放动作
    def _device_point_from_screen(self, screen_x: int, screen_y: int) -> tuple[int, int] | None:
        if self.mapper is None or self.target_hwnd is None:
            return None
        cx, cy = winapi.screen_to_client(self.target_hwnd, screen_x, screen_y)
        if not self.mapper.contains_client_point(cx, cy):
            return None
        return self.mapper.to_device(cx, cy)

    def _zoom_at(self, device_point: tuple[int, int], factor: float):
        if self.injector is None:
            messagebox.showinfo("缩放", "请先连接手机。")
            return
        angle = float(self.var_angle.get() or 0)
        self.injector.zoom(device_point, factor, angle_deg=angle)
        self.log(f"捏合 {factor:.3f}x @ {device_point}")

    def _zoom_button(self, direction: int):
        step = self._step()
        factor = step if direction > 0 else 1.0 / step
        if self.var_center.get() == "窗口中心" and self.mapper is not None:
            w, h = self.display.size if self.display else (0, 0)
            self._zoom_at((w // 2, h // 2), factor)
            return
        pos = winapi.get_cursor_pos()
        point = self._device_point_from_screen(int(pos[0]), int(pos[1]))
        if point is None and self.mapper is not None:
            w, h = self.display.size if self.display else (0, 0)
            point = (w // 2, h // 2)
        if point is None:
            messagebox.showinfo("缩放", "请先选择投屏窗口。")
            return
        self._zoom_at(point, factor)

    def _zoom_test(self):
        if self.display is None:
            messagebox.showinfo("测试", "请先连接手机。")
            return
        self._zoom_at((self.display.width // 2, self.display.height // 2), 1.5)

    def _step(self) -> float:
        try:
            return max(1.01, min(3.0, float(self.var_step.get())))
        except Exception:
            return 1.12

    # ------------------------------------------------------------- 钩子
    def _start_hook(self):
        self.hook = MouseWheelHook(self._on_wheel)
        try:
            self.hook.start()
            self.log("全局鼠标钩子已启动（Ctrl+滚轮）")
        except Exception as exc:
            self.log(f"鼠标钩子启动失败: {exc}")

    def _on_wheel(self, screen_x: int, screen_y: int, delta: int) -> bool:
        """钩子线程调用：判断是否落在投屏窗口内，是则触发一次捏合。"""
        try:
            if not self.var_hook.get():
                return False
            if self.injector is None or self.target_hwnd is None:
                return False
            hwnd = winapi.window_from_point(screen_x, screen_y)
            if not hwnd:
                return False
            root = winapi.get_root_window(hwnd)
            if root != self.target_hwnd:
                return False
            point = self._device_point_from_screen(screen_x, screen_y)
            if point is None:
                return False
            step = self._step()
            factor = step if delta > 0 else 1.0 / step
            self.injector.zoom(point, factor, angle_deg=float(self.var_angle.get() or 0))
            return True
        except Exception:
            return False

    # ------------------------------------------------------------- 退出
    def _on_close(self):
        self._collect_config()
        if self.hook is not None:
            self.hook.stop()
        if self.injector is not None:
            self.injector.stop()
        if self.session is not None:
            self.session.stop()
        self.root.destroy()

    def run(self):
        self.root.mainloop()
