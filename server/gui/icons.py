"""内置图标资源（`server/assets/`）。

源码运行时图标就在仓库里；PyInstaller 单文件运行时被解到 `sys._MEIPASS`。
路径只在这里拼，别的模块不要自己算。
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import wx

logger = logging.getLogger(__name__)

_FALLBACK_SIZES = (32, 24, 16)


def asset_dir() -> Path:
    base = getattr(sys, "_MEIPASS", None)
    root = Path(base) if base else Path(__file__).resolve().parent.parent
    return root / "assets"


def icon_ico() -> Path:
    return asset_dir() / "handeck.ico"


def icon_png(size: int) -> Path:
    return asset_dir() / f"handeck-{size}.png"


def app_icon() -> wx.Icon | None:
    """读内置图标：先 .ico（多尺寸，Windows 按 DPI 自己挑），再退到 PNG。

    一个都拿不到时返回 None，由调用方决定是手绘还是不要图标——托盘自己会兜底。
    """
    ico_path = icon_ico()
    if ico_path.is_file():
        icon = wx.Icon(str(ico_path), wx.BITMAP_TYPE_ICO)
        if icon.IsOk():
            return icon
        logger.warning("图标文件读不出来：%s", ico_path)
    else:
        logger.warning("图标文件缺失：%s", ico_path)

    for size in _FALLBACK_SIZES:
        png_path = icon_png(size)
        if png_path.is_file():
            image = wx.Image(str(png_path), wx.BITMAP_TYPE_PNG)
            if image.IsOk():
                return wx.Icon(wx.Bitmap(image))
    return None
