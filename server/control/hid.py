"""鼠标 / 键盘模拟。

Windows 保留 pynput 与 UIPI 安全边界；Linux 优先使用内核 `/dev/uinput` 虚拟
鼠标/键盘（纯相对位移 `EV_REL` + `EV_KEY`，原生兼容 Wayland / GNOME / KDE /
X11，彻底避免 XWayland 下 `XQueryPointer` 坐标冻结导致的光标原地转圈）；若无
`/dev/uinput` 权限则回退到 X11（鼠标移动改用 XTest `detail=1` 相对位移，不再
依赖 `query_pointer` 读绝对坐标）。无可用后端时按类别去重记录告警并安全降级。
"""

from __future__ import annotations

import atexit
import logging
import os
import struct
import sys
import threading
import time
from typing import Any

if sys.platform.startswith("linux"):
    import fcntl
else:
    fcntl = None

logger = logging.getLogger(__name__)

_IS_WINDOWS = sys.platform == "win32"
_IS_LINUX = sys.platform.startswith("linux")
_INIT_RETRY_COOLDOWN = 30.0
_input_warnings_logged: set[str] = set()

_lock = threading.RLock()
_mouse: Any = None
_keyboard: Any = None
_mouse_failed_until: float = 0.0
_keyboard_failed_until: float = 0.0
_uinput_mouse: "_UInputMouse | None" = None
_uinput_keyboard: "_UInputKeyboard | None" = None
_uinput_mouse_failed_until: float = 0.0
_uinput_keyboard_failed_until: float = 0.0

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

# Linux <linux/uinput.h> 与 <linux/input-event-codes.h> 常量
_UI_SET_EVBIT = 0x40045564
_UI_SET_KEYBIT = 0x40045565
_UI_SET_RELBIT = 0x40045566
_UI_DEV_SETUP = 0x405C5503
_UI_DEV_CREATE = 0x5501
_UI_DEV_DESTROY = 0x5502

_EV_SYN = 0x00
_EV_KEY = 0x01
_EV_REL = 0x02
_SYN_REPORT = 0x00
_REL_X = 0x00
_REL_Y = 0x01
_REL_WHEEL = 0x08
_BUS_VIRTUAL = 0x06

_UINPUT_BUTTONS = {
    "left": 0x110,    # BTN_LEFT
    "right": 0x111,   # BTN_RIGHT
    "middle": 0x112,  # BTN_MIDDLE
}

_UINPUT_KEYCODES: dict[str, int] = {
    "esc": 1,
    "-": 12,
    "=": 13,
    "tab": 15,
    "w": 17,
    "t": 20,
    "enter": 28,
    "ctrl": 29,
    "s": 31,
    "d": 32,
    "f": 33,
    "shift": 42,
    "z": 44,
    "m": 50,
    "alt": 56,
    "space": 57,
    "f4": 62,
    "f5": 63,
    "f11": 87,
    "up": 103,
    "page_up": 104,
    "left": 105,
    "right": 106,
    "down": 108,
    "page_down": 109,
    "cmd": 125,
    "super": 125,
    "win": 125,
    "meta": 125,
}


class _UInputBase:
    """最小纯标准库 /dev/uinput 虚拟设备封装。"""

    def __init__(self, fd: int) -> None:
        self._fd: int | None = fd

    def _emit(self, ev_type: int, code: int, value: int) -> None:
        if self._fd is None:
            raise OSError("uinput 设备已关闭")
        os.write(self._fd, struct.pack("llHHi", 0, 0, ev_type, code, value))

    def _syn(self) -> None:
        self._emit(_EV_SYN, _SYN_REPORT, 0)

    def close(self) -> None:
        fd = self._fd
        if fd is None:
            return
        self._fd = None
        try:
            if fcntl is not None:
                fcntl.ioctl(fd, _UI_DEV_DESTROY)
        except OSError:
            pass
        try:
            os.close(fd)
        except OSError:
            pass


