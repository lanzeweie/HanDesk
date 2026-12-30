<p align="center">
  <img src="README/assets/icon-host.png" width="92" alt="服务端图标">
  <img src="README/assets/icon-client.png" width="92" alt="Android 客户端图标">
</p>

<h1 align="center">涵涵轻控 · HanDeck</h1>

<p align="center">把复杂的命令变成一个快捷入口</p>

<video src="https://github.com/user-attachments/assets/f2e543e1-0770-443f-8528-1ddd103616a6" controls="controls"></video>

<p align="center">
  <sub>1 分钟功能演示 · <a href="https://www.bilibili.com/video/BV1ALCvzwEH5">前往哔哩哔哩观看高清版 ↗</a></sub>
</p>

<p align="center">
  <a href="https://github.com/lanzeweie/HanDesk"><img src="https://img.shields.io/badge/GitHub-%E6%9C%8D%E5%8A%A1%E7%AB%AF-181717?logo=github&logoColor=white" alt="GitHub 服务端"></a>
  <a href="https://github.com/lanzeweie/HanDesk-client"><img src="https://img.shields.io/badge/GitHub-Android%20%E5%AE%A2%E6%88%B7%E7%AB%AF-181717?logo=github&logoColor=white" alt="GitHub Android 客户端"></a>
  <a href="https://github.com/lanzeweie/HanDesk/releases"><img src="https://img.shields.io/badge/Linux-x86__64%20(.tar.gz%20%7C%20.rpm%20%7C%20.deb)-FCC624?logo=linux&logoColor=black" alt="Linux x86_64 下载"></a>
  <a href="README/README.en.md"><img src="https://img.shields.io/badge/README-English-0D84FF" alt="English README"></a>
  <br>
  <a href="https://apps.microsoft.com/detail/9pc5zqbjrt5w"><picture><source media="(prefers-color-scheme: dark)" srcset="https://get.microsoft.com/images/zh-cn%20light.svg"><img src="https://get.microsoft.com/images/zh-cn%20dark.svg" alt="从 Microsoft Store 获取" height="32"></picture></a>
</p>

---

<p align="center">
  <a href="#本地开发">我是开发者，查看开发信息 →</a>
</p>

## 简介

总有那么一点原因，让你只想省掉这一步。手上的事不想停，人也不想起身，可这件小事偶尔又得做——调一下音量、切首歌、调暗屏幕、锁屏，或者把手机里的链接发到电脑上打开。

涵涵轻控如其名，是一个轻巧的控制类软件，给你提供一个快捷方式的入口，也支持自行扩展更多快捷命令。
## 起因与改版

2023 年 8 月立项。那会儿还在读大学，宿舍上下铺，人在床上，电脑在床下，因为“懒”写了这个项目。当时叫「涵涵面板」，手机放枕边，屏幕上排几颗按钮。

2025 年缝缝补补交了卷。早期手搓的部分很多，错误常在，体感不好。评论区和小黑盒里很多小伙伴提的意见，当时也没精力去完成。

<p align="center">
  <img src="README/assets/feedback-2025.png" width="620" alt="2025 年 3 月一位用户在社区问：有没有滑动手机屏幕控制鼠标的功能">
</p>

上面这条是 2025 年 3 月的留言，当时只能回复不支持。现在触控板就在主界面上，单指移光标、双指滚动、双指轻点右键，都能用了。

得益于现在模型的强大，Vibe Coding 越来越成熟，开发软件的成本低了很多。这次狠下心再次重置：托盘、Web 编辑器、手机界面、协议层全部重来，给大家一份更好的体验。

名字也从「涵涵面板」改成了「涵涵轻控」，更能体现它轻巧控制的定位（仓库名沿用 `HanDeck`）。

> 不知道直至今日是否还有朋友在用旧版，但新版发布后程序启动会检查更新，应该能收到通知。非常感谢一直用下来。升级时程序会自动迁移原有数据目录，已配对的设备和自定指令都在里面。

