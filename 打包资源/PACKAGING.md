# HanDeck 打包与资源

所有产物都从 `打包资源\` 按平台脚本出，统一落到 `打包资源/dist/packages/`；Linux 展开目录在 `打包资源/dist/linux-x64/HanDeck/`。

这份文档记录的是**跑通过一次的完整链路**，不是设想。凡是写着"实测"的，都是本机验证过的事实；
没验证的会明确标注。

---

## 一、总览

| 脚本 | 产物 | 前置 |
| --- | --- | --- |
| `windows-build.ps1` | `dist\win-x64\HanDeck\`（绿色包目录）<br>`HanDeck-<ver>-win-x64-portable.zip`<br>`HanDeck-<ver>-win-x64-setup.exe` | uv、`.venv`、Nuitka 2.0+、C 编译器（MSVC 或 MinGW64）、Inno Setup 6 |
| `linux-build.sh` | `dist/linux-x64/HanDeck/`（Nuitka standalone）<br>`HanDeck-<ver>-linux-x64-portable.tar.gz`<br>`HanDeck-<ver>-linux-x64.rpm`<br>`HanDeck-<ver>-linux-x64.deb` | Linux x86_64、uv、`.venv`、gcc/make、Nuitka、patchelf、`rpmbuild`、`dpkg-deb`（可用 `--no-rpm` / `--no-deb` 跳过） |
| `MSIX\build-msix.ps1` | `HanDeck-<ver>-win-x64.msix`（+ 测试证书 `.cer`） | 先跑 `windows-build.ps1 -NoInstaller`；Windows SDK 的 makeappx / makepri / signtool |
| `android-build.ps1` | `HanDeck-<ver>-<abi>-release.apk` | `G:\SDK` 那套：JDK17 / Android SDK+NDK / Rust / tauri CLI |

编译形态是**目录式**，不是单文件 exe。原因不是审美：单文件每次启动都要把自己解压到 `%TEMP%`，
冷启动慢，杀软和便携场景都不友好，用户看到的是"点了半天才出托盘图标"。

---

## 二、工具链

### 2.1 服务端（Windows）

| 件 | 用途 | 安装 |
| --- | --- | --- |
| uv | 管 `.venv` 与依赖 | 已有 |
| Nuitka 2.0+ | Python → C 编译 | `uv pip install --python .venv\Scripts\python.exe nuitka ordered-set zstandard` |
| C 编译器 | Nuitka 的后端 | MSVC（VS 2022「使用 C++ 的桌面开发」）或 `-MinGW` |
| Inno Setup 6 | 出 setup.exe | `winget install --id JRSoftware.InnoSetup --exact --source winget` |

`uv pip install` 必须带 `--python` 指向 `.venv`，否则往全局 Python 装。国内首次拉包会慢，
脚本里已经默认设了 `UV_INDEX_URL` 走清华镜像。

### 2.2 服务端（Linux）

| 件 | 用途 | 安装 |
| --- | --- | --- |
| uv + `.venv` | Python 3.12 运行时与依赖同步 | `uv venv --python 3.12 .venv` |
| Nuitka | Linux standalone 编译（本机实测 4.4.4） | 脚本同步 `nuitka ordered-set zstandard` 到 `.venv` |
| gcc / make | Nuitka 的 C 编译后端 | 系统构建工具，脚本不自动安装 |
| patchelf | Nuitka standalone 产物整理；**不是运行时依赖** | 可由 `.venv` 安装或发行版提供；脚本只检查，不自动安装 |
| `rpmbuild` | 可选 RPM 输出 | 仅在 `--rpm` 时需要，脚本不自动安装 |
| `dpkg-deb` | 可选 DEB 输出 | 仅在 `--deb` 时需要，脚本不自动安装 |
| `readelf` / `objdump` | 扫描产物最高 `GLIBC_*` 符号版本 | 系统 binutils，缺失则跳过记录 |

Linux 构建不引入 NVIDIA / AMD 专用 SDK，也不安装 `winsdk`、`pycaw`、`comtypes`、`pythoncom`、
`pywintypes`、`plyer.platforms.win`、`pynput.*._win32`、`winreg`、`msvcrt` 或 `screen-brightness-control`。

### 2.3 MSIX

只要 Windows SDK，本机已有 `10.0.26100.0`：

```
C:\Program Files (x86)\Windows Kits\10\bin\10.0.26100.0\x64\{makeappx,makepri,signtool}.exe
```

脚本自己会搜：先注册表的 `KitsRoot10`，再 `bin\<版本>\x64` 按版本倒序。

### 2.4 Android

全在 `G:\SDK`，配的是**用户级**环境变量（不是 Machine 级）。新开的终端往往读不到，
所以 `android-build.ps1` 启动时会把 `JAVA_HOME / ANDROID_HOME / NDK_HOME / CARGO_HOME /
RUSTUP_HOME / GRADLE_USER_HOME` 从用户环境补进当前进程，并把 `cargo\bin`、`jdk\bin`、
`platform-tools` 加进 PATH。

| 件 | 路径 |
| --- | --- |
| JDK 17 | `G:\SDK\jdk17`（AGP 8.11 不接受更新的 JDK） |
| Android SDK | `G:\SDK\android`（platforms/android-36、build-tools 35+36、platform-tools、cmdline-tools） |
| NDK | `G:\SDK\android\ndk\27.2.12479018` |
| Gradle | `G:\SDK\gradle`（wrapper 缓存 gradle-8.14.3） |
| Rust | `G:\SDK\rust\cargo\bin` |
| 一键装 | `G:\SDK\setup-android.ps1` |

Rust target 只装了 `aarch64-linux-android`，所以默认只出 arm64。要 32 位先补：

```powershell
rustup target add armv7-linux-androideabi i686-linux-android
```

---

## 三、构建入口

### 3.1 `windows-build.ps1`

```powershell
cd 打包资源
.\windows-build.ps1                        # 交互式，一路回车就是全量
.\windows-build.ps1 -Clean                 # 清产物后重建
.\windows-build.ps1 -MinGW                 # 没装 MSVC 时走 Nuitka 自带 MinGW64
.\windows-build.ps1 -SkipNuitka            # 复用 dist\win-x64\HanDeck 重新组包（只改文档/iss 时用）
.\windows-build.ps1 -SkipDeps              # 跳过 uv 依赖同步与 Nuitka 安装
.\windows-build.ps1 -NoInstaller           # 只出绿色包
.\windows-build.ps1 -Version 2.3.0 -Clean  # 先写回 store.py 的 SERVER_VERSION 再构建
```

流程：前置检查 → 依赖 + Nuitka → 清理 → Nuitka 编译 → 组绿色包 → zip → Inno Setup。

关键 Nuitka 参数：

```
--standalone                        目录式产物；绝不加 --onefile
--windows-console-mode=disable      托盘程序不带黑框
--windows-icon-from-ico=assets/handeck.ico
--include-data-dir=assets=assets
--include-data-dir=editor/static=editor/static
--include-module=wx.adv             uvicorn 的几个 auto 模块同理，字符串导入 Nuitka 看不到
--nofollow-import-to=tkinter|matplotlib|pandas|scipy|IPython|pytest
--output-filename=HanDeckServer.exe
```

首次编译 wxPython 要全量跟踪，**10~30 分钟是正常的**，不是卡死。

### 3.2 `linux-build.sh`（Linux x86_64）

```bash
cd 打包资源
./linux-build.sh                         # 无参数在终端运行：进入交互式问答（默认全量）
./linux-build.sh -y                      # 跳过问答，直接全量打包（展开目录 + portable + RPM + DEB）
./linux-build.sh --clean                 # 只清 Linux 构建目录/Linux 产物，不碰 Windows 产物
./linux-build.sh --version 3.0.8         # 写回 store.py 的 SERVER_VERSION 后再编译
./linux-build.sh --skip-nuitka           # 复用 dist/linux-x64/HanDeck 重新组包（不重编 Nuitka）
./linux-build.sh --skip-deps             # 复用已装好的 .venv，不联网同步依赖
./linux-build.sh --no-portable           # 不生成 portable .tar.gz
./linux-build.sh --no-rpm                # 不生成 RPM
./linux-build.sh --no-deb                # 不生成 DEB
```

流程：架构检查 → `.venv` / `uv` 依赖 → 工具检查 → 版本号 → Nuitka `--standalone` →
`dist/linux-x64/HanDeck/` → 反向检查 → 安装布局/图标 → GLIBC 符号记录 → portable / RPM / DEB。

Linux Nuitka 关键参数：

```text
--standalone                         目录式产物；禁止 --onefile
--include-data-dir=assets=assets
--include-data-dir=editor/static=editor/static
--include-module=wx.adv
--include-module=uvicorn.logging ...
--include-module=pynput.keyboard._xorg
--include-module=pynput.mouse._xorg
--include-module=watchdog.observers.inotify
--nofollow-import-to=winsdk|pycaw|comtypes|pythoncom|pywintypes|plyer|plyer.platforms.win
--nofollow-import-to=pynput.keyboard._win32|pynput.mouse._win32|winreg|msvcrt|msix_store
--nofollow-import-to=screen_brightness_control|ctypes.wintypes
--output-filename=HanDeck
```

产物：

```text
打包资源/dist/linux-x64/HanDeck/                          # 唯一展开目录
打包资源/dist/linux-x64/GLIBC-max.txt                     # 最高 GLIBC 符号版本事实记录
打包资源/dist/packages/HanDeck-<ver>-linux-x64-portable.tar.gz
打包资源/dist/packages/HanDeck-<ver>-linux-x64.rpm        # 默认产出（可用 --no-rpm 跳过）
打包资源/dist/packages/HanDeck-<ver>-linux-x64.deb        # 默认产出（可用 --no-deb 跳过）
```

Linux 安装布局（RPM / DEB 共用）：

```text
/opt/HanDeck/
/usr/bin/handeck                                          # exec /opt/HanDeck/HanDeck "$@"
/usr/share/applications/handeck.desktop
/usr/share/metainfo/handeck.metainfo.xml
/usr/share/icons/hicolor/<size>x<size>/apps/HanDeck.png   # 16/22/24/32/36/48/64/72/96/128/192/256/512
```

- `.desktop` 与 AppStream metainfo 源文件在 `打包资源/linux/`；metainfo 的版本与日期由构建脚本注入并做 XML 校验。
- 22/36/72/96/192 图标用 `.venv` 里的 Pillow 从 512 源图缩放到 `dist/linux-build/install-root`，不回写 `server/assets/`。
- 构建脚本检查但不自动安装 `patchelf`、`rpmbuild`、`dpkg-deb`；缺少时打印可复制命令并退出。不会执行 `sudo`，也不把任何构建工具写进 RPM/DEB 运行时依赖。
- RPM 使用临时 `_topdir` / `_tmppath`，`AutoReqProv: no`，显式安装上述布局；DEB 使用 `dpkg-deb --root-owner-group -Zxz --build`，`Architecture: amd64`，包名 `handeck`。
- 反向检查覆盖展开目录、安装布局、portable tar.gz、RPM、DEB：不得出现 `winsdk` / `pycaw` / `comtypes` / `pythoncom` / `pywintypes` / `winreg` / `msvcrt` / `msix_store` / `screen_brightness_control` / `plyer.platforms.win` / `pynput.*._win32`，不得出现 `.exe` / `.dll` / `.pyd` 文件，归档路径不得有绝对路径或 `..`。
- 若系统有 `readelf`（否则 `objdump`），扫描所有 ELF 的 `GLIBC_*` 符号版本，写入 `GLIBC-max.txt` 并排序输出；不凭构建机发行版猜最低发行版。

Linux 运行时能力不是硬依赖，缺失时降级：

| 能力 | 探测顺序 | 缺失/失败时 |
| --- | --- | --- |
| 音量 | `wpctl` → `pactl` → `amixer` | `snapshot()` 为空，手机隐藏滑块；写入失败不伪造成功 |
| 亮度 | `brightnessctl` → `ddcutil` | `snapshot()` 为空，手机隐藏滑块 |
| 媒体 | `playerctl` | 查询空状态，控制返回 `False` |
| 剪贴板 | `wl-copy` → `xclip` → `xsel` → `pyperclip` | 写入失败返回错误，不冒充成功 |
| 通知 | `notify-send` | 静默记 debug，不影响主功能 |
| 打开数据目录 | `xdg-open` | 显示完整数据目录路径 |
| GPU 遥测 | 无 | 固定 `(None, None)`，不引入 NVIDIA/AMD SDK |

### 3.3 `MSIX\build-msix.ps1`

```powershell
cd 打包资源\MSIX
.\build-msix.ps1                          # 未签名包，本机 Register 测试
.\build-msix.ps1 -CreateTestCertificate   # 自签名，可分发给测试机
.\build-msix.ps1 -PfxPath .\x.pfx -Publisher 'CN=...' -PfxPassword xxx
.\build-msix.ps1 -SkipVfs -NoInstallPrompt
```

九步：版本号 → 清单 → SDK 工具 → 上游检查 → 组装（VFS + Assets + AppxManifest）→
makepri → makeappx → signtool → 汇总（含本机安装询问）。

**分发测试机安装自签名 MSIX**：仅把 `.cer` 装进「当前用户」的受信任根存储，安装 MSIX 仍会报 `0x800B0109`；必须用管理员 PowerShell 导入本地计算机的信任存储，再双击 MSIX 安装：

```powershell
$cer = '.\dist\packages\HanDeck-test-<版本>.cer'
Import-Certificate -FilePath $cer -CertStoreLocation Cert:\LocalMachine\Root
Import-Certificate -FilePath $cer -CertStoreLocation Cert:\LocalMachine\TrustedPeople
```

（等价图形界面：`certlm.msc` → 受信任的根证书颁发机构 → 导入 `.cer`。）

### 3.4 `android-build.ps1`

```powershell
cd 打包资源
.\android-build.ps1                       # arm64 release，upload-keystore 签名
.\android-build.ps1 -Version 0.2.0        # 写回 tauri.conf.json / state.js / Cargo.toml
.\android-build.ps1 -Target aarch64,armv7
.\android-build.ps1 -Debug                # 不签名的 debug 包
```

首次跑会自动：生成/复用 `gen\android` → 写好 `gen\android\key.properties` →
向 `app\build.gradle.kts` 幂等注入 `signingConfigs`（带 `>>> handeck-signing` 标记）。

版本号在客户端有三份，脚本一起写：`tauri.conf.json`（APK 的 versionName，versionCode 由它推导）、
`src\js\state.js` 的 `HD.VERSION`（界面「关于」显示与「检查更新」比对的就是它）、`src-tauri\Cargo.toml`。
只改第一处，打出来的就是「安装包 4.0.0、界面还是 3.7.3」的包，用户装完新包照样被提示更新。

---

## 四、契约

改代码时最容易踩坏的地方，逐条列死。

### 4.1 版本号唯一来源

| 端 | 来源 | 谁写它 |
| --- | --- | --- |
| 服务端 | `server/config/store.py` 的 `SERVER_VERSION` | `windows-build.ps1 -Version` / `linux-build.sh --version` |
| 手机端 | `tauri.conf.json` 的 `version`（APK 版本）<br>`src\js\state.js` 的 `HD.VERSION`（界面与更新检查）<br>`src-tauri\Cargo.toml` | `android-build.ps1 -Version` |

客户端这三份必须同时一致：`tauri.conf.json` 决定 APK 的 versionName / versionCode，
`HD.VERSION` 是界面「关于」显示和「检查更新」比对的值，`Cargo.toml` 是 crate 版本。
脚本逐份比对，不一致的就地改写并复读校验；手改也行，但三份要一起改。

**`-Version` / `--version` 不是打包期覆盖，是写回源码**：改完源码再编译，
`windows-build.ps1` 与 `linux-build.sh` 都写同一个 `store.py` 的 `SERVER_VERSION`，
`android-build.ps1` 写客户端那三份。

原因：版本号会被编译进程序，托盘 / 手机启动后就拿它跟 GitHub release 比。只改包文件名和
exe 的文件版本、不改源码，打出来的包内部仍是旧版本号，用户装完照样收到「有新版本」通知
（服务端 3.0.1、手机端 4.0.0 都是这么翻车的）。`-SkipNuitka` 复用旧 exe，所以它不允许
`-Version` 与源码不一致，会直接报错退出。

### 4.2 资源路径必须跟 `__file__` 的相对层级对齐

打包后的资源定位靠这两处硬算，**改了源码目录层级就必须同步改 Nuitka/TS 参数**：

| 代码 | 算法 | 打包后要求 |
| --- | --- | --- |
| `server\gui\icons.py:22` | `Path(__file__).parent.parent / "assets"` | `assets\` 必须在 exe 同级 |
| `server\editor\routes.py:26` | `Path(__file__).parent / "static"` | `editor\static\` 必须在 `<dist>\editor\static` |

Nuitka 在 standalone 下会把 `__file__` 设成 `<dist>/<相对路径>.py`（`--file-reference-choice=runtime`
的默认行为），所以这两个 dest 写法是算出来的，不是拍的。Windows、Linux 都必须把
`assets/` 放在 `HanDeck`/`HanDeckServer` 同级、把 `editor/static/` 放在展开目录的 `editor/static/`。

### 4.3 打包态判据

`store.py` 里的 `FROZEN`：

```python
FROZEN = bool(getattr(sys, "frozen", False) or "__compiled__" in globals())
```

**PyInstaller 会置 `sys.frozen`，Nuitka 不置**，只在编译后的模块里留 `__compiled__`。
只认 `sys.frozen` 会导致打包版把 `data\` 算到 dist 内部、开机自启注册成不存在的
`python.exe main.py`。`store.py` 与 `main.py` 都走这个判据。

### 4.4 数据目录

**放在用户目录，不跟安装目录走**（`server\config\store.py:41` `_user_data_dir()`）：

```
%LOCALAPPDATA%\HanDeck\
  id.json  devices.json  orderlist.json  handeck.log
