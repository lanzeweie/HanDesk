"""主音量控制。

Windows 走 Core Audio（pycaw / COM）；Linux 按 `wpctl` → `pactl` → `amixer`
顺序探测，写入后一定回读系统真实值。没有可用后端时 `snapshot()` 返回空字典，
上层据此隐藏音量控件；其它读取/写入函数明确抛 RuntimeError，不伪造成功。
"""

from __future__ import annotations

import contextlib
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from typing import Iterator

from control import _linux_dbus

logger = logging.getLogger(__name__)

_IS_WINDOWS = sys.platform == "win32"
_COMMAND_TIMEOUT = 2.0

if _IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

_lock = threading.RLock()

# 媒体键：Windows 的 Shell 只对这三个 VK 弹原生音量 OSD。
# 直接 SetMasterVolumeLevelScalar 只改音量，屏幕上不会有任何提示。
_VK_VOLUME_UP = 0xAF
_VK_VOLUME_DOWN = 0xAE
_KEYEVENTF_KEYUP = 0x0002

_user32 = None


def _keybd_event_api():
    """keybd_event 的签名单独钉住，避免 64 位下参数被默认 int 规则截断。"""
    global _user32
    if _user32 is None:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.keybd_event.argtypes = [
            wintypes.BYTE,
            wintypes.BYTE,
            wintypes.DWORD,
            ctypes.c_void_p,
        ]
        user32.keybd_event.restype = None
        _user32 = user32
    return _user32


def _tap_volume_key(vk: int, times: int) -> None:
    """逐次敲击媒体键，把系统原生音量 OSD 叫出来。

    这是唯一能触发 Windows 原生音量 OSD 的途径；按键失败只是没有 OSD，
    不影响音量本身（音量由 SetMasterVolumeLevelScalar 负责）。
    """
    try:
        user32 = _keybd_event_api()
        for _ in range(max(0, int(times))):
            user32.keybd_event(vk, 0, 0, None)
            user32.keybd_event(vk, 0, _KEYEVENTF_KEYUP, None)
    except Exception as exc:  # pragma: no cover - 无桌面会话时才会走到
        logger.debug("发送音量媒体键失败: %s", exc)


@contextlib.contextmanager
def _com_apartment() -> Iterator[None]:
    """进入线程即初始化 COM，退出时配对释放。

    comtypes 的接口指针一旦跨过 `CoUninitialize` 再被析构，会在 GC 里抛
    「Win32 exception occurred releasing IUnknown」。所以先强制回收一轮，
    让端点对象在 apartment 内释放干净，再收尾。
    """
    import gc

    import pythoncom

    pythoncom.CoInitialize()
    try:
        yield
    finally:
        gc.collect()
        pythoncom.CoUninitialize()


def _endpoint_volume():
    """取默认扬声器的 IAudioEndpointVolume。

    pycaw 2024 之后 `AudioUtilities.GetSpeakers()` 直接给出带
    `EndpointVolume` 属性的 AudioDevice；更早期的版本需要自己 Activate。
    两条路都留着，免得依赖升级就把音量功能打断。
    """
    from pycaw.pycaw import AudioUtilities

    device = AudioUtilities.GetSpeakers()
    if device is None:
        raise RuntimeError("未找到默认扬声器设备")

    endpoint = getattr(device, "EndpointVolume", None)
    if endpoint is not None:
        return endpoint

    from ctypes import POINTER, cast

    from comtypes import CLSCTX_ALL
    from pycaw.pycaw import IAudioEndpointVolume

    interface = device.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
    return cast(interface, POINTER(IAudioEndpointVolume))


def _clamp(percent: float) -> int:
    return max(0, min(100, int(round(float(percent)))))


def _coerce_level(value) -> int:
    try:
        return _clamp(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"音量取值非法: {value!r}") from exc


# --------------------------------------------------------------------------- #
# Linux 后端：wpctl → pactl → amixer
# --------------------------------------------------------------------------- #


