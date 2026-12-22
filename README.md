# vivo 办公套件投屏 pinch 工具

> **PinchZoom** · 投屏双指缩放助手
> 在电脑上给**正在投屏的安卓手机**注入真正的「双指捏合」手势。
> 配合 **vivo 办公套件的投屏**使用：投屏照旧由 vivo 显示，本工具只负责在电脑上做捏合动作，
> 被投屏的 App 会真的响应缩放（照片、地图、网页、设置界面……）。

- 手机端**不安装任何 App**，只用 adb 推一个临时 server 文件，用完自动删除
- 缩放中心 = 鼠标位置，可以放大也可以缩小
- 不接管 vivo 投屏窗口，除了「Ctrl + 滚轮」会被本工具吃掉（避免滚两遍）

仓库地址：<https://github.com/liming84525/vivo-office-kit-pinch-zoom>

[![selftest](https://github.com/liming84525/vivo-office-kit-pinch-zoom/actions/workflows/selftest.yml/badge.svg)](https://github.com/liming84525/vivo-office-kit-pinch-zoom/actions/workflows/selftest.yml)　离线自检（CI 每次推送都跑，必须 ALL OK）

## 下载

**[⬇ PinchZoom.exe v1.1.0](https://github.com/liming84525/vivo-office-kit-pinch-zoom/releases/download/v1.1.0/PinchZoom.exe)** —— 单文件 10.9 MB，双击即用，**不需要装 Python**（自带 scrcpy server）。

> v1.1.0 修好了「第二天就找不到手机」：设备发现改成四路兜底 + mDNS 响应器自愈，
> 并且能一眼看出是「手机重置了配对」还是「本机 adb 出问题」。详见下面「第二天找不到手机？」。

只想看代码就克隆仓库：`git clone https://github.com/liming84525/vivo-office-kit-pinch-zoom.git`

## 效果演示

真机（vivo X200 Pro）注入 1.6 倍双指捏合前后对比 —— 被投屏的浏览器页面**真的**被放大了：

| 注入前 | 注入 1.6x 后 |
|---|---|
| ![注入前](docs/demo/pinch-before.png) | ![注入后](docs/demo/pinch-after.png) |

同一页面注入 0.55 倍（缩小）后恢复原状：

![缩小后](docs/demo/pinch-zoom-out.png)

> 这说明手机端收到的是**真正的双指手势**（`ACTION_POINTER_DOWN` + 两根手指的 MOVE 轨迹），
> 而不是两次单指点击——`ScaleGestureDetector` 正常识别并缩放。

---

## 一、前置条件

| 项目 | 要求 |
|---|---|
| 手机 | 开启「开发者选项 → 无线调试」（Android 11+ 内置，不需要 root） |
| 电脑 | 安装 Python 3.10+（本机已有 3.13）、安装 Android platform-tools（提供 adb.exe） |
| 网络 | 手机和电脑连同一个 Wi-Fi（无线调试需要） |

本机已检测到 `adb.exe`（`AppData\Local\Android\Sdk\platform-tools`、`Desktop\platform-tools`），
工具会自动发现，不用配置。

## 二、快速开始（三步）

### ① 手机上打开无线调试（只需第一次）

设置 → 更多设置 → 开发者选项 → 打开 **无线调试**
（没有「开发者选项」菜单就先到「关于手机 → 版本信息」连点 7 次开启）

### ② 双击 `启动.bat`，点「① 一键开始」

工具会自动完成：
- 通过 mDNS 找到手机并连上（已配对过就直接连）
- 拉起手机端控制通道（不装任何 App）
- **自动识别出 vivo 的投屏窗口**（按窗口宽高比是否匹配手机屏幕来判断，
  比按标题找可靠——你的窗口实际叫「vivoScreen」/「手机投屏」，标题里未必有 vivo）
- 自动建立「鼠标位置 ↔ 手机坐标」映射

> 第一次用需要配对：点「无线调试配对」→ **IP:端口 会自动填好**（手机打开「使用配对码配对设备」
> 弹窗的那一刻，电脑才会收到它的配对广播，工具会自动扫描并填入）→ 只填手机上显示的 6 位配对码 →
> 点「配对」。配对成功后工具会自动连上并记住这个地址。

### ③ 鼠标移到投屏窗口里的手机画面上，按住 **Ctrl** 滚轮

- 向上滚 = 放大，向下滚 = 缩小
- 缩放中心 = 鼠标所在位置
- 界面上也有「放大 / 缩小」按钮（中心可选鼠标位置或窗口中心）

---

## 三、第二天找不到手机？

这是手机系统的机制，不是工具坏了，v1.1.0 把它处理得明明白白：

| 现象 | 真实原因 | 工具现在怎么做 |
|---|---|---|
| 端口号变了（昨天 39135，今天 39235） | Android 无线调试每次重启服务都会换随机端口 | 每次都重新 mDNS 发现，旧的记下来做兜底 |
| 连上了但握手被拒 | 手机重置了无线调试的配对关系，旧的信任作废了 | 识别成「配对失效」，直接告诉你去重新配对一次 |
| 电脑上一个手机都发现不了 | 本机 adb 的 mDNS 响应器挂了，`adb mdns services` 静默返回空 | 自动体检并重启 adb 服务，然后重扫 |
| 存的序列号过期了 | 地址变了，工具还拿着旧的去连 | 陈旧地址不再阻塞流程，自动改用真正在线的设备 |

找不到手机时会弹一个「照着做就行」的窗口，三条路任选：

1. **只用无线**：手机 → 开发者选项 → 无线调试 → 「使用配对码配对设备」→ 点「重新配对」，
   IP:端口 自动填，只填 6 位码
2. **最省事（推荐）**：插一次数据线 + 打开手机「USB 调试」→ 点「用 USB 固定端口」。
   手机会固定成一个 `<IP>:5555` 的普通 TCP 地址，**以后不用再开无线调试、也不用再配对**，
   每天打开电脑直接连
3. **手动填地址**：把手机「无线调试」主界面显示的 IP 和端口填进「序列号」框

> 「用 USB 固定端口」用的是手机**USB 调试**那条授权（长期有效），跟无线调试那套
> 每天可能重置的 TLS 配对是两回事 —— 所以只有这条路能真正做到「第二天照常能用」。
> 手机重启过之后需要再插一次 USB 重来这一步。

---

## 四、界面说明

| 区域 | 作用 |
|---|---|
| 开始 | **一键开始**（自动找手机 + 自动找投屏窗口）+ 用法提示 |
| 1 · 设备连接 | 选择 adb、无线调试配对、连接/断开设备（一般用不到） |
| 2 · 投屏窗口 | 「选择窗口」可手动改（自动识别的候选排在最前）；「框选标定」手工指定画面区域 |
| 3 · 缩放 | 每档倍率、捏合角度、缩放中心、钩子开关、放大缩小按钮 |

参数保存在 `%APPDATA%\PinchZoom\config.json`。

### 自动识别不准怎么办

自动识别按「窗口客户区宽高比是否等于手机屏幕宽高比」打分，实测你这台机器上：

| 窗口 | 客户区 | 宽高比 | 得分 | 结论 |
|---|---|---|---|---|
| `vivoScreen` | 813×1806 | 0.4502 | 17.0 | ✅ 选中（纯手机画面窗口） |
| `手机投屏` | 815×1872 | 0.4354 | 13.0 | 次选（带 33px 工具条的外框窗口） |

如果选错了，用「选择窗口」手动挑，或「框选标定」在画面上框一下。
窗口大小变了要重新标定（标定绑定的是像素区域）。

## 五、常用命令

```powershell
# 离线自检（不需要手机），正常输出以 ALL OK 结尾
python -m pinchzoom selftest

# 看版本号（窗口标题里也会显示：PinchZoom v1.1.0 · …）
python -m pinchzoom version

# 排查「找不到手机」：把四路发现的每一步都打印出来
python -m pinchzoom discover

# 查看已连接设备与屏幕信息
python -m pinchzoom probe

# 直接注入一次捏合（调试用）：x/y 为设备像素坐标
python -m pinchzoom pinch --x 630 --y 1400 --factor 1.5
```

## 六、工作原理

vivo 办公套件的投屏在电脑端只透传「键鼠」事件，PC 端没有任何双指注入口，
所以本工具另开一条通道：

```
PC 上的捏合动作
   → 换算成两根手指的设备坐标轨迹
   → scrcpy 控制协议 INJECT_TOUCH_EVENT（带 pointerId，支持多指）
   → adb 推送到手机上的 scrcpy server（临时文件，非 APK）
   → InputManager.injectInputEvent 注入系统输入栈
   → 手机 App 收到真实的 ACTION_POINTER_DOWN / MOVE / UP
   → vivo 投屏窗口同步显示缩放结果
```

协议字节布局取自 scrcpy v3.1 源码（`app/src/control_msg.c`、
`server/.../control/ControlMessageReader.java`、`Controller.java`、`PointersState.java`），
固定使用 `vendor/scrcpy-server-v3.1.jar`（SHA256 `958F0944…B86C0`）。

## 七、已知限制

- **需要手机开无线调试或 USB 调试**：这是系统开关，不是安装 App；如果手机完全不允许调试，
  PC 端就没有任何能发多点触控的通道，本工具无解。
- **App 本身不支持双指缩放就没反应**：本工具只负责产生标准双指手势，缩不缩放由 App 决定。
- **窗口大小变了要重新标定**：标定结果绑定投屏窗口的像素区域，窗口拉伸后偏移。
- **部分机型需要在开发者选项里额外打开「USB 调试（安全设置）」** 才能接受模拟点击；
  无线调试一般不受影响。
- **无线调试的配对关系可能自己失效**：手机重启、无线调试开关被关掉再打开之后，
  之前配过的电脑会变成「不认识」，需要重新配对一次（30 秒的事）。
  想一劳永逸就用「用 USB 固定端口」。

## 八、验证记录

在 **vivo X200 Pro（OriginOS，1260×2800）** 上实测通过：

| 项 | 结果 |
|---|---|
| 无线调试配对 + 连接 | 通过（`adb pair` → `adb connect` → mDNS 自动发现地址） |
| scrcpy server 启动（纯控制通道） | 通过（手机端 `/data/local/tmp` 用完自动清空，无残留） |
| **放大注入** | 通过（浏览器页面字号明显变大，内容溢出屏幕） |
| **缩小注入** | 通过（页面恢复原始字号） |
| **自动识别投屏窗口** | 通过（锁定 `vivoScreen`，17.0 分；「手机投屏」13.0 分为次选） |
| **一键开始全流程** | 通过（自动找设备 → 连接 → 找窗口 → 建映射，真机注入成功） |
| **第二天找不到手机（v1.1.0 修复）** | 通过（复现出两个真因：adb 的 mDNS 响应器挂掉 → 重启 adb 服务后恢复；手机重置了无线调试配对 → 端口通但握手被拒，工具能识别并提示重新配对） |
| 离线自检 | 63/63 ALL OK |
| 钩子检查 | ALL OK |

验证脚本：

```powershell
python tests/live_check.py --serial <serial> --app web   # 截图对比注入效果
python tests/auto_flow.py                                # 跑一遍全自动链路
python tests/ui_auto.py                                  # 跑 GUI 一键开始路径
```

验证脚本：`python tests/live_check.py --serial <serial> --app web`，
会在 `live_out/` 下留下注入前后的两张截图用于比对。

## 九、清理

- 电脑端：删掉整个 `PinchZoom` 目录即可；配置在 `%APPDATA%\PinchZoom\config.json`
- 手机端：`/data/local/tmp/scrcpy-server.jar` 会在 server 进程退出时自动删除
  （工具启动时带 `cleanup=true`）；正常关闭工具即可清理

## 十、目录结构

```
PinchZoom/
├─ 启动.bat                 双击启动（源码方式，需要 Python）
├─ 打包.bat                 一键打包成 dist\PinchZoom.exe
├─ run_pinchzoom.py         独立入口（打包用：隐藏控制台、崩溃写日志）
├─ README.md
├─ LICENSE                  自研代码 MIT（vendor 内的 scrcpy server 为 Apache-2.0，见 NOTICE）
├─ NOTICE                  第三方组件归属
├─ pinchzoom/
│  ├─ protocol.py           scrcpy 控制协议编码与连接
│  ├─ server.py             手机端 scrcpy server 生命周期
│  ├─ adbutil.py            adb 命令行封装 + 输出解析 + mDNS 发现/自愈
│  ├─ autodetect.py         自动发现设备（四路兜底）与投屏窗口
│  ├─ netutil.py            TCP 端口探测 + 局域网兜底扫描
│  ├─ deviceinfo.py         屏幕尺寸与旋转
│  ├─ mapper.py             投屏窗口坐标 ↔ 手机坐标
│  ├─ gesture.py            双指捏合轨迹生成
│  ├─ injector.py           轨迹 → 控制消息
│  ├─ winhook.py            全局 Ctrl+滚轮钩子
│  ├─ winapi.py             Windows 窗口 API
│  ├─ console.py            控制台 UTF-8 兜底
│  ├─ config.py             配置持久化
│  ├─ ui.py                 主界面
│  └─ selftest.py           离线自检
├─ scripts/make_icon.py     生成应用图标（打包时用）
├─ tests/                   hook_check / live_check / auto_flow / ui_auto / exe_gui_check / list_windows / inspect_window
├─ vendor/scrcpy-server-v3.1.jar
├─ docs/demo/               真机演示截图
├─ docs/superpowers/specs/  设计文档
└─ .github/workflows/       CI（windows-latest 跑 selftest）
```

## 十一、自己打包 exe

```bat
打包.bat
```

会依次：建 venv → 装 PyInstaller/Pillow → 生成图标 → 产出 `dist\PinchZoom.exe`
（内置 scrcpy server，别人下载即用）。打包后可用 `PinchZoom.exe selftest` 自检。

### 发布新版本

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\publish_release.ps1
```

从 Windows 凭据管理器取 GitHub token（全程不打印、不落盘，临时文件读完立刻抹掉），
建 Release 并上传 `dist\PinchZoom.exe`。发版说明写在 `docs/release-notes-v1.1.0.md`。