```

为什么不放 exe 同级：装在 `Program Files` 时那里不可写；MSIX 包里更是只读。
`LOCALAPPDATA` 读不到时退回 `%APPDATA%`，再退回 `~\.handeck`。

老版本把数据放在 `<程序目录>\data\`，`store.init()` 里有一次迁移（`_migrate_legacy_data`）：
新目录不存在且老目录存在时 `copytree` 过去，搬不动就按首次启动处理，不阻塞启动。

`BASE_DIR` 仍然保留（自启动命令、旧数据迁移要用），但它**只用来定位 exe**，不存数据。

Linux 使用 XDG 目录：

```text
$XDG_DATA_HOME/HanDeck/            # 默认 ~/.local/share/HanDeck
  id.json  devices.json  orderlist.json  handeck.log
$XDG_CONFIG_HOME/autostart/handeck.desktop   # 默认 ~/.config/autostart/handeck.desktop
$XDG_RUNTIME_DIR/handeck-gui.lock            # 临时单实例锁；无 runtime 时回退数据目录
```

Linux 启动时也兼容从 `~/.handeck` 或程序目录 `data/` 逐文件搬入，目标已有文件不覆盖。

### 4.5 Android 覆盖升级三条硬要求

缺一条系统就拒装：

1. 包名不变：`com.handeck.app`
2. 同一把签名：`upload-keystore.jks` / alias `upload`
3. versionCode 更大：由 Tauri 从 `version` 推导，`major*1000000 + minor*1000 + patch`（`0.1.0` → 1000）

**光改 versionCode 没用**，必须抬 `tauri.conf.json` 的 `version`。脚本会在构建前把推导值打出来。

### 4.6 MSIX 的额外约束

| 事 | 后果 |
| --- | --- |
| 包内目录只读 | 所以数据本来就不放安装目录（见 4.4）；MSIX 下 `%LOCALAPPDATA%\HanDeck` 会被重定向到 `%LOCALAPPDATA%\Packages\<PFN>\LocalCache\Local\HanDeck` |
| 写 `HKCU\...\Run` 被拦 | 包内 `SetValueEx` 不报错，但写进应用私有虚拟容器，开机时读不到；托盘开关改走清单里的 StartupTask（`RequestEnableAsync` / `Disable`），清单默认关 |
| Publisher 必须与证书 Subject 一致 | 只对**本机自签侧载**成立，否则安装报 `0x80073D2C`；走微软商店由 Microsoft 重签，本机不需要证书，也不必去对齐 Subject |
| Identity 是商店分配的 | 取自 `MSIX\产品标识\微软商店.txt`：`553787E6.5091851C1C97B` / `CN=682603F3-...` / Store ID `9PC5ZQBJRT5W` |

### 4.7 Linux 平台契约

- **Shell**：Linux 首版只支持 `sh` / `bash`，默认 `sh`；Windows 继续保留 `cmd` / `powershell`。编辑器、测试接口、手机执行和社区导入使用同一套平台规范化规则。
- **子进程**：Linux 一律 `start_new_session=True`，不向 `subprocess` / `asyncio.create_subprocess_exec` 传 `creationflags`；进程树用 `psutil` 递归终止。Windows 的 `taskkill /F /T` 与隐藏窗口参数保留。
- **数据与自启动**：Linux 用 XDG 数据目录与 `$XDG_CONFIG_HOME/autostart/handeck.desktop`，不导入 `winreg` / `msix_store`；MSIX StartupTask 和 Windows 注册表分支只在 Windows 执行。
- **更新渠道**：Linux 固定 GitHub Release；`open_store_page()` 返回 `False`，关于窗和更新窗不显示微软商店入口。
- **硬件能力**：Linux 音量 `wpctl` → `pactl` → `amixer`、亮度 `brightnessctl` → `ddcutil`、媒体 `playerctl`、剪贴板 `wl-copy` → `xclip` → `xsel` → `pyperclip`，均按能力探测；没有后端时返回空或明确失败，不伪装支持。
- **GPU 与媒体封面**：Linux 首版 GPU 遥测固定 `(None, None)`，媒体封面固定 `None`；不引入 NVIDIA / AMD 专用 SDK 或封面提取库。
- **X11 / Wayland 与权限**：Wayland 合成器可能拒绝全局键鼠注入，托盘是否显示取决于桌面扩展；无 `DISPLAY` / `WAYLAND_DISPLAY` 时输入模拟降级为空操作，不让 WebSocket 服务崩溃。
- **运行时依赖**：`patchelf`、`rpmbuild`、`dpkg-deb`、`Nuitka` 只属于构建环境，不能出现在 RPM `Requires` / DEB `Depends` 中；外部能力工具也不作为硬依赖全量写死。

---

## 五、踩坑台账

按"症状 → 原因 → 处理"记。这些都是实际撞过的。

| 症状 | 原因 | 处理 |
| --- | --- | --- |
| `[ERROR] 读取 Nuitka 版本失败: AttributeError: module 'nuitka' has no attribute '__version__'` | Nuitka 4.x 去掉了 `nuitka.__version__` | 改成解析 `python -m nuitka --version` 首行；脚本里的 `Get-NuitkaVersion` 已处理，并有 `nuitka.Version` 兜底 |
| 编译停在 `Nuitka: Downloading 'https://github.com/brechtsanders/winlibs_mingw/...'` 不动 | Nuitka 要拉 winlibs 的 gcc，github 直连不通 | 手动下载 zip 丢进缓存（见下），文件名不能改 |
| 手动放的 gcc zip 不生效 | 目标位置已有一个 0 字节同名占位（上次下断留下） | 先删占位再拷；Nuitka 认的是解压出来的 `mingw64\bin\gcc.exe` |
| `--msvc=latest` 报找不到编译器 | VS 2022 只装了空壳 BuildTools，没有 C++ 工作负载（无 `cl.exe`） | 装「使用 C++ 的桌面开发」，或改用 `-MinGW` |
| 安装包界面全英文 | **Inno Setup 6.7.3 自带的 `Languages\` 里没有简体中文**（只有 29 个语言，日韩都有，中文没有） | 语言包 vendored 到 `windows\languages\ChineseSimplified.isl`，iss 用相对路径引用 |
| iss 里写 `compiler:Languages\ChineseSimplified.isl` 编译不过 | 同上，文件根本不存在 | 不要这么写；`#if FileExists(...)` 的条件编译会静默退回英文，症状是"没报错但全英文" |
| `Resource update error: EndUpdateResource failed ... (110)`，停在 `Updating icons (Setup.exe)` | Inno 打完包会回头给刚生成的 Setup.exe 补图标与版本资源；那一刻 Defender 实时防护正在扫这个新 exe，句柄抢不到（110 = 打不开文件）。跟 iss 和脚本无关 | 隔几秒重跑同一步就过（脚本已内置一次自动重试）；要根除就让管理员把 `打包资源\dist` 加进杀软排除目录 |
| `make_icons.py` 报「找不到原图」 | 源图目录从 `HanDesk` / `HanDesk-cilent` 改名成 `-ico` 后缀，脚本里还写死旧名 | 改 `tools\make_icons.py:32-33` 的两个常量（本次未改，因为打包用的资产已存在） |
| 在 DSH 会话里跑 `windows-build.ps1` 被 CC Safety Net 拦截 | 脚本内含 `Remove-Item -Recurse -Force` 对绝对路径，被静态规则判为越界删除 | 在普通终端（非 DSH）里跑不受影响 |
| 商店更新后又弹「是否允许访问网络」，防火墙列表堆出两条同名规则 | 防火墙按 exe **完整路径**识别程序，而 MSIX 每次升级都装进新目录（`..._3.0.6.0_x64__<发布者哈希>\`），路径一变就当陌生程序；弹窗里点出来的规则不归包所有，旧目录删掉后只剩死条目 | 清单声明包级 `desktop2:FirewallRules`（`Executable="VFS\ProgramFilesX64\HanDeck\HanDeckServer.exe"`，与 Application 的 Executable 一致；TCP 5202 + UDP 5353，`Profile="domainAndPrivate"`），规则随包装、随包清；改过 `id.json` 端口要同步改清单 |
| Linux `--verbose` 启动后日志文件疯狂增长 | watchdog 监听的数据目录里就有 `handeck.log`，root DEBUG 又把 inotify 事件写回同一个文件，形成自激 | Linux 下把 `logging.getLogger("watchdog.observers")` 固定到 WARNING；Windows 分支不变 |
| `desktop-file-validate` 对 `Categories=Utility;Network;` 给 hint | 两个都是 main category，桌面菜单可能重复归类 | 本次按规范保留 `Utility;Network;`；验证未报错，后续可在目标桌面再定主分类 |

### gcc 缓存位置

```
%LOCALAPPDATA%\Nuitka\Nuitka\Cache\downloads\gcc\x86_64\<winlibs 版本号>\
    mingw64\                                    ← 编译器本体，约 700MB，别删
    winlibs-x86_64-posix-seh-gcc-.....zip       ← 254MB，解压完就成了冗余