## 这次重置，带来了什么？

除了整体架构重写，这一版还补齐了三个以前一直想做却没顾上做的核心体验：**浏览器里的 Web 编辑器**、**依托 Supabase + GitHub 托管的命令社区**，以及**主界面那块迟到了一年的触控板**。

### 服务端：极简托盘 + 浏览器可视化编辑器

安装完成后，系统右下角只会安静地待着一个托盘图标。右键即可呼出全部入口：设备名、服务地址、当前版本、两种配对方式、开机自启、打开编辑器、打开命令社区、打开数据目录、语言切换、关于及退出。

<p align="center">
  <img src="README/assets/tray.png" width="300" alt="托盘右键菜单">
</p>

点击「打开编辑器」（或直接在浏览器访问 `127.0.0.1:5202/editor`），即可进入三栏布局的可视化配置页：左侧是卡片列表，中间是参数表单，右侧则是手机端的实时预览。改个标题、换个图标、调个配色，右侧的小手机画面会同步刷新，所见即所得。

<p align="center">
  <img src="README/assets/editor.png" width="100%" alt="Web 编辑器：卡片列表、表单与手机实时预览">
</p>

每张自定义卡片都支持丰富的配置项：

| 配置项 | 可选内容 |
| --- | --- |
| 操作类型 | 按钮 / 开关 / 滑块 |
| 卡片宽度 | 半宽（两张并排）/ 整行 |
| 图标库 | 内置 72 个图标，按系统、媒体、工具、娱乐、网络、其他分组 |
| 卡片配色 | 内置六种预设色，也支持自定义 HEX 色值 |
| 运行环境 | Windows：cmd / PowerShell；Linux：sh / bash |
| 运行方式 | 启动即走（拉起程序即结束）/ 等待完成（等待执行并返回退出码） |
| 终端窗口 | Windows：隐藏 / 显示；Linux 不显示无意义的控制台窗口项 |
| 显示回执 | 开 / 关（开启后，命令输出会实时回传到手机端） |
| 安全确认 | 开 / 关（开启后可自定义二次确认的提示文案） |

命令编辑区下方内置了「测试」按钮，方便你在电脑上先试跑一遍、看清输出再保存。点击保存后配置会自动写入 `orderlist.json`，手机端的卡片随即刷新，全程无需重启。

在「设备」标签页中，你还可以查看每台已配对手机的最近连接时间，不需要时一键移除即可。

<p align="center">
  <img src="README/assets/editor-devices.png" width="420" alt="已配对设备：最近连接时间与移除">
</p>

### Android 客户端：一张卡片，就是一个顺手的控件

内置命令页集合了日常最高频的控制项，开箱即用，无需额外折腾：

<p align="center">
  <img src="README/assets/client-light.png" width="262" alt="内置命令页（浅色）">
  <img src="README/assets/client-dark.png" width="262" alt="内置命令页（深色）">
</p>

- **音量与亮度**：整张卡片就是一块滑动面，从左侧延伸出的填充条直观显示当前数值；在电脑上用键盘调音量时，手机端也会实时同步。
- **触控板**：支持单指移动光标（带加速度）、轻点左键、双指滚动、双指轻点右键、长按拖拽框选、双击后滑动锁定拖拽。支持横屏使用，也能放大到接近全屏。
- **快捷键面板**：上方是方向盘与回车键，下方是可滑动的气泡键区，共 24 个常用快捷键，按「看片与全屏」「网页与翻页」「窗口」「救场与微调」四组排布。
- **媒体控制与剪贴板**：实时展示当前播放内容，支持切歌与暂停；下方附带输入框，可以把手机上的文字或链接一键发送到电脑剪贴板。
- **硬件状态监控**：实时显示 CPU、内存与 GPU 占用率。读不到的硬件项会自动隐藏，绝不白占版面。
- **多设备切换**：顶部是一排设备胶囊，点一下即可切换控制的电脑，某台掉线也不会影响其他设备。

