# -*- mode: python ; coding: utf-8 -*-
r"""PyInstaller 打包配置（Phase 6）。

用法：在 server/ 目录执行
    uv pip install pyinstaller
    pyinstaller build.spec

产物：dist/HanDeckServer.exe（单文件、无控制台窗口）。
运行时数据（三份 JSON 与日志）生成在 %LOCALAPPDATA%\HanDeck，不写安装目录，也不打进包里。
图标来自 `assets/`（`tools/make_icons.py` 生成）：既做 exe 图标，也打进包里给托盘用。
"""

from pathlib import Path
import re

block_cipher = None

ASSETS = Path(SPECPATH) / "assets"

# Windows 文件属性（右键 → 属性 → 详细信息）里显示的产品名。
# 中文名只出现在安装包信息里，文件名与内部名保持 ASCII 的 HanDeckServer，
# 程序界面里的品牌名仍然是 HanDeck。
PRODUCT_NAME_ZH = "涵涵轻控"


def _read_version() -> str:
    """从 config/store.py 读版本号：版本只维护一处，打包不会漂。"""
    source = (Path(SPECPATH) / "config" / "store.py").read_text(encoding="utf-8")
    match = re.search(r'SERVER_VERSION\s*=\s*"([^"]+)"', source)
    return match.group(1) if match else "0.0.0"


def _write_version_file(version: str) -> str:
    """生成 PyInstaller 用的版本资源文件，返回路径。"""
    numbers = [int(part) for part in re.findall(r"\d+", version)][:3]
    numbers += [0] * (3 - len(numbers))
    quad = ", ".join(str(n) for n in numbers) + ", 0"
    text = f"""# UTF-8
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers=({quad}),
    prodvers=({quad}),
    mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable(
        '080404b0',
        [StringStruct('CompanyName', 'HanDeck'),
         StringStruct('FileDescription', '{PRODUCT_NAME_ZH} HanDeck · 电脑端'),
         StringStruct('FileVersion', '{version}'),
         StringStruct('InternalName', 'HanDeckServer'),
         StringStruct('LegalCopyright', '版权所有 © 涵涵大王'),
         StringStruct('OriginalFilename', 'HanDeckServer.exe'),
         StringStruct('ProductName', '{PRODUCT_NAME_ZH}'),
         StringStruct('ProductVersion', '{version}')])
    ]),
    VarFileInfo([VarStruct('Translation', [2052, 1200])])
  ]
)
"""
    out = Path(SPECPATH) / "build" / "version_info.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    return str(out)

hidden = [
    "uvicorn.logging",
    "uvicorn.loops.auto",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan.on",
    "websockets.legacy",
    "websockets.legacy.server",
    "wx.adv",
    # ↓ Windows 专属：comtypes / pythoncom 是 pycaw 的 COM 绑定，winsdk 用于媒体与商店更新检测。
    #   跨平台构建时把这组删掉，否则 PyInstaller 找不到模块会直接报错。
    "comtypes.gen",
    "pythoncom",
    "winsdk._winrt",
    "winsdk.system",
    "winsdk.windows.applicationmodel",
    "winsdk.windows.services.store",
    "winsdk.windows.foundation",
    "winsdk.windows.foundation.collections",
    "winsdk.windows.system",
    "winsdk.windows.web.http",
]

excludes = ["tkinter", "matplotlib", "pandas", "scipy", "IPython", "pytest"]

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=[],
    datas=[(str(ASSETS), "assets")],
    hiddenimports=hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="HanDeckServer",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    version=_write_version_file(_read_version()),
    icon=str(ASSETS / "handeck.ico"),
)