```

zip 理论上可以删（Nuitka 判"就绪"看的是 `gcc.exe`），但**先用改名验证**再删：
改名 → 跑一次完整编译 → 能过就删，又去下载就改回来。

顺带：`Cache\library_dependencies\` 和 `Cache\module-cache\` 是可以随时清的分析缓存，
下次编译自动重建，只是慢一点。

---

## 六、出包后验证清单

绿色包/安装包装好后依次确认，任何一步不对就别急着发。

1. `HanDeckServer.exe` 双击，托盘图标出来，右键菜单能开
2. 右键「打开数据目录」→ 落到 `%LOCALAPPDATA%\HanDeck\`，三份 JSON 都在；从老版本升级时旧数据被搬过来了
3. 浏览器开 `http://127.0.0.1:5202/editor` → 编辑器能加载（说明 `editor\static` 带进去了）
4. 手机连同一局域网，能 mDNS 发现这台机；扫码配对成功
5. 手机拖音量滑块，电脑音量真的变；按键盘音量键，手机滑块跟着动
6. 托盘「开机自启动」开关拨一次，注册表 `HKCU\...\Run\HanDeck` 的值指向 **exe 本身**（不是 python.exe）
7. 退出程序，`data\handeck.log` 有正常收尾，没有异常堆栈

