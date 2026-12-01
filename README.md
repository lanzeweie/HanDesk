# HanDeck

躺着用手机单手操控家里多台电脑的局域网遥控器。

电脑端目前仅支持 Windows，macOS 与 Linux 在后续计划中。

- **电脑端**（`server/`）：一个常驻托盘进程，托盘 + 可视化编辑器，负责执行动作与状态广播。
- **手机端**（`client/`）：Tauri v2 + 纯静态前端，两页：**内置命令**（滑块 / 触控板 / 媒体，不可配置）与**自定指令**（Bento 卡片，编辑器可增删改）。
- **安全边界**：网络上只流转 `action_id` 与结构化参数，永不出现 shell 字符串；除高频 HID 帧外所有帧都带 HMAC-SHA256 签名 + 时间戳 + nonce 防重放。

设计依据见 [ARCHITECTURE.md](ARCHITECTURE.md)，前端高保真参考见 [demo/hanhan_terminal.html](demo/hanhan_terminal.html)。

## 目录

```
server/                 Python 服务端（当前仅 Windows，后续跨平台）
  main.py               唯一入口：wx 事件循环 + uvicorn + mDNS + watchdog
  ws_handler.py         WebSocket 鉴权 / 路由 / 连接池 / 推送
  auth/                 配对（QR + PIN + PBKDF2）与 HMAC 校验
  control/              音量 / 亮度 / HID / 媒体 / 剪贴板
  monitor/              5 秒硬件状态轮询
  discovery/            mDNS 注册
  editor/               本机浏览器编辑器（FastAPI 路由 + 静态页，仅 127.0.0.1）
  gui/                  托盘、配对窗口（wxPython）
  config/store.py       用户数据目录（%LOCALAPPDATA%\HanDeck）三份 JSON 的线程安全读写
client/
  src/                  index.html + css + 13 个 js 模块（无构建）
  src-tauri/            Rust 桥接：mDNS 扫描、屏幕常亮
```

## 平台支持

| 端 | 当前 | 后续 |
| --- | --- | --- |
| 电脑端（受控机） | Windows | macOS、Linux |
| 手机端 | Android / iOS | 已支持 |

电脑端的网络协议、mDNS 发现、配置编辑器与手机端界面都是跨平台无关的；音量、亮度、媒体信息、托盘这几项目前依赖 Windows 专有接口（pycaw / Core Audio、winsdk / SMTC、DDC/CI、Win32 通知），跨平台时需要为各系统补上对应实现。

依赖按平台分组写在 `server/requirements.txt`（`[跨平台]` / `[Windows]` 注释分段），跨平台构建时按组取；完整的依赖分类、替代方案与打包影响见 [ARCHITECTURE.md](ARCHITECTURE.md) §2.1。

## 快速开始

### 1. 电脑端

```powershell
cd G:\Code\HanDeck
uv venv --python 3.12 .venv
uv pip install --python .venv\Scripts\python.exe -r server\requirements.txt
.\.venv\Scripts\python.exe server\main.py
```

启动后托盘出现蓝色 **H** 图标，右键菜单可配对新设备、打开编辑器、打开命令社区、开关自启动、退出。
启动 5 秒后会查一次版本：有新版本就发一条 Windows 通知（标题带版本号、正文是更新内容），
点通知打开更新窗口；右键菜单里的「当前版本 v…」也是同一个入口。
首次运行会在 `%LOCALAPPDATA%\HanDeck` 生成 `id.json`、`devices.json`、`orderlist.json` 与日志；
数据放用户目录，不写安装目录。

### 编辑器（浏览器）

托盘右键「打开编辑器」，或直接访问 <http://127.0.0.1:5202/editor>。