<p align="center">
  <img src="README/assets/shortcuts.png" width="300" alt="快捷键：方向盘与气泡键区">
</p>

切换到「自定指令」页，就是完全属于你的地盘——电脑上怎么配，手机上就怎么长：

<p align="center">
  <img src="README/assets/custom-commands.png" width="300" alt="自定指令：电脑上配好的卡片">
</p>

如果某张卡片开启了「安全确认」，点击后会从底部弹出确认抽屉（例如 `确认执行「一键锁屏」？` 并附带你的自定义说明），二次确认后才会真正下发执行。开关和滑块主打随手调节，默认不触发这一层拦截。

### 安全机制：哪怕在局域网，也要把门锁好

过去总觉得软件只在自家局域网里跑，能连上基本都是自己人；但现实中的宿舍内网、公司网络或公共 Wi-Fi 环境复杂得多，明文通信终究让人不踏实。这一次，安全成了默认标配：

- **扫码配对**：将 32 字节随机生成的会话密钥直接编码进二维码，手机扫码即获得密钥，密钥本身绝不经过网络传输。
- **口令配对**：两端各自通过 `PBKDF2-SHA256(口令, 网卡 MAC, 10 万次)` 派生出同一把会话密钥，口令明文同样不上网。为防止针对 MAC 盐值的暴力猜测，配套了三条硬约束：会话 60 秒过期、同一时刻仅允许一个配对会话、连续输错 3 次立刻作废。
- **重连鉴权**：设备重连采用挑战-应答机制，由电脑下发随机挑战值，手机返回 `HMAC-SHA256(会话密钥, 挑战)` 完成校验。
- **逐帧防篡改与防重放**：除鼠标移动与滚轮这类高频帧外，每一帧数据都会对 `{type, payload, ts, nonce}` 整体签名；时间戳超过 30 秒或检测到 nonce 重放将直接断开连接（高频帧同样强制校验时间戳与 nonce）。
- **命令隔离**：网络上只流转 `action_id` 和结构化参数，绝不传输任何 shell 字符串。真正的可执行内容 `_exec` 仅保存在电脑本地的 `orderlist.json` 中，下发前即被剔除。
- **本机防越权**：由于 Web 编辑器可以编写 `_exec`（等同于任意命令执行），服务层严格限制仅放行本机回环地址，并校验 `Host` 头以防范 DNS rebinding 攻击。
- **社区导入防线**：社区「一键导入」同样受回环地址与 `Host` 校验保护，并额外叠加 `Origin` 白名单与字段白名单，写入本地配置前还必须在电脑端弹窗手动确认。

### 命令社区：Supabase + GitHub Pages

一个人能想出来的快捷指令终究有限，既然大家都有「想省一步」的巧思，不如搭个地方互相分享。你可以把配好的卡片导出发到社区，也可以把别人验证好用的方案一键导入。

<p align="center">
  <img src="README/assets/community.png" width="100%" alt="命令社区：筛选、排序、一键导入">
</p>

- **零服务器运维**：整个社区是纯静态网页，托管在 GitHub Pages，数据存于 Supabase，登录接入 GitHub OAuth，轻量且无维护负担。
- **免登录浏览**：广场无需登录即可自由翻看。左侧支持按操作系统（Windows / Linux / macOS）与执行环境（cmd / PowerShell）筛选，标签全部提取自库内真实数据；顶部支持按命令名、简介或投稿人搜索。
- **多维排序**：支持按「最新」「热门（按导入次数）」「最多赞」三档排序。
- **一键导入**：点开卡片可查看完整配置与评论；点击「一键导入」可直接写入本机 HanDeck，若本机未运行服务，也可点击「复制卡片」手动粘贴进编辑器。
- **投稿与治理**：在「我的投稿」中可随时新建、编辑或上下架作品；后台配备举报队列、黑名单与下架等管理员权限。
- **自动保活**：配置了一个 GitHub Action 每三天自动读取一次数据表，防止免费版 Supabase 因连续七天无请求而休眠。

