# PinchZoom 设计文档

日期：2026-12-21
状态：**实现完成，真机验证通过**（vivo X200 Pro，浏览器实测放大/缩小均生效）

## 1. 问题与约束

**目标**：在电脑上对「正在投屏的安卓手机」做双指捏合，让被投屏的 App 真正响应缩放（放大和缩小都要）。

已确认的约束：

| 约束 | 内容 |
|---|---|
| 投屏软件 | vivo 办公套件内置的投屏（厂商自研通道） |
| 手机端 | **不能安装任何东西**（APK / 无障碍服务 / root 都排除） |
| 作用端 | 纯电脑端实现 |
| 缩放能力 | 真·两指手势，App 自己响应；放大、缩小都要 |
| 设备 | vivo X200 Pro，Windows 电脑，Python 3.13 |

## 2. 关键约束发现

vivo 官方文档明确写着「通过 vivo 办公套件打开的投屏，**只能用电脑自带键鼠操作**」。
也就是说厂商通道只透传单指鼠标事件，**PC 端不存在任何双指注入口**——
在 vivo 窗口上做任何「模拟两根手指」的尝试都不可能让 App 收到多指事件。

结论：必须另开一条能向手机注入多点触控的通道，且这条通道不能靠安装 App。

## 3. 方案对比

| 方案 | 真双指 | 任意缩放中心 | 手机端 | 结论 |
|---|---|---|---|---|
| **A. adb + scrcpy 控制协议注入** | 是 | 是（鼠标位置） | 只推临时 server 文件 | **采用** |
| B. adb `sendevent` 写原始 MT 事件 | 是 | 是 | 只用 adb | 备选：需机型标定，OriginOS 上 `/dev/input` 写权限常被 SELinux 拦 |
| C. 直接用官方 scrcpy 的 Ctrl+拖拽 | 是 | 否（虚拟手指只相对屏幕中心对称） | 只推临时 server 文件 | 过渡方案，不满足「任意中心」 |

选 A 的理由：scrcpy 的 `INJECT_TOUCH_EVENT` 带 64 位 `pointerId`，服务端按多指处理，
能注入**任意中心、任意倍率**的真双指；且 server 只是 adb 推到 `/data/local/tmp` 的临时文件
（`cleanup=true`，进程退出即删），不违反「手机端不装东西」。

## 4. 架构

```
PC                                     手机
┌──────────────────────────────┐      ┌─────────────────────────────┐
│ winhook   Ctrl+滚轮（全局钩子）│      │  scrcpy-server v3.1        │
│    ↓ (屏幕坐标)                │      │  （adb push 的临时文件）    │
│ mapper    窗口坐标→设备坐标    │      │                             │
│    ↓ (设备坐标, 倍率)          │      │  InputManager              │
│ gesture   双指轨迹生成         │      │    .injectInputEvent()      │
│    ↓ (逐帧)                   │      │         ↓                   │
│ injector  时序编排             │      │  ACTION_DOWN /             │
│    ↓ 控制消息                 │      │  ACTION_POINTER_DOWN /     │
│ protocol  scrcpy 控制协议编码  │      │  ACTION_MOVE / POINTER_UP  │
│    ↓ TCP(adb forward)         │      │         ↓                   │
└──────────────┬───────────────┘      │  被投屏的 App 收到真双指    │
               │                      └─────────────────────────────┘
        adb forward tcp:PORT
        localabstract:scrcpy_xxxxxxxx
```

投屏显示仍由 vivo 办公套件负责，本工具只注入手势，两条通道互不干扰。

模块划分（每个模块单一职责）：

| 模块 | 职责 |
|---|---|
| `protocol.py` | 控制协议字节布局与连接 |
| `server.py` | 手机端 server 的 push / forward / 启停 |
| `adbutil.py` | adb 命令行封装 + 输出解析 + mDNS 发现 |
| `autodetect.py` | 自动发现设备与投屏窗口（打分函数为纯函数，可单测） |
| `deviceinfo.py` | 当前方向下的显示尺寸与旋转 |
| `mapper.py` | 投屏窗口坐标 ↔ 手机坐标 |
| `gesture.py` | 双指轨迹几何 |
| `injector.py` | 轨迹 → 消息时序 |
| `winhook.py` | 全局 Ctrl+滚轮钩子 |
| `winapi.py` | Windows 窗口 API |
| `console.py` | 控制台输出切 UTF-8（避免非中文 Windows 打印中文崩溃） |
| `ui.py` | 主界面与装配（含「一键开始」） |