- 三栏：左侧卡片列表、中间表单、右侧手机端实时预览。
- 用户只需要填**标题 / 作用 / 图标 / 类型 / 安全确认 / 命令**；`action_id` 由页面自动生成，不用管。
- 图标从内置的 60 个（lucide）里点选，和手机端同一套名字。
- 命令区可选 **cmd** 或 **PowerShell**；运行方式可选「启动即走」（打开程序）或「等待完成」（看退出码），窗口可选隐藏/显示。
- 保存即写入 `orderlist.json` 并推送 `ORDERLIST_PUSH`，手机端卡片立刻刷新。
- **命令社区**：选一张卡片点「导出」，它的 JSON 就在剪贴板里，贴到社区网站就是一条分享；
  别人复制那一段，点左上「导入」粘进去，同名卡片就多一条（`action_id` 重新生成，`_handler` 不带过来）。
  社区地址是 <https://zephyr8568.github.io/handeck-commands-hub/>，托盘右键「打开命令社区」和
  导入窗口里都能打开；想换地址就在 `%LOCALAPPDATA%\HanDeck\community.json` 写 `{"url": "https://..."}`。

> **只允许本机访问**：这个页面能写 `_exec`，等于任意命令执行能力。任何来自局域网 IP 的
> 请求一律 403，所以手机打不开它 —— 这是故意的。

> wxPython 只负责托盘和配对弹窗；原来那套三页 wx 编辑器已经删除 —— 配置界面全部在 `/editor` 里。

> **端口冲突**：默认监听 `5202`。如果你的旧版 HanDeck/HanHan 服务端还在跑，会提示端口被占用 ——
> 先退出旧程序，或临时用 `--port 5299` 启动（只对本次生效）。

联调模式（无托盘、无编辑器）：

```powershell
.\.venv\Scripts\python.exe server\main.py --headless --port 5299
# 顺便打印一次配对凭据
.\.venv\Scripts\python.exe server\main.py --headless --port 5299 --pair pin
```

### 2. 手机端

```powershell
cd G:\Code\Han-home\HanDeck\HanDeck-client\src-tauri
cargo tauri android init      # 首次，生成 gen/android
cargo tauri android dev       # 真机/模拟器
# 桌面预览（Windows 本机跑同一套前端）
cargo tauri dev
```

手机端细节（明文 WS、iOS ATS、权限）见 [HanDeck-client/README.md](HanDeck-client/README.md)。

### 3. 纯浏览器预览（不需要 Android 工具链）

前端是静态文件，手机连上同一个静态服务就能用真实 UI 与真实 WebSocket：

```powershell
# 单独开一个终端（服务端照常运行）
.\.venv\Scripts\python.exe -m http.server 8123 --bind 0.0.0.0 --directory HanDeck-client\src
```

- 电脑：`http://127.0.0.1:8123/`
- 手机：`http://<电脑局域网IP>:8123/`，配对时 IP 填电脑 IP、端口填服务端端口

手机浏览器访问 `http://192.168.x.x` 时不是安全上下文，`crypto.subtle` 会被禁用；
`HanDeck-client/src/js/auth.js` 会自动退回**纯 JS 的 SHA-256 / HMAC / PBKDF2** 实现，
输出与服务端逐字节一致。代价是手机上演算 10 万次 PBKDF2 约 1–3 秒（配对只需一次）。

> **防火墙**：Windows 入站默认拦截。手机打不开页面时，用**管理员** PowerShell 放行当前解释器：
> ```powershell
> netsh advfirewall firewall add rule name="HanDeck Python" dir=in action=allow program="$env:APPDATA\uv\python\cpython-3.12-windows-x86_64-none\python.exe" enable=yes
> ```
> 或多网卡环境下只放行端口：`localport=8123` 与 `localport=5202` 两条 TCP 规则。
> 注意别用 VPN 虚拟网卡的地址（本机 `SoGame-VPN` 的 `10.10.10.x` 手机连不上），用真实以太网/Wi-Fi 的 `192.168.x.x`。

## 配对