class _UInputMouse(_UInputBase):
    @classmethod
    def open(cls) -> "_UInputMouse":
        if fcntl is None:
            raise OSError("当前平台不支持 uinput")
        fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
        try:
            fcntl.ioctl(fd, _UI_SET_EVBIT, _EV_KEY)
            for code in _UINPUT_BUTTONS.values():
                fcntl.ioctl(fd, _UI_SET_KEYBIT, code)
            fcntl.ioctl(fd, _UI_SET_EVBIT, _EV_REL)
            for rel in (_REL_X, _REL_Y, _REL_WHEEL):
                fcntl.ioctl(fd, _UI_SET_RELBIT, rel)
            setup = struct.pack(
                "HHHH80sI", _BUS_VIRTUAL, 0x1D6B, 0x0104, 1, b"HanDeck Virtual Mouse", 0
            )
            fcntl.ioctl(fd, _UI_DEV_SETUP, setup)
            fcntl.ioctl(fd, _UI_DEV_CREATE)
        except Exception:
            try:
                os.close(fd)
            except OSError:
                pass
            raise
        # 等待 udev / libinput 识别新建的虚拟指针设备，避免首帧被吞。
        time.sleep(0.15)
        return cls(fd)

    def move(self, dx: int, dy: int) -> None:
        if dx:
            self._emit(_EV_REL, _REL_X, dx)
        if dy:
            self._emit(_EV_REL, _REL_Y, dy)
        self._syn()

    def click(self, button: str) -> None:
        code = _UINPUT_BUTTONS[button]
        self._emit(_EV_KEY, code, 1)
        self._syn()
        self._emit(_EV_KEY, code, 0)
        self._syn()

    def press_left(self) -> None:
        self._emit(_EV_KEY, _UINPUT_BUTTONS["left"], 1)
        self._syn()

    def release_left(self) -> None:
        self._emit(_EV_KEY, _UINPUT_BUTTONS["left"], 0)
        self._syn()

    def scroll(self, dy: int) -> None:
        self._emit(_EV_REL, _REL_WHEEL, dy)
        self._syn()


class _UInputKeyboard(_UInputBase):
    @classmethod
    def open(cls) -> "_UInputKeyboard":
        if fcntl is None:
            raise OSError("当前平台不支持 uinput")
        fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
        try:
            fcntl.ioctl(fd, _UI_SET_EVBIT, _EV_KEY)
            for code in sorted(set(_UINPUT_KEYCODES.values())):
                fcntl.ioctl(fd, _UI_SET_KEYBIT, code)
            setup = struct.pack(
                "HHHH80sI", _BUS_VIRTUAL, 0x1D6B, 0x0105, 1, b"HanDeck Virtual Keyboard", 0
            )
            fcntl.ioctl(fd, _UI_DEV_SETUP, setup)
            fcntl.ioctl(fd, _UI_DEV_CREATE)
        except Exception:
            try:
                os.close(fd)
            except OSError:
                pass
            raise
        time.sleep(0.15)
        return cls(fd)

    def press_combo(self, codes: list[int]) -> None:
        for code in codes:
            self._emit(_EV_KEY, code, 1)
            self._syn()
        time.sleep(0.01)
        for code in reversed(codes):
            self._emit(_EV_KEY, code, 0)
            self._syn()


def _cleanup_uinput() -> None:
    global _uinput_mouse, _uinput_keyboard
    with _lock:
        if _uinput_mouse is not None:
            _uinput_mouse.close()
            _uinput_mouse = None
        if _uinput_keyboard is not None:
            _uinput_keyboard.close()
            _uinput_keyboard = None


if _IS_LINUX:
    atexit.register(_cleanup_uinput)


def _warn_input_unavailable(category: str, message: str) -> None:
    with _lock:
        if category in _input_warnings_logged:
            return
        _input_warnings_logged.add(category)
    logger.warning("%s；输入模拟已降级", message)


def _linux_display_available() -> bool:
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def _get_uinput_mouse() -> _UInputMouse | None:
    global _uinput_mouse, _uinput_mouse_failed_until
    if not _IS_LINUX:
        return None
    with _lock:
        if _uinput_mouse is not None:
            return _uinput_mouse
        now = time.monotonic()
        if now < _uinput_mouse_failed_until:
            return None
        try:
            _uinput_mouse = _UInputMouse.open()
            _uinput_mouse_failed_until = 0.0
            logger.info("Linux 触控板已启用内核 /dev/uinput 相对位移后端")
            return _uinput_mouse
        except OSError as exc:
            _uinput_mouse_failed_until = time.monotonic() + _INIT_RETRY_COOLDOWN
            logger.debug("无法打开 /dev/uinput 鼠标设备，回退 X11：%s", exc)
            return None


def _get_uinput_keyboard() -> _UInputKeyboard | None:
    global _uinput_keyboard, _uinput_keyboard_failed_until
    if not _IS_LINUX:
        return None
    with _lock:
        if _uinput_keyboard is not None:
            return _uinput_keyboard
        now = time.monotonic()
        if now < _uinput_keyboard_failed_until:
            return None
        try:
            _uinput_keyboard = _UInputKeyboard.open()
            _uinput_keyboard_failed_until = 0.0
            logger.info("Linux 键盘注入已启用内核 /dev/uinput 后端")
            return _uinput_keyboard
        except OSError as exc:
            _uinput_keyboard_failed_until = time.monotonic() + _INIT_RETRY_COOLDOWN
            logger.debug("无法打开 /dev/uinput 键盘设备，回退 X11：%s", exc)
            return None