## 5. 协议要点（源码核实，非记忆）

以 scrcpy v3.1 为固定版本，字节布局取自源码：

- 消息：`type(1)=2 | action(1) | pointerId(8, 有符号) | x(4) | y(4) | screenW(2) | screenH(2) | pressure(2) | actionButton(4) | buttons(4)` = 32 字节
- 服务端多指语义（`Controller.injectTouch` + `PointersState`）：
  - 第二个 pointer 发送 `ACTION_DOWN` 时，服务端自动转成 `ACTION_POINTER_DOWN | (index << 12)`
  - `update()` 返回的是**清理前**的指针数，因此抬起顺序要先抬后按的手指：
    `UP(B)` → `POINTER_UP`，`UP(A)` → `ACTION_UP`，手势收尾干净
  - 非 `-1` 的 pointerId 一律按 `TOOL_TYPE_FINGER` / `SOURCE_TOUCHSCREEN` 处理，`buttons` 强制清零
- 握手：正向隧道下 client 连上后，server 先写 1 个 dummy 字节（`send_dummy_byte=true`），
  v3.x 没有 client meta 阶段，读掉这 1 字节即可直接发控制消息
- 无视频时服务端 `displayData == null`，走原始坐标分支直接注入 display 0，
  所以坐标必须是**当前方向下的设备像素**
- 启动参数：`video=false audio=false control=true tunnel_forward=true send_device_meta=false
  send_dummy_byte=true cleanup=true power_on=false`

## 6. 坐标映射

手机像素坐标 ← 投屏窗口内位置，需要三层换算：

1. 屏幕坐标 → 目标窗口客户区坐标（`ScreenToClient`）
2. 客户区坐标 → 手机画面矩形（等比适配推算，或用户「框选标定」手工指定）
3. 画面矩形 → 设备像素（`fx = (x-left)/(width-1)`，首末像素精确对齐）

显示尺寸取 `dumpsys window displays` 的 `cur=WxH`（当前方向），
旋转取 `dumpsys input` 的 `SurfaceOrientation`，兜底 `wm size` + `ROTATION_90` 映射。

### 6.1 投屏窗口的自动识别

实测 vivo 办公套件的投屏有两个窗口：

| 窗口 | 客户区 | 宽高比 | 说明 |
|---|---|---|---|
| `vivoScreen` | 813×1806 | 0.4502 | 纯手机画面窗口，正好等比铺满 |
| `手机投屏` | 815×1872 | 0.4354 | 外框窗口，多出 33px 顶部工具条 |

**标题里未必有 "vivo"**（`手机投屏` 这个标题就完全没有），
所以按标题关键字匹配会漏掉真正的画面窗口。
可靠判据是**客户区宽高比是否等于手机屏幕宽高比**（0.45 vs 0.4500，差 0.0002）。

打分规则（`autodetect.score_window`，纯函数，可单测）：

- 宽高比差 < 0.01 → +10（主判据）；< 0.03 → +6；< 0.08 → +2
- 标题含 投屏/screen/vivo/镜像/phone/cast 等 → +3
- 类名含 qt/scrcpy/mirror 等 → +2
- 窄高比例 0.3~0.75 → +1.5；宽度 < 1400 → +0.5
- **没有任何实质信号的窗口直接排除**（否则普通浏览器窗口会因"尺寸小"拿到 0.5 分被误选）
- 标题含 PinchZoom/设置/文件资源管理器 等 → 直接排除

实测结果：`vivoScreen` 17.0 分（选中）、`手机投屏` 13.0 分（次选）。

### 6.2 设备的自动发现

初版只有一条路（mDNS），实测「第二天就找不到手机」。2026-12-22 定位到两个真因：

| 真因 | 证据 | 处置 |
|---|---|---|
| 手机侧：无线调试**每次重启服务都换随机端口**（昨天 39135 → 今天 39235） | mDNS 广播地址变了 | 每次重新发现，并把上次地址存下来做兜底 |
| 手机侧：**重置无线调试会把配对关系作废** | `adb.log`：`SSLV3_ALERT_CERTIFICATE_UNKNOWN`；端口通但握手被拒 | 用 TCP 探测区分「端口不通」和「配对失效」，后者直接提示重新配对 |
| 电脑侧：adb 服务跑久了，**自带的 mDNS 响应器会挂掉** | `adb mdns check` → `ERROR: mdns daemon unavailable`，且 `adb mdns services` 静默返回空 | 发现前先体检，不可用就 `kill-server` + `start-server` 再扫 |
| 电脑侧：配置里存了**过期序列号**，卡住整个连接流程 | 序列号指向昨天的地址 | 陈旧序列号不再阻塞，改用真正在线的设备 |