Linux（portable / RPM / DEB）：

1. 解压 portable tar.gz，确认顶层目录为 `HanDeck/`，无绝对路径或 `..`；执行 `./HanDeck --help` 和 `--headless --port 5299`。
2. 检查数据落在 `$XDG_DATA_HOME/HanDeck`，三份 JSON 与 `handeck.log` 生成；退出后 `XDG_RUNTIME_DIR` 下锁可重新获取。
3. 打开 `http://127.0.0.1:5200/editor`：`/editor/api/state` 应返回 `platform=linux`、`shells=["sh","bash"]`；页面占位符不含 `rundll32.exe`；测试 `sh` 成功，发送 `shell=cmd` 被 400 拒绝。
4. 在同一桌面会话验证托盘菜单、`notify-send`、`xdg-open` 与 `$XDG_CONFIG_HOME/autostart/handeck.desktop`；GNOME/KDE 的托盘与 Wayland 输入注入需分别记录。
5. 按实际工具验证音量写入/回读、亮度、`playerctl`、剪贴板；缺工具时确认手机端隐藏对应控件而非报错。
6. RPM / DEB 用 `rpm -qpR` / `rpm2cpio | cpio -it`、`dpkg-deb -I` / `dpkg-deb -c` 检查元数据和文件列表，确认没有构建工具依赖、Windows 模块或 `.exe/.dll/.pyd`。
7. 在声明的最低发行版真机安装、启动、卸载；未做这一步就不得把该发行版写成已支持。

