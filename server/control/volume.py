"""主音量控制（Windows Core Audio）。

pycaw 通过 COM 暴露音频端点，任何进入本模块的工作线程都必须先
`CoInitialize`，否则 FastAPI 线程池里会抛 `RPC_E_CHANGED_MODE`
或 `CO_E_NOTINITIALIZED`（见 ARCHITECTURE.md §5.8）。

对外函数全部返回真实生效后的值，调用方（ws_handler / hw_monitor）
据此下发 HW_STATE_SYNC，避免手机滑块的乐观值与系统状态漂移。
"""

from __future__ import annotations

import contextlib
import ctypes
import logging
import threading
import time
from ctypes import wintypes
from typing import Iterator

logger = logging.getLogger(__name__)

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
    return max(0, min(100, int(round(percent))))


def get_volume() -> int:
    """当前主音量百分比（0-100）。"""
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
    with _lock, _com_apartment():
        return bool(_endpoint_volume().GetMute())


def set_mute(muted, value=None) -> bool:
    """设置静音状态并返回生效值。`value` 优先，供 action 分发器使用。"""
    target = muted if value is None else value
    flag = bool(target)
    with _lock, _com_apartment():
        endpoint = _endpoint_volume()
        endpoint.SetMute(flag, None)
        return bool(endpoint.GetMute())


def toggle_mute() -> bool:
    """切换静音，返回切换后的状态。"""
    with _lock, _com_apartment():
        endpoint = _endpoint_volume()
        endpoint.SetMute(not bool(endpoint.GetMute()), None)
        return bool(endpoint.GetMute())


def snapshot() -> dict:
    """音量 + 静音一并读取，供 HW_STATE_SYNC 使用。"""
    with _lock, _com_apartment():
        endpoint = _endpoint_volume()
        return {
            "volume": _clamp(endpoint.GetMasterVolumeLevelScalar() * 100),
            "muted": bool(endpoint.GetMute()),
        }