def _mouse_controller():
    global _mouse, _mouse_failed_until
    with _lock:
        if _mouse is not None:
            return _mouse
        now = time.monotonic()
        if not _IS_WINDOWS and now < _mouse_failed_until:
            return None
        if not _IS_WINDOWS and not _linux_display_available():
            _mouse_failed_until = now + _INIT_RETRY_COOLDOWN
            _warn_input_unavailable(
                "mouse_display", "当前 Linux 会话没有 DISPLAY 或 WAYLAND_DISPLAY"
            )
            return None
        try:
            from pynput import mouse as pynput_mouse

            _mouse = pynput_mouse.Controller()
            _mouse_failed_until = 0.0
        except Exception as exc:
            if _IS_WINDOWS:
                raise
            _mouse_failed_until = time.monotonic() + _INIT_RETRY_COOLDOWN
            _warn_input_unavailable("mouse_init", f"初始化 pynput 鼠标控制失败：{exc}")
            return None
        return _mouse


def _keyboard_controller():
    global _keyboard, _keyboard_failed_until
    with _lock:
        if _keyboard is not None:
            return _keyboard
        now = time.monotonic()
        if not _IS_WINDOWS and now < _keyboard_failed_until:
            return None
        if not _IS_WINDOWS and not _linux_display_available():
            _keyboard_failed_until = now + _INIT_RETRY_COOLDOWN
            _warn_input_unavailable(
                "keyboard_display", "当前 Linux 会话没有 DISPLAY 或 WAYLAND_DISPLAY"
            )
            return None
        try:
            from pynput import keyboard as pynput_keyboard

            _keyboard = pynput_keyboard.Controller()
            _keyboard_failed_until = 0.0
        except Exception as exc:
            if _IS_WINDOWS:
                raise
            _keyboard_failed_until = time.monotonic() + _INIT_RETRY_COOLDOWN
            _warn_input_unavailable("keyboard_init", f"初始化 pynput 键盘控制失败：{exc}")
            return None
        return _keyboard


def _x11_relative_move(controller: Any, dx: int, dy: int) -> bool:
    """X11 回退路径使用 XTest detail=1 相对位移，避免 XWayland 下 query_pointer 冻结。"""
    display = getattr(controller, "_display", None)
    if display is None:
        return False
    import Xlib.X
    import Xlib.ext.xtest

    Xlib.ext.xtest.fake_input(display, Xlib.X.MotionNotify, detail=1, x=dx, y=dy)
    display.sync()
    return True


def mouse_move(dx: int, dy: int) -> None:
    """相对移动光标。dx/dy 已由手机端完成加速度映射。"""
    global _uinput_mouse, _uinput_mouse_failed_until
    try:
        offset_x = int(dx)
        offset_y = int(dy)
    except (TypeError, ValueError):
        return
    if offset_x == 0 and offset_y == 0:
        return

    if _IS_LINUX:
        umouse = _get_uinput_mouse()
        if umouse is not None:
            try:
                with _lock:
                    umouse.move(offset_x, offset_y)
                return
            except OSError as exc:
                with _lock:
                    umouse.close()
                    if _uinput_mouse is umouse:
                        _uinput_mouse = None
                    _uinput_mouse_failed_until = time.monotonic() + _INIT_RETRY_COOLDOWN
                logger.debug("uinput 鼠标移动失败，回退 X11：%s", exc)

    controller = _mouse_controller()
    if controller is None:
        return
    try:
        with _lock:
            if _IS_LINUX and _x11_relative_move(controller, offset_x, offset_y):
                return
            current_x, current_y = controller.position
            controller.position = (int(current_x) + offset_x, int(current_y) + offset_y)
    except Exception as exc:
        if _IS_WINDOWS:
            raise
        _warn_input_unavailable("mouse_runtime", f"Linux 鼠标移动失败：{exc}")