## 快速开始

### 1. 安装服务端

在微软商店搜索「涵涵轻控」（[点击前往商店页](https://apps.microsoft.com/detail/9pc5zqbjrt5w)），或直接从 [GitHub Releases](https://github.com/lanzeweie/HanDesk/releases/latest) 下载安装包。

Linux x86_64 可从同一 Release 获取 portable `.tar.gz`（可选 RPM / DEB）。桌面会话下启动托盘，无图形会话或联调时使用 `--headless`。Linux 数据按 XDG 存放在 `$XDG_DATA_HOME/HanDeck`（默认 `~/.local/share/HanDeck`），自启动文件为 `$XDG_CONFIG_HOME/autostart/handeck.desktop`。

Windows 安装完成后，托盘图标会出现在右下角。程序不会往安装目录写入任何运行数据，所有配置与日志均存放在 `%LOCALAPPDATA%\HanDeck`。

### 2. 配对手机

右键点击电脑托盘图标 → 选择「配对新手机（扫码）」，在手机端点击「添加设备」扫描二维码即可。二维码内已包含 IP、端口与会话密钥，扫一次就能连通（有效期 60 秒）。

<p align="center">
  <img src="README/assets/pair-qr.png" width="272" alt="扫码配对">
  <img src="README/assets/pair-pin.png" width="272" alt="6 位口令配对">
</p>

如果设备没有摄像头，或在手机浏览器预览时因非 HTTPS 环境无法调用摄像头（`getUserMedia` 要求安全上下文，`http://192.168.x.x` 无法触发），请使用第二种方式：电脑端选择「配对新手机（6 位口令）」，在手机上填入电脑 IP 和 6 位数字即可。同样 60 秒过期，输错三次自动作废。

### 3. 开始使用

连上之后，手机就是你的电脑遥控器。想定制专属按钮，打开 Web 编辑器；想直接抄作业，去命令社区逛逛就行。

<p align="center">
  <img src="README/assets/add-device.png" width="300" alt="客户端添加电脑">
</p>

## 运行环境

**服务端**

- Windows 10 / 11，或 Linux x86_64 桌面会话 / `--headless`。
- 源码运行需要 Python 3.12 及 [uv](https://docs.astral.sh/uv/)。
- Windows 的音量、亮度、媒体信息与托盘分别依赖 `pycaw`、`screen-brightness-control`、`winsdk` 与 `wxPython`；这些 Windows 专属模块不会进入 Linux 包。
- Linux 按运行时能力探测：音量 `wpctl` → `pactl` → `amixer`，亮度 `brightnessctl` → `ddcutil`，媒体 `playerctl`，剪贴板 `wl-copy` → `xclip` → `xsel` → `pyperclip`，通知 `notify-send`，打开目录 `xdg-open`。缺工具时对应控件降级或隐藏，不影响主服务启动。
- Linux 的 X11 与 Wayland 权限边界不同：Wayland 合成器可能拒绝全局键鼠注入，托盘是否显示也取决于桌面环境；首版 GPU 遥测固定为空，媒体封面固定为 `None`。

**Android 客户端**

- Android 7.0 及以上（`minSdkVersion 24`）。
- 打包 APK 需要 Rust、Android SDK + NDK、JDK 17–21。如果只是修改界面，不需要配置这些环境，直接用浏览器就能调试。

## 本地开发

### 启动服务端

Windows：

```powershell
uv venv --python 3.12 .venv
uv pip install --python .venv\Scripts\python.exe -r server\requirements.txt
.\.venv\Scripts\python.exe server\main.py
```

Linux：

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r server/requirements.txt
.venv/bin/python server/main.py
```

托盘运行在主线程，uvicorn（默认端口 5202）、mDNS 广播与 watchdog 文件监听则在后台线程依次启动。如果端口被占用，托盘会给出明确提示，不会静默失败。

如果只想联调协议或使用无桌面环境，可以使用无头模式（Windows 把解释器路径换成 `.venv\Scripts\python.exe`）：

```bash
.venv/bin/python server/main.py --headless --port 5299
.venv/bin/python server/main.py --headless --port 5299 --pair qr   # 临时改端口只有扫码能用，直接打印扫码链接
```

### 调试手机端界面

客户端前端采用纯静态文件，没有构建步骤。起一个本地静态服务，手机就能直接访问真实界面并连接真实 WebSocket：

```powershell
.\.venv\Scripts\python.exe -m http.server 8123 --bind 0.0.0.0 --directory HanDeck-client\src
```

电脑浏览器访问 `http://127.0.0.1:8123/`，手机浏览器访问 `http://<电脑局域网IP>:8123/`。也可以直接运行 `tools/serve_client.py`，它会自动启动服务并打印访问地址。

> 提示：修改前端代码后，请使用 `Ctrl+Shift+R` 强制刷新，普通 `F5` 可能会命中浏览器缓存。

### 常见排查

- **手机打不开调试页面**：Windows 防火墙默认拦截入站连接，请用管理员权限运行 PowerShell 放行端口：

  ```powershell
  netsh advfirewall firewall add rule name="HanDeck 5202" dir=in action=allow protocol=TCP localport=5202
  netsh advfirewall firewall add rule name="HanDeck 8123" dir=in action=allow protocol=TCP localport=8123
  ```

- **IP 填写**：请填写以太网或 Wi-Fi 的真实局域网地址（`192.168.x.x`），不要误填 VPN 虚拟网卡的地址。
- **端口冲突**：如果旧版本仍在后台运行，会占用 5202 端口。请先彻底退出旧版；`--port` 只用于临时排障，**非常不建议修改端口**——手机端口令配对固定连 5202，改完只剩扫码可用，防火墙规则和已配对手机里保存的地址也全部对不上。
- **Linux 防火墙与桌面权限**：按发行版防火墙开放 TCP 5202 与 UDP 5353；音量、亮度、媒体、剪贴板等可选工具缺失时只能使用已具备的能力，Wayland 输入注入和托盘行为取决于合成器与桌面环境。
- **日志位置**：Windows 为 `%LOCALAPPDATA%\HanDeck\handeck.log`；Linux 为 `$XDG_DATA_HOME/HanDeck/handeck.log`（默认 `~/.local/share/HanDeck/handeck.log`），按 5 MB × 3 份轮转。

### 修改图标、文案与配色

- **图标单一源头**：`server/editor/static/icons.js` 是唯一的图标定义源，客户端仓库的 `src/vendor/lucide-lite.js` 是其子集。新增图标时请两边同步补充，否则手机端会降级显示为默认圆圈。
- **国际化文案**：中文原文直接作为 key，英文通过查表映射。即使漏翻也只会优雅回退到中文，不会把 `pair.qr` 这类生硬的 key 暴露在界面上。
- **主题配色**：客户端所有色值统一收口在 `src/css/theme.css`，请勿在页面里写死裸色值。
- **重新生成样式**：如果改动了类名或颜色 Token，请在 `HanDeck-client/` 目录下重新编译 Tailwind 产物：

  ```powershell
  npx --yes tailwindcss@3.4.17 -c tailwind.config.js -i tailwind.input.css -o src/css/tailwind.css --minify
  ```

### 打包发布

服务端使用 **Nuitka standalone 目录式**打包，不使用单文件自解压形态：

- Windows：`打包资源/windows-build.ps1` 生成绿色包 zip、Inno Setup 安装包，另有 MSIX 脚本。
- Linux x86_64：`打包资源/linux-build.sh` 生成 `dist/linux-x64/HanDeck/` 与 portable `.tar.gz`；`--rpm` / `--deb` 在对应工具存在时生成 RPM / DEB。Linux 构建脚本不会 `sudo`、不会自动安装系统包，缺失的 `rpmbuild` / `dpkg-deb` / `patchelf` 会明确报错。
- Android 客户端使用 `cargo tauri android build --apk`，具体环境配置请参阅[客户端仓库](https://github.com/lanzeweie/HanDesk-client)。

## 目录结构

```
HanDeck/
├─ server/                      服务端（Python 3.12，Windows + Linux x86_64）
│  ├─ main.py                   唯一启动入口：托盘 + uvicorn + mDNS + watchdog + 单实例互斥
│  ├─ ws_handler.py             WebSocket 鉴权、帧路由、连接池、执行回执
│  ├─ i18n.py                   中英文案（中文原文即 key）
│  ├─ netguard.py               仅放行本机请求
│  ├─ receipts.py               执行回执捕获（stdout / stderr）
│  ├─ version_check.py          Windows 按渠道检查更新；Linux 固定 GitHub Release
│  ├─ requirements.txt          依赖清单，按 [跨平台] / [Windows] 分段
│  ├─ build.spec                旧 PyInstaller 配置（仅留档，当前用 Nuitka）
│  ├─ assets/                   应用与托盘图标（16–512 多尺寸 + ico）
│  ├─ auth/                     pairing.py（扫码 / 口令）、hmac_guard.py（逐帧签名）
│  ├─ config/                   store.py：数据目录、四份 JSON 的原子读写、旧目录迁移
│  ├─ control/                  volume / brightness / hid / media / clipboard / process
│  ├─ monitor/                  hw_monitor.py：硬件状态轮询
│  ├─ telemetry/                CPU、内存、GPU、温度采集
│  ├─ discovery/                mDNS 局域网广播
│  ├─ editor/                   routes.py + static/（index.html、app.js、app.css、icons.js）
│  ├─ community/                一键导入入口与三道安全校验
│  ├─ gui/                      tray / dialogs / qr_window / update_window / about_window
│  └─ tools/                    预览窗口等开发辅助工具
├─ HanDeck-client/              Android 客户端（独立 Git 仓库）
│  ├─ src/                      零构建前端：index.html + css + js + 本地字体图标
│  └─ src-tauri/                Rust 外壳：mDNS 扫描、扫码插件、震动、屏幕常亮
├─ handeck-commands-hub/        命令社区静态站（独立 Git 仓库）
│  ├─ index.html                广场、投稿、审核后台单页集成
│  ├─ assets/                   图标库与站点图标
│  ├─ dev/mock-supabase.js      演示用 Mock 后端，访问 index.html?demo=1 时加载
│  ├─ supabase_init.sql         建表、RLS 策略、触发器、管理员函数
│  └─ .github/workflows/        定时保活任务
├─ README/assets/               本文使用的截图资源
├─ tools/                       make_icons.py、serve_client.py
├─ docs/                        设计口径：深色规范、回执协议、遥测设计、社区表结构
├─ 打包资源/                    原始素材、打包脚本、签名材料（本地私有）
├─ ARCHITECTURE.md              架构与协议依据（本地文档）
├─ AGENTS.md                    协作者工程口径（本地文档）
├─ 启动服务端.bat               一键启动电脑端
├─ 启动客户端-浏览器预览.bat     一键启动 8123 静态服务并打开浏览器
└─ README.md
```

| 目录 | 职责说明 | 何时需要改动 |
| --- | --- | --- |
| `server/` | 电脑端全部核心代码，单进程单端口集成托盘与 Web 服务 | 调整控制动作、协议或托盘交互 |
| `server/auth/` | 扫码配对、6 位口令配对与 HMAC 校验 | 修改鉴权逻辑（请格外谨慎） |
| `server/control/` | 音量、亮度、键鼠模拟、媒体、剪贴板与进程树管理 | 扩展新的硬件控制能力 |
| `server/editor/` | 浏览器可视化配置页（涉及 `_exec` 写入，仅限本机访问） | 修改卡片表单、图标库或预览效果 |
| `server/community/` | 社区「一键导入」接收端，内置三道校验 | 调整导入规则或字段白名单 |
| `server/gui/` | 全部弹窗与常驻托盘界面 | 调整托盘菜单、配对窗口或更新提示 |
| `server/config/` | 数据目录定位、四份 JSON 的原子读写与旧版迁移 | 新增持久化配置项 |
| `HanDeck-client/` | 手机端代码，同一套前端既可打包为 App，也能在手机浏览器直连 | 调整界面、手势或连接逻辑 |
| `handeck-commands-hub/` | 社区静态站（GitHub Pages + Supabase，无独立后端） | 调整广场展示、投稿流程或审核后台 |
| `docs/` | 设计口径文档（与代码冲突时以代码为准，改完代码需同步回写） | 制定规范或更新协议说明 |
| `tools/` | 开发期辅助脚本，不参与运行时 | 生成图标或启动本地预览服务 |
| `打包资源/` | 原始素材、打包脚本与签名材料 | 发布出包 |

> 注：`HanDeck-client/` 与 `handeck-commands-hub/` 均为独立 Git 仓库，主仓库不予追踪，请在各自目录内执行 `git status`。`docs/`、`ARCHITECTURE.md`、`AGENTS.md`、`打包资源/` 以及两个 `.bat` 脚本均在 `.gitignore` 中，仅保留在本地。

## 相关仓库

| 仓库 | 说明 |
| --- | --- |
| [lanzeweie/HanDesk](https://github.com/lanzeweie/HanDesk) | 电脑服务端、Web 编辑器、通信协议与文档 |
| [lanzeweie/HanDesk-client](https://github.com/lanzeweie/HanDesk-client) | Android 客户端（Tauri 2 + 纯静态前端） |
| [handeck-commands-hub](https://zephyr8568.github.io/handeck-commands-hub/) | 命令社区在线站 |
| [Microsoft Store](https://apps.microsoft.com/detail/9pc5zqbjrt5w) | Windows 服务端商店安装包 |

## 已知限制

- **平台支持**：受控端支持 Windows 10 / 11 与 Linux x86_64（桌面会话 + `--headless`）。Linux 首版不提供 GPU 遥测和媒体封面，外部工具或桌面权限不足时按能力降级，不声明支持所有 Linux 发行版。
- **Linux 打包边界**：portable `.tar.gz` 已由 Nuitka standalone 产物生成；RPM / DEB 需要目标环境具备 `rpmbuild` / `dpkg-deb`，仍需在目标发行版真机安装验证；最低发行版以产物 GLIBC 符号记录与后续实测为准。
- **传输层加密**：WebSocket 传输目前为 `ws://` 明文，身份认证与防重放由签名保障，通信内容本身不做加密——同网段抓包可以看到谁在发送指令及携带的参数，但看不到实际执行的命令（网络上仅流转 `action_id`）。
- **权限穿透**：Windows UIPI 会阻止模拟键鼠输入穿透管理员权限窗口（如任务管理器、UAC 弹窗等）；Linux Wayland 的合成器安全策略也可能拒绝全局输入注入，X11 与 Wayland 不能视为同等能力。
- **本机限制**：Web 编辑器出于安全考虑仅允许本机打开，手机端无法访问。
- **社区导入范围**：社区「一键导入」只会请求当前浏览器所在电脑的 `127.0.0.1`，在手机浏览器上点击无效。
- **浏览器预览限制**：直接用手机浏览器打开界面时，无法使用 mDNS 自动发现，剪贴板读取也受浏览器策略限制；完整体验请安装 Android App。

## 写在最后

这个项目最初只是因为不想从被窝里爬起来，没想到一晃眼写了三年。它能一直走到今天，靠的是每一位愿意扫码试试的用户、在评论区把我「骂醒」的朋友，以及把自己的巧思分享到社区里的同好。

如果你也有那么一件「就差这一步」的小事，不妨把它做成一张卡片；或者直接告诉我，说不定下一个版本里就有了。