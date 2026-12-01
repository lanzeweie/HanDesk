# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置（Phase 6）。

用法：在 server/ 目录执行
    uv pip install pyinstaller
    pyinstaller build.spec

产物：dist/HanDeckServer.exe（单文件、无控制台窗口）。
运行时数据（三份 JSON 与日志）生成在 %LOCALAPPDATA%\HanDeck，不写安装目录，也不打进包里。
图标来自 `assets/`（`tools/make_icons.py` 生成）：既做 exe 图标，也打进包里给托盘用。
"""

from pathlib import Path

block_cipher = None

ASSETS = Path(SPECPATH) / "assets"

hidden = [
    "uvicorn.logging",
    "uvicorn.loops.auto",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan.on",
    "websockets.legacy",
    "websockets.legacy.server",
    "wx.adv",
    # ↓ Windows 专属：comtypes / pythoncom 是 pycaw 的 COM 绑定。
    #   跨平台构建时把这两行删掉，否则 PyInstaller 找不到模块会直接报错。
    "comtypes.gen",
    "pythoncom",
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
    icon=str(ASSETS / "handeck.ico"),
)