Android：

1. `adb install -r` 覆盖装到旧版上，能装（说明签名和 versionCode 都对）
2. 首次启动请求权限、能扫 mDNS、能配对
3. 切后台再回来不重连风暴

MSIX：

1. `Add-AppxPackage -Register ...` 注册成功（schema 没写错）
2. 开始菜单能搜到 HanDeck，图标不是白板
3. 首次启动后在 `%LOCALAPPDATA%\Packages\<PFN>\LocalCache\` 下能找到重定向后的数据

---

## 七、`打包资源\` 里都是什么

| 路径 | 内容 | 谁在用 |
| --- | --- | --- |
| `HanDesk-ico\` | 服务端全套图标：`handeck-16~512.png`、`handeck.ico`、`StoreLogo*`、`ZDSERVER-*`（含 scale / targetsize 变体，70 个） | `windows-build.ps1` 取 ico；`build-msix.ps1` 整套复制成 Assets |
| `HanDesk-cilent-ico\` | 客户端图标：`handeck-*.png/ico/icns`、`512x512透明.png`、`ic_launcher.png` | `tools\make_icons.py` |
| `Android\` | `key.properties` + `upload-keystore.jks`（alias `upload`） | `android-build.ps1` |
| `Apk\` | 历史 APK 存档 | 无（纯留档） |
| `MSIX\` | 清单模板、priconfig、build-msix.ps1、`产品标识\微软商店.txt`、`windows\languages\ChineseSimplified.isl` | `build-msix.ps1` |
| `windows\` | `HanDeck.iss` + `languages\` | `windows-build.ps1` |
| `linux-build.sh` | Linux Nuitka standalone、portable、可选 RPM/DEB 构建入口 | `打包资源/` 根目录 |
| `linux/` | `handeck.desktop`、`handeck.metainfo.xml` 源模板 | `linux-build.sh` |
| `素材\` | 宣传截图、PPT | 手工 |
| `dist\` | 构建产物 | 生成 |
| `adb-toggle-app\`、`ir-scan-app\` | 两个 Android 小工具的源码（Gradle 工程） | 手工 |
| `miui-adb-guard\` | Magisk 守护模块脚本 | 手工 |
| `视频\` | 宣传片工程、配音与定稿（`视频\skills\` 是第三方克隆，不入库） | 手工 |
| `tools\` | 打包辅助工具 | `windows-build.ps1` |

**入库范围由 `打包资源\.gitignore` 决定**：源码、脚本、文档、图标与素材入库；
`dist\`、`build\`、`.gradle`、`node_modules` 等生成物忽略。
**`Android\` 整个目录（签名密钥库与 `key.properties` 里的明文口令）绝不入库**，
`*.jks / *.keystore / *.p12 / *.pfx / **/key.properties` 也一并忽略。换机器时签名密钥要单独拷贝。

---

## 八、当前状态与没做的事

已完成并跑通一次：

- Windows 服务端 Nuitka 目录式编译（113 个文件，exe + wx DLL + assets + editor/static 齐全）
- Windows 绿色包 zip、Inno Setup 安装包（2.2.3 已出过一版）
- Windows MSIX 脚本、Android 签名注入脚本已就绪
- Linux x86_64 的 Nuitka `--standalone` 构建已在 Fedora 45 / Python 3.12.16 / Nuitka 4.4.4 跑通；生成了 `dist/linux-x64/HanDeck/`（约 160 MB）和 `HanDeck-3.0.7-linux-x64-portable.tar.gz`（约 54 MB）
- Linux 源码链路已手工实测：导入图未加载 Windows 专属模块；XDG 默认/自定义路径、旧数据迁移“不覆盖”、autostart 写入/删除与带空格路径引用通过；flock 单实例阻塞与释放通过；`psutil` 递归进程树终止通过；编辑器 `sh` / `bash` 测试成功，`cmd` / `powershell` 返回 400；社区导入拒绝 `os=windows` 与 `env=powershell|cmd`，有效 Linux 卡片以 `sh` 落盘；第二个 headless 实例退出码 0 并给出提示；启动阶段（uvicorn 已监听、mDNS 未注册完）收到 `SIGINT` 连续 3 次退出码 0，无 traceback。
- Linux 桌面/硬件能力源码实测：`wpctl`、`pactl`、`amixer` 三者当前都能读写并回读 `40 / 未静音`（用原值做幂等写入后恢复，不改变用户状态）；无 `brightnessctl` / `ddcutil` 时亮度 `snapshot()` 为空；无 `playerctl` 时媒体为空状态且控制返回 `False`；GPU 返回 `(None, None)`；无图形显示时 `pynput` 输入降级为空操作；剪贴板无可用工具时明确抛错而非伪造成功。
- Linux X11 窗口探针通过：`xvfb-run` 下 GUI 启动、托盘对象初始化与 WebSocket 服务就绪；Linux 的关于窗只保留 GitHub 徽章，更新窗只保留 GitHub 按钮，没有微软商店入口。
- Linux standalone 以 `--headless` 实际启动通过：XDG 文件落盘、默认三张 `sh` 卡片、`/editor/api/state` 平台/Shell 返回、`sh` 测试与非法 `cmd` 拒绝；Linux 反向检查通过，展开目录与 portable tar.gz 无 Windows 专属模块文件、`.exe/.dll/.pyd`、绝对路径或 `..`；`readelf` 记录最高 GLIBC 符号为 **GLIBC_2.38**

没验证过 / 不能写成已支持：

- **RPM / DEB 未产出**：当前构建机缺 `rpmbuild` 与 `dpkg-deb`，脚本已实现两套组装与元数据反向检查但未在本机执行；更没有在目标发行版真机安装、启动、卸载。
- **最低发行版未定**：GLIBC_2.38 只代表本产物引用的最高符号版本，不能据此宣称“支持所有 Linux”；需选定目标发行版后真机验证。
- **Linux GUI 会话未完整实测**：`xvfb-run` 的 X11 启动/窗口探针通过，但真实 GNOME / Wayland 桌面上的托盘图标可见性、配对窗口、通知气泡、Wayland 输入注入尚未逐项人工验证。
- **外部能力仍有边界**：三项音量后端已做幂等写入/回读；当前机器没有 `brightnessctl` / `ddcutil` / `playerctl`，无法验证真实亮度与 MPRIS 播放器；剪贴板只验证了“无工具必须失败”，没有覆盖用户当前剪贴板做成功写入；`notify-send` / `xdg-open` 的桌面落点与权限边界未实测。
- **MSIX 走微软商店**：签名由 Microsoft 完成，本机只出未签名包；清单里的 `Identity.Name` / `Publisher` / PFN / Store ID 由商店分配，不可改。
- **Android 从未真正构建**（Rust 缺 armv7/x86 target，且没有一次完整 gradle 构建记录）；Windows 安装包中文界面只改了 iss，未重新编译验证；MinGW exe 未跑长时间稳定性。