def mouse_click(button: str) -> None:
    """点击或按住 / 释放左键（长按拖拽框选用 left_down / left_up）。"""
    global _uinput_mouse, _uinput_mouse_failed_until
    name = str(button or "").lower()
    if name not in _BUTTON_NAMES and name not in ("left_down", "left_up"):
        raise ValueError(f"未知鼠标按键: {button!r}")

    if _IS_LINUX:
        umouse = _get_uinput_mouse()
        if umouse is not None:
            try:
                with _lock:
                    if name in _BUTTON_NAMES:
                        umouse.click(name)
                    elif name == "left_down":
                        umouse.press_left()
                    else:
                        umouse.release_left()
                return
            except OSError as exc:
                with _lock:
                    umouse.close()
                    if _uinput_mouse is umouse:
                        _uinput_mouse = None
                    _uinput_mouse_failed_until = time.monotonic() + _INIT_RETRY_COOLDOWN
                logger.debug("uinput 鼠标按键失败，回退 X11：%s", exc)

    controller = _mouse_controller()
    if controller is None:
        return
    try:
        from pynput import mouse as pynput_mouse

        with _lock:
            if name in _BUTTON_NAMES:
                controller.click(getattr(pynput_mouse.Button, name), 1)
            elif name == "left_down":
                controller.press(pynput_mouse.Button.left)
            else:
                controller.release(pynput_mouse.Button.left)
    except Exception as exc:
        if _IS_WINDOWS:
            raise
        _warn_input_unavailable("mouse_runtime", f"Linux 鼠标按键失败：{exc}")


def mouse_scroll(dy: int) -> None:
    """垂直滚轮。正值向上，负值向下。"""
    global _uinput_mouse, _uinput_mouse_failed_until
    try:
        amount = int(dy)
    except (TypeError, ValueError):
        return
    if amount == 0:
        return

    if _IS_LINUX:
        umouse = _get_uinput_mouse()
        if umouse is not None:
            try:
                with _lock:
                    umouse.scroll(amount)
                return
            except OSError as exc:
                with _lock:
                    umouse.close()
                    if _uinput_mouse is umouse:
                        _uinput_mouse = None
                    _uinput_mouse_failed_until = time.monotonic() + _INIT_RETRY_COOLDOWN
                logger.debug("uinput 鼠标滚轮失败，回退 X11：%s", exc)

    controller = _mouse_controller()
    if controller is None:
        return
    try:
        with _lock:
            controller.scroll(0, amount)
    except Exception as exc:
        if _IS_WINDOWS:
            raise
        _warn_input_unavailable("mouse_runtime", f"Linux 鼠标滚轮失败：{exc}")


def _resolve_token(token: str):
    """把 token 翻成 pynput 能按的东西：特殊键查 Key，单字符走 from_char。"""
    from pynput import keyboard as pynput_keyboard

    if token in ("cmd", "super", "win", "meta"):
        token = "cmd"
    if token in _SPECIAL_KEYS:
        return getattr(pynput_keyboard.Key, token)
    if len(token) == 1:
        return pynput_keyboard.KeyCode.from_char(token)
    raise ValueError(f"未知按键片段: {token!r}")


def key_press(key: str) -> None:
    """按下并释放一个键或组合键（如 CTRL_C）。"""
    global _uinput_keyboard, _uinput_keyboard_failed_until
    name = str(key or "").upper()
    tokens = _KEY_MAP.get(name)
    if tokens is None:
        raise ValueError(f"未知按键: {key!r}")

    if _IS_LINUX:
        codes = [_UINPUT_KEYCODES.get(token) for token in tokens]
        if all(code is not None for code in codes):
            ukbd = _get_uinput_keyboard()
            if ukbd is not None:
                try:
                    with _lock:
                        ukbd.press_combo([int(code) for code in codes])
                    return
                except OSError as exc:
                    with _lock:
                        ukbd.close()
                        if _uinput_keyboard is ukbd:
                            _uinput_keyboard = None
                        _uinput_keyboard_failed_until = time.monotonic() + _INIT_RETRY_COOLDOWN
                    logger.debug("uinput 键盘注入失败，回退 X11：%s", exc)

    controller = _keyboard_controller()
    if controller is None:
        return
    try:
        keys = [_resolve_token(token) for token in tokens]
    except ValueError:
        raise
    except Exception as exc:
        if _IS_WINDOWS:
            raise
        _warn_input_unavailable("keyboard_init", f"初始化 pynput 键盘按键失败：{exc}")
        return
    try:
        with _lock:
            for target in keys:
                controller.press(target)
            # 逆序松开：先放主键，再放修饰键，否则 Ctrl 会粘在后续输入上。
            for target in reversed(keys):
                controller.release(target)
    except Exception as exc:
        if _IS_WINDOWS:
            raise
        _warn_input_unavailable("keyboard_runtime", f"Linux 键盘注入失败：{exc}")