1. 电脑托盘 → **配对新设备（二维码）**。
   - **Tauri 客户端**：App 内直接扫码。
   - **手机浏览器**：浏览器拿不到摄像头（`getUserMedia` 要求安全上下文，`http://192.168.x.x` 不是），
     所以用**手机系统相机**扫电脑弹窗里的二维码 → 复制扫到的文字 → 在配对弹窗顶部的
     「扫码配对」输入框里粘贴 →「解析并配对」。链接形如
     `handeckd://pair?ip=…&port=…&key=…&name=…`，IP / 端口 / 密钥一次带全。
2. 电脑托盘 → **配对新设备（PIN 码）**：手机端「添加设备」里填 IP、6 位口令、弹窗上的 nonce。
   双方各自用 `PBKDF2-SHA256(pin, mac+nonce, 100000)` 派生同一把会话密钥，PIN 明文不上网。

> **局域网自动发现（mDNS）只有打包后的客户端能做**：浏览器没有扫描能力，所以浏览器预览模式下
> 「扫描局域网」入口会被隐藏。服务端的 mDNS 注册保留，等以后出 App 时直接用。

已配对设备的重连走挑战响应：服务端发 `AUTH_CHALLENGE`，手机回 `HMAC-SHA256(session_key, challenge)`。
会话密钥滚在手机本地（Tauri Store），电脑端存在数据目录的 `devices.json`；
在编辑器「已配对设备」页撤销授权会立刻断开该设备并让它下次连接收到 `DEVICE_REVOKED`。

## 验收状态

| Phase | 内容 | 状态 |
|---|---|---|
| 1 | 服务端 MVP（托盘 + 编辑器 + 音量/亮度/HID/媒体/剪贴板 + orderlist 热加载） | 已完成；协议层 26 项断言通过 |
| 2 | 前端接真实 WebSocket（13 个模块、真实鉴权、断线重连） | 已完成；前端真代码 13 项链路验证通过 |
| 3 | 鉴权体系（QR + PIN + 挑战响应 + 指令签名 + nonce 去重） | 已完成 |
| 4 | 局域网自动发现（服务端 zeroconf 注册 + 客户端 `scan_mdns`） | 服务端已跑通；客户端 Rust 侧待真机验证 |
| 5 | Tauri 原生能力（震动、屏幕常亮、明文网络配置） | 震动走官方插件；常亮 Android 已接、iOS 待原生插件 |
| 6 | 打包（PyInstaller / APK） | `server/build.spec` 就绪，未实际出包 |

未覆盖的运行时验证：真实手机 + Android/iOS 构建、DDC/CI 显示器亮度、开机自启动在打包后的注册表值。

## 实现说明（与文档的取舍）

- **`display_off` 用内置 handler 而非 PowerShell 单行**：`SendMessage(SC_MONITORPOWER)` 稳定、无引号地狱；编辑器预设里仍保留 `_exec` 用法示例。
- **默认 orderlist 不含 `hdr_toggle` / `kb_backlight`**：这两项依赖具体硬件（HDR 需 DisplayConfig，键盘背光多数台式机没有），放进去只会变成必然失败的卡片。格式示例仍在文档里。
- **`AUTH_CHALLENGE` 额外带 `device_mac`**：PIN 派生盐的一半是电脑网卡 MAC，手机无从得知，只能由服务端在握手首帧给出。MAC 在局域网本就可探测，真正的门槛是 6 位一次性 PIN + nonce + 10 万次迭代。
- **媒体状态用 5 秒轮询而非 SMTC 事件订阅**：事件回调落在非 asyncio 线程，为一个 5 秒粒度的展示搭跨线程事件桥不划算。
- **`HW_SET` 后立即回推 `HW_STATE_SYNC`**：系统会把 72 映射成 71 之类，不能让手机滑块停在乐观值上。
- **logger 落在数据目录的 `handeck.log`**（5MB × 3 轮转），与配置文件同目录，便于用户一键打包反馈。

## 调试

- 手机端右上角「报文」按钮：实时看 TX/RX 帧（签名只显示前 8 位）。
- 服务端日志：`%LOCALAPPDATA%\HanDeck\handeck.log`。
- 想看协议细节：`python server/main.py --headless --port 5299 --verbose`。
