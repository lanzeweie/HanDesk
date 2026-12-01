"""统一的视觉规范：颜色、字体、DPI 与常用控件样式。

这里只回答“长什么样”，不碰任何业务。窗口、弹窗、按钮都从这里取值，
以后加新界面不要自己写色号和字号。
"""

from __future__ import annotations

import ctypes
import sys
from typing import Any

import wx

# --------------------------------------------------------------------------- #
# 色板
# --------------------------------------------------------------------------- #

BG = "#FFFFFF"  # 窗口与卡片底
SURFACE = "#F5F5F7"  # 次级区块、次级按钮悬停
TEXT = "#1D1D1F"  # 正文
SUBTLE = "#6E6E73"  # 副文案、倒计时
BORDER = "#E5E5EA"  # 描边
BORDER_SOFT = "#EDEDF0"  # 卡片描边，比 BORDER 更轻
ACCENT = "#0D84FF"  # 唯一强调色，和手机端 miBlue 同一个值
ACCENT_DARK = "#0B6BD1"
ACCENT_PRESSED = "#0958AE"
DANGER = "#D64545"
WARNING = "#C26A00"

# --------------------------------------------------------------------------- #
# 字体
# --------------------------------------------------------------------------- #

_WINDOWS_FACES = ("Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", "Arial")
_MACOS_FACES = ("PingFang SC", "Helvetica Neue", "Helvetica")
_LINUX_FACES = (
    "Noto Sans CJK SC",
    "Source Han Sans SC",
    "WenQuanYi Micro Hei",
    "DejaVu Sans",
)

_face_name: str | None = None


def face_name() -> str:
    """按平台挑第一个装得上的字体；都装不上就交回 wx 默认字体。"""
    global _face_name
    if _face_name is not None:
        return _face_name
    if wx.GetApp() is None:
        return ""  # GUI 还没初始化，先不缓存探测结果
    if sys.platform == "win32":
        candidates = _WINDOWS_FACES
    elif sys.platform == "darwin":
        candidates = _MACOS_FACES
    else:
        candidates = _LINUX_FACES
    try:
        installed = {name.casefold() for name in wx.FontEnumerator.GetFacenames()}
    except Exception:
        installed = set()
    chosen = ""
    for name in candidates:
        if name.casefold() in installed:
            chosen = name
            break
    _face_name = chosen
    return chosen


def ui_font(size: float = 10.0, *, bold: bool = False) -> wx.Font:
    info = wx.FontInfo(size)
    if bold:
        info = info.Bold()
    face = face_name()
    if face:
        info = info.FaceName(face)
    return wx.Font(info)


# --------------------------------------------------------------------------- #
# 高分屏
# --------------------------------------------------------------------------- #


def enable_dpi_awareness() -> None:
    """Windows 高分屏感知，必须在 `wx.App()` 建立之前调用。

    `SetProcessDpiAwareness` 返回 HRESULT 而不是抛异常：返回 0（S_OK）才算成功。
    非 0 时进程可能已经带 manifest 声明过感知级别（返回 E_ACCESSDENIED），
    也可能压根没声明（直接跑源码）；两种都再试一次老接口，失败也不影响启动。
    """
    if sys.platform != "win32":
        return
    try:
        if ctypes.windll.shcore.SetProcessDpiAwareness(1) == 0:
            return
    except Exception:
        pass
    # 退回老接口：没 manifest 的场景靠它兜底，已声明过感知时它失败也无妨。
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def dp(window: wx.Window, value: float) -> int:
    """逻辑像素 → 当前窗口所在屏幕的物理像素。"""
    pixels = int(round(value))
    try:
        return int(window.FromDIP(pixels))
    except Exception:
        return pixels


# --------------------------------------------------------------------------- #
# 常用样式
# --------------------------------------------------------------------------- #


def style_window(window: wx.Window) -> None:
    window.SetBackgroundColour(BG)
    window.SetFont(ui_font(10))


def style_panel(window: wx.Window, *, colour: str = BG) -> wx.Window:
    window.SetBackgroundColour(colour)
    return window


def style_text(
    label: wx.StaticText,
    *,
    size: float = 10.0,
    colour: str = TEXT,
    bold: bool = False,
    background: str = BG,
) -> wx.StaticText:
    label.SetFont(ui_font(size, bold=bold))
    label.SetForegroundColour(colour)
    label.SetBackgroundColour(background)
    return label


# --------------------------------------------------------------------------- #
# 标题栏着色（Windows 11）
# --------------------------------------------------------------------------- #

_DWMWA_BORDER_COLOUR = 34
_DWMWA_CAPTION_COLOUR = 35
_DWMWA_TEXT_COLOUR = 36

_dwm_api: Any = None
_dwm_ready = False


def _dwm() -> Any:
    """懒加载 dwmapi；非 Windows 或系统太老时返回 None。"""
    global _dwm_api, _dwm_ready
    if _dwm_ready:
        return _dwm_api
    _dwm_ready = True
    if sys.platform != "win32":
        return None
    try:
        api = ctypes.WinDLL("dwmapi", use_last_error=True)
        api.DwmSetWindowAttribute.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.c_uint32,
        ]
        api.DwmSetWindowAttribute.restype = ctypes.c_long
        _dwm_api = api
    except Exception:
        _dwm_api = None
    return _dwm_api


def _colorref(colour: str) -> int:
    """'#RRGGBB' → COLORREF（0x00BBGGRR）。"""
    value = int(colour.lstrip("#"), 16)
    red = (value >> 16) & 0xFF
    green = (value >> 8) & 0xFF
    blue = value & 0xFF
    return red | (green << 8) | (blue << 16)


def apply_caption_colours(
    window: wx.Window,
    *,
    background: str,
    text: str = TEXT,
) -> None:
    """让标题栏、窗口边框和客户区用同一个底色。

    标题栏属于非客户区，由 DWM 绘制，`SetBackgroundColour` 管不到它。
    `DWMWA_CAPTION_COLOR` 需要 Windows 11 22H2 及以上：老系统调用会失败，
    这里静默跳过，标题栏保持系统默认，不影响任何功能。
    """
    api = _dwm()
    if api is None:
        return
    try:
        hwnd = ctypes.c_void_p(window.GetHandle())
        for attribute, colour in (
            (_DWMWA_BORDER_COLOUR, background),
            (_DWMWA_CAPTION_COLOUR, background),
            (_DWMWA_TEXT_COLOUR, text),
        ):
            value = ctypes.c_int32(_colorref(colour))
            api.DwmSetWindowAttribute(
                hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value)
            )
    except Exception:
        return