def _linux_run(args: list[str]) -> subprocess.CompletedProcess[str] | None:
    env = os.environ.copy()
    env["LC_ALL"] = "C"
    try:
        return subprocess.run(
            args,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=_COMMAND_TIMEOUT,
            start_new_session=True,
            env=env,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.debug("执行 %s 失败: %s", args[0], exc)
        return None


def _wpctl_state() -> dict | None:
    result = _linux_run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"])
    if result is None or result.returncode != 0:
        return None
    match = re.search(r"Volume:\s*([0-9]+(?:\.[0-9]+)?)", result.stdout)
    if match is None:
        return None
    return {
        "volume": _clamp(float(match.group(1)) * 100.0),
        "muted": "[MUTED]" in result.stdout.upper(),
    }


def _wpctl_set_volume(level: int) -> bool:
    result = _linux_run(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{level}%"])
    return bool(result is not None and result.returncode == 0)


def _wpctl_set_mute(muted: bool) -> bool:
    result = _linux_run(
        ["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "1" if muted else "0"]
    )
    return bool(result is not None and result.returncode == 0)


def _pactl_state() -> dict | None:
    volume_result = _linux_run(["pactl", "get-sink-volume", "@DEFAULT_SINK@"])
    mute_result = _linux_run(["pactl", "get-sink-mute", "@DEFAULT_SINK@"])
    if (
        volume_result is None
        or volume_result.returncode != 0
        or mute_result is None
        or mute_result.returncode != 0
    ):
        return None
    volume_match = re.search(r"(\d+)%", volume_result.stdout)
    mute_match = re.search(r"Mute:\s*(yes|no)", mute_result.stdout, re.IGNORECASE)
    if volume_match is None or mute_match is None:
        return None
    return {
        "volume": _clamp(int(volume_match.group(1))),
        "muted": mute_match.group(1).lower() == "yes",
    }


def _pactl_set_volume(level: int) -> bool:
    result = _linux_run(
        ["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{level}%"]
    )
    return bool(result is not None and result.returncode == 0)


def _pactl_set_mute(muted: bool) -> bool:
    result = _linux_run(
        ["pactl", "set-sink-mute", "@DEFAULT_SINK@", "1" if muted else "0"]
    )
    return bool(result is not None and result.returncode == 0)


_AMIXER_CONTROLS = ("Master", "PCM")
_cached_linux_backend: str | None = None
_cached_amixer_control: str | None = None


def _amixer_read(control: str) -> dict | None:
    result = _linux_run(["amixer", "get", control])
    if result is None or result.returncode != 0:
        return None
    match = re.search(r"\[(\d+)%\]", result.stdout)
    if match is None:
        return None
    flags = [flag.lower() for flag in re.findall(r"\[(on|off)\]", result.stdout, re.IGNORECASE)]
    muted = bool(flags) and all(flag == "off" for flag in flags)
    return {"volume": _clamp(int(match.group(1))), "muted": muted, "_control": control}


def _amixer_candidate_controls() -> tuple[str, ...]:
    if _cached_amixer_control in _AMIXER_CONTROLS:
        return (_cached_amixer_control,) + tuple(
            c for c in _AMIXER_CONTROLS if c != _cached_amixer_control
        )
    return _AMIXER_CONTROLS


def _amixer_state() -> dict | None:
    global _cached_amixer_control
    for control in _amixer_candidate_controls():
        state = _amixer_read(control)
        if state is not None:
            _cached_amixer_control = control
            return {"volume": state["volume"], "muted": state["muted"]}
    _cached_amixer_control = None
    return None


def _amixer_set(value: str) -> bool:
    global _cached_amixer_control
    for control in _amixer_candidate_controls():
        result = _linux_run(["amixer", "-q", "set", control, value])
        if result is not None and result.returncode == 0:
            _cached_amixer_control = control
            return True
    _cached_amixer_control = None
    return False


def _amixer_set_volume(level: int) -> bool:
    return _amixer_set(f"{level}%")


def _amixer_set_mute(muted: bool) -> bool:
    return _amixer_set("mute" if muted else "unmute")


def _linux_backends():
    backends = (
        ("wpctl", _wpctl_state, _wpctl_set_volume, _wpctl_set_mute),
        ("pactl", _pactl_state, _pactl_set_volume, _pactl_set_mute),
        ("amixer", _amixer_state, _amixer_set_volume, _amixer_set_mute),
    )
    if _cached_linux_backend is None:
        return backends
    preferred = tuple(b for b in backends if b[0] == _cached_linux_backend)
    others = tuple(b for b in backends if b[0] != _cached_linux_backend)
    return preferred + others


def _linux_state() -> dict | None:
    global _cached_linux_backend
    for executable, read_state, _set_volume, _set_mute in _linux_backends():
        if shutil.which(executable) is None:
            continue
        state = read_state()
        if state is not None:
            _cached_linux_backend = executable
            return state
    _cached_linux_backend = None
    return None


def _linux_require_state() -> dict:
    state = _linux_state()
    if state is None:
        raise RuntimeError("当前系统没有可用的音量控制后端")
    return state


def _linux_set_volume(level: int) -> int:
    global _cached_linux_backend
    for executable, read_state, set_volume, _set_mute in _linux_backends():
        if shutil.which(executable) is None:
            continue
        if not set_volume(level):
            continue
        readback = read_state()
        if readback is not None:
            _cached_linux_backend = executable
            actual = int(readback["volume"])
            _linux_dbus.show_volume_osd(actual, bool(readback["muted"]))
            return actual
        readback = _linux_state()
        if readback is None:
            raise RuntimeError("设置音量后无法回读真实值")
        actual = int(readback["volume"])
        _linux_dbus.show_volume_osd(actual, bool(readback["muted"]))
        return actual
    _cached_linux_backend = None
    raise RuntimeError("设置主音量失败：没有可用后端或命令被拒绝")


def _linux_set_mute(muted: bool) -> bool:
    global _cached_linux_backend
    for executable, read_state, _set_volume, set_mute in _linux_backends():
        if shutil.which(executable) is None:
            continue
        if not set_mute(muted):
            continue
        readback = read_state()
        if readback is not None:
            _cached_linux_backend = executable
            actual_muted = bool(readback["muted"])
            _linux_dbus.show_volume_osd(int(readback["volume"]), actual_muted)
            return actual_muted
        readback = _linux_state()
        if readback is None:
            raise RuntimeError("设置静音后无法回读真实值")
        actual_muted = bool(readback["muted"])
        _linux_dbus.show_volume_osd(int(readback["volume"]), actual_muted)
        return actual_muted
    _cached_linux_backend = None
    raise RuntimeError("设置静音失败：没有可用后端或命令被拒绝")


# --------------------------------------------------------------------------- #
# 对外接口
# --------------------------------------------------------------------------- #


def get_volume() -> int:
    """当前主音量百分比（0-100）。"""
    if not _IS_WINDOWS:
        with _lock:
            return int(_linux_require_state()["volume"])
    with _lock, _com_apartment():
        return _clamp(_endpoint_volume().GetMasterVolumeLevelScalar() * 100)


def set_volume(percent, value=None) -> int:
    """设置主音量并返回生效值（0-100）。

    兼容 action 分发器把 `value` 作为第二位置参数传进来。

    策略：API 精确设置（唯一可信来源）+ 一对方向相反的媒体键叫出原生 OSD。
    早先按差值步进按键的做法在快速拖动时会堆积几十个按键，迟到的按键会把
    随后的 API 校正再推走（实测「滑到 25 却停在 100」），所以改成净零按键：
    OSD 显示目标值，音量一点不多走。
    """
    target = percent if value is None else value
    if not _IS_WINDOWS:
        level = _coerce_level(target)
        with _lock:
            return _linux_set_volume(level)
    try:
        level = _clamp(float(target))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"音量取值非法: {target!r}") from exc

    with _lock, _com_apartment():
        endpoint = _endpoint_volume()
        current = _clamp(endpoint.GetMasterVolumeLevelScalar() * 100)
        if current == level:
            return current

        endpoint.SetMasterVolumeLevelScalar(level / 100.0, None)
        # 先朝「还有余量」的方向敲，再敲回来：净变化为 0，但 OSD 会显示 level。
        # 两端没有余量，方向要反过来，否则会打到 0/100 边界上。
        first, second = (
            (_VK_VOLUME_DOWN, _VK_VOLUME_UP)
            if level >= 100
            else (_VK_VOLUME_UP, _VK_VOLUME_DOWN)
        )
        _tap_volume_key(first, 1)
        _tap_volume_key(second, 1)
        # 按键异步生效（实测 ~5ms），等它落地再校验。万一丢了一边，宁可
        # OSD 差 2%，也不能让系统音量停在错的位置。
        time.sleep(0.02)
        actual = _clamp(endpoint.GetMasterVolumeLevelScalar() * 100)
        if actual != level:
            endpoint.SetMasterVolumeLevelScalar(level / 100.0, None)
            actual = level
        return actual


def get_mute() -> bool:
    if not _IS_WINDOWS:
        with _lock:
            return bool(_linux_require_state()["muted"])
    with _lock, _com_apartment():
        return bool(_endpoint_volume().GetMute())


def set_mute(muted, value=None) -> bool:
    """设置静音状态并返回生效值。`value` 优先，供 action 分发器使用。"""
    target = muted if value is None else value
    flag = bool(target)
    if not _IS_WINDOWS:
        with _lock:
            return _linux_set_mute(flag)
    with _lock, _com_apartment():
        endpoint = _endpoint_volume()
        endpoint.SetMute(flag, None)
        return bool(endpoint.GetMute())


def toggle_mute() -> bool:
    """切换静音，返回切换后的状态。"""
    if not _IS_WINDOWS:
        with _lock:
            state = _linux_require_state()
            return _linux_set_mute(not bool(state["muted"]))
    with _lock, _com_apartment():
        endpoint = _endpoint_volume()
        endpoint.SetMute(not bool(endpoint.GetMute()), None)
        return bool(endpoint.GetMute())


def snapshot() -> dict:
    """音量 + 静音一并读取，供 HW_STATE_SYNC 使用。"""
    if not _IS_WINDOWS:
        with _lock:
            state = _linux_state()
        return dict(state) if state is not None else {}
    with _lock, _com_apartment():
        endpoint = _endpoint_volume()
        return {
            "volume": _clamp(endpoint.GetMasterVolumeLevelScalar() * 100),
            "muted": bool(endpoint.GetMute()),
        }