改成**四路兜底**（`autodetect.discover_devices`），任何一路通就能用：

1. **USB** —— `adb devices -l` 里状态为 device 且序列号不含 `:`
2. **固定端口** —— 配置里的 `<IP>:5555`。用 USB 跑过一次 `adb tcpip 5555` 之后，
   手机用**普通 TCP** 监听，走的是 USB 调试那条长期有效的授权，
   不受无线调试开关和 TLS 配对重置影响（唯一真正「第二天照常能用」的方案）
3. **上次地址** —— 配置里的 `last_addr`，端口没变时直接可用
4. **mDNS** —— 无线调试广播的当前地址（端口每次都变，只能靠这里重找）

挑选优先级：USB > 固定端口 > 无线 > mDNS > 上次地址（`SOURCE_PRIORITY`）。

其它实测细节：

- 手机的**配对端口只在打开「使用配对码配对设备」弹窗时**才广播，
  所以配对窗口会后台轮询 mDNS，把配对地址自动填进去，用户只填 6 位码
- 连接端口**不接受配对请求**（`adb pair <连接端口>` 报 TLS handshake 失败），只能用配对端口
- 配对码**有效期约 5 分钟**，过期时 adb 只报一句
  `protocol fault (couldn't read status message)`；`adbutil.explain_pair_failure` 把它翻译成人话
- 配对码要过 `adbutil.normalize_pair_code`：带 UTF-8 BOM 的码会让配对莫名失败

## 7. 手势输入

| 入口 | 行为 |
|---|---|
| Ctrl + 滚轮（投屏窗口内） | 全局低级鼠标钩子捕获，中心 = 鼠标位置，倍率 = 每档倍率 |
| 界面「放大 / 缩小」按钮 | 中心 = 鼠标位置或窗口中心（可切换） |
| 「测试双指」按钮 | 屏幕中心放大 1.5 倍，用于快速自检 |

钩子命中投屏窗口时返回 1 吞掉滚轮事件，避免 vivo 投屏自己再滚一次造成双份滚动。

界面首屏是 **「① 一键开始（自动找手机 + 自动找投屏窗口）」**，
一键完成：扫设备（USB + mDNS 无线）→ 选设备 → 起控制通道 → 读显示信息 →
按宽高比识别投屏窗口 → 建映射 → 提示「鼠标移到投屏窗口按住 Ctrl 滚轮」。

## 8. 错误处理

- adb 无线调试断开 → 控制通道 socket 断开 → 注入线程捕获异常并写日志，界面状态显示失败，
  用户重新配对后点「连接」
- 手机上「一直按着」的残留：注入过程中任何异常都会先补发两条 UP 再抛出
- 窗口标题找不到 → 提示调整关键字；窗口尺寸变化导致偏移 → 提示重新框选标定
- 钩子安装失败（WinError 126 等）→ 线程内捕获并回传到 `start()`，界面日志提示，
  不影响其余功能（按钮缩放仍可用）

## 9. 测试

- **离线自检** `python -m pinchzoom selftest`：42 项，覆盖协议字节布局（与源码逐字节对齐）、
  轨迹几何、坐标映射、adb 输出解析、注入时序、窗口识别打分。要求输出以 `ALL OK` 结尾
- **钩子检查** `python tests/hook_check.py`：安装、按住 Ctrl 吞事件、未按 Ctrl 放行、回调参数
- **真机注入** `python tests/live_check.py --serial <serial> --app web`：注入前后截图对比
- **全自动链路** `python tests/auto_flow.py`：自动找设备 → 找窗口 → 映射 → 注入
- **GUI 一键路径** `python tests/ui_auto.py`：跑界面「一键开始」的完整代码路径

真机结论（vivo X200 Pro，1260×2800，OriginOS）：
放大 1.6x 与缩小 0.55x 均被浏览器正确响应；手机端 `/data/local/tmp` 无残留；
自动识别锁定 `vivoScreen`（17.0 分）。

## 10. 交付物

```
PinchZoom/
├─ 启动.bat
├─ README.md
├─ pinchzoom/            14 个模块
├─ tests/                hook_check / live_check / auto_flow / ui_auto / list_windows
├─ vendor/scrcpy-server-v3.1.jar
└─ docs/superpowers/specs/2026-12-21-pinchzoom-design.md
```
