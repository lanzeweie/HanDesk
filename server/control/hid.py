"""鼠标 / 键盘模拟（pynput）。

UIPI 说明（ARCHITECTURE.md §5.8.3）：HanDeck 以标准用户权限运行，模拟输入
无法穿透到管理员权限窗口（任务管理器、UAC 等）。这是 Windows 的安全边界，
不是实现缺陷，因此这里不做提权尝试。

pynput 没有「相对移动」API，只能读当前位置再加偏移写回；为降低高频移动的
开销，控制器实例只创建一次。
"""

from __future__ import annotations

import logging
import threading
from typing import Any

logger = logging.getLogger(__name__)

_lock = threading.RLock()
_mouse: Any = None
_keyboard: Any = None

# 键盘按键白名单：值是一串要依次按下的键，最后一个才是主角，前面都是修饰键。
# 单键写一个 token，组合键写多个（如 Ctrl+Tab = ("ctrl", "tab")）。未知按键直接
# 拒绝而不是猜，网络上永远拿不到任意键名。
#
# 这份表按「躺床上单手遥控」的真实频率收过一轮：只留按一下就成立、并且真会按的键，
# 剪切板编辑类（Ctrl+A/C/X/V/F）、行首行尾（Home/End）、退格删除、Win 开始菜单、
# 截图（要鼠标框选）全部移出，换成看片/浏览器/窗口管理的高频组合。
_KEY_MAP: dict[str, tuple[str, ...]] = {
    # 方向盘
    "UP": ("up",),
    "DOWN": ("down",),
    "LEFT": ("left",),
    "RIGHT": ("right",),
    "ENTER": ("enter",),
    # 看片与全屏
    "SPACE": ("space",),
    "F": ("f",),
    "ESC": ("esc",),
    "M": ("m",),
    "ALT_ENTER": ("alt", "enter"),
    "F11": ("f11",),
    # 网页与翻页
    "PAGE_UP": ("page_up",),
    "PAGE_DOWN": ("page_down",),
    "F5": ("f5",),
    "CTRL_SHIFT_TAB": ("ctrl", "shift", "tab"),
    "CTRL_TAB": ("ctrl", "tab"),
    "ALT_LEFT": ("alt", "left"),
    # 窗口
    "ALT_TAB": ("alt", "tab"),
    "WIN_TAB": ("cmd", "tab"),
    "WIN_UP": ("cmd", "up"),
    "WIN_D": ("cmd", "d"),
    "CTRL_W": ("ctrl", "w"),
    "ALT_F4": ("alt", "f4"),
    # 救场与微调
    "CTRL_SHIFT_T": ("ctrl", "shift", "t"),
    "CTRL_PLUS": ("ctrl", "="),
    "CTRL_MINUS": ("ctrl", "-"),
    "TAB": ("tab",),
    "CTRL_Z": ("ctrl", "z"),
    "CTRL_S": ("ctrl", "s"),
}

# pynput 里不属于「字符键」的那些名字。
_SPECIAL_KEYS = {
    "alt", "alt_gr", "alt_l", "alt_r", "backspace", "caps_lock", "cmd", "cmd_l",
    "cmd_r", "ctrl", "ctrl_l", "ctrl_r", "delete", "down", "end", "enter", "esc",
    "f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8", "f9", "f10", "f11", "f12",
    "home", "insert", "left", "menu", "page_down", "page_up", "pause",
    "print_screen", "right", "scroll_lock", "shift", "shift_l", "shift_r",
    "space", "tab", "up",
}

_BUTTON_NAMES = ("left", "right", "middle")


def _mouse_controller():
    global _mouse
    with _lock:
        if _mouse is None:
            from pynput import mouse as pynput_mouse

            _mouse = pynput_mouse.Controller()
        return _mouse


def _keyboard_controller():
    global _keyboard
    with _lock:
        if _keyboard is None:
            from pynput import keyboard as pynput_keyboard

            _keyboard = pynput_keyboard.Controller()
        return _keyboard


def mouse_move(dx: int, dy: int) -> None:
    """相对移动光标。dx/dy 已由手机端完成加速度映射。"""
    try:
        offset_x = int(dx)
        offset_y = int(dy)
    except (TypeError, ValueError):
        return
    if offset_x == 0 and offset_y == 0:
        return
    controller = _mouse_controller()
    with _lock:
        current_x, current_y = controller.position
        controller.position = (int(current_x) + offset_x, int(current_y) + offset_y)


def mouse_click(button: str) -> None:
    """点击或按住 / 释放左键（长按拖拽框选用 left_down / left_up）。"""
    from pynput import mouse as pynput_mouse

    controller = _mouse_controller()
    name = str(button or "").lower()
    with _lock:
        if name in _BUTTON_NAMES:
            controller.click(getattr(pynput_mouse.Button, name), 1)
            return
        if name == "left_down":
            controller.press(pynput_mouse.Button.left)
            return
        if name == "left_up":
            controller.release(pynput_mouse.Button.left)
            return
    raise ValueError(f"未知鼠标按键: {button!r}")


def mouse_scroll(dy: int) -> None:
    """垂直滚轮。pynput 的 dy 正值向上。"""
    try:
        amount = int(dy)
    except (TypeError, ValueError):
        return
    if amount == 0:
        return
    with _lock:
        _mouse_controller().scroll(0, amount)


def _resolve_token(token: str):
    """把 token 翻成 pynput 能按的东西：特殊键查 Key，单字符走 from_char。"""
    from pynput import keyboard as pynput_keyboard

    if token in _SPECIAL_KEYS:
        return getattr(pynput_keyboard.Key, token)
    if len(token) == 1:
        return pynput_keyboard.KeyCode.from_char(token)
    raise ValueError(f"未知按键片段: {token!r}")


def key_press(key: str) -> None:
    """按下并释放一个键或组合键（如 CTRL_C）。"""
    name = str(key or "").upper()
    tokens = _KEY_MAP.get(name)
    if tokens is None:
        raise ValueError(f"未知按键: {key!r}")

    keys = [_resolve_token(token) for token in tokens]
    controller = _keyboard_controller()
    with _lock:
        for target in keys:
            controller.press(target)
        # 逆序松开：先放主键，再放修饰键，否则 Ctrl 会粘在后续输入上。
        for target in reversed(keys):
            controller.release(target)
