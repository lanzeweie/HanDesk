"""媒体控制：SMTC 读取播放信息 + 媒体键执行。

SMTC（GlobalSystemMediaTransportControlsSessionManager）是 WinRT API，
必须 await，因此本模块的函数都是协程，由 ws_handler 的 asyncio 循环直接调用，
不需要额外线程。

没有活动会话（没开播放器）时返回 `playing=False` 的空状态，而不是报错。
"""

from __future__ import annotations

import asyncio
import base64
import logging
from typing import Any

logger = logging.getLogger(__name__)

# SMTC 的 playback_status 有一点回报延迟：刚下发完指令就立刻回读，
# 拿到的还是上一条状态，手机那头就会出现「按了暂停还显示播放」。
_SETTLE_SECONDS = 0.2

_CMD_METHODS = {
    "play_pause": "try_toggle_play_pause_async",
    "next": "try_skip_next_async",
    "prev": "try_skip_previous_async",
}

# 兜底媒体键（VK 码）：SMTC 会话拿不到时仍能把按键发下去。
_VK_MEDIA_KEYS = {
    "play_pause": 0xB3,  # VK_MEDIA_PLAY_PAUSE
    "next": 0xB0,  # VK_MEDIA_NEXT_TRACK
    "prev": 0xB1,  # VK_MEDIA_PREV_TRACK
}

_EMPTY_STATE: dict[str, Any] = {
    "playing": False,
    "track": "",
    "artist": "",
    "app": "",
    "thumbnail": None,
}


async def _current_session():
    from winsdk.windows.media.control import (
        GlobalSystemMediaTransportControlsSessionManager as SessionManager,
    )

    manager = await SessionManager.request_async()
    if manager is None:
        return None
    return manager.get_current_session()


def _status_playing(playback_info) -> bool:
    if playback_info is None:
        return False
    from winsdk.windows.media.control import (
        GlobalSystemMediaTransportControlsSessionPlaybackStatus as PlaybackStatus,
    )

    return playback_info.playback_status == PlaybackStatus.PLAYING


async def _thumbnail_url(properties) -> str | None:
    """SMTC 封面：PNG 流 → data URL，手机媒体卡直接当 <img> 显示。"""
    reference = getattr(properties, "thumbnail", None)
    if reference is None:
        return None
    from winsdk.windows.storage.streams import DataReader

    stream = await reference.open_read_async()
    size = stream.size
    if not size:
        return None
    reader = DataReader(stream)
    await reader.load_async(size)
    raw = bytes(reader.read_buffer(size))
    return "data:image/png;base64," + base64.b64encode(raw).decode("ascii")


async def get_media_info() -> dict[str, Any]:
    """当前播放状态；无会话时返回空状态。"""
    try:
        session = await _current_session()
    except Exception as exc:
        logger.debug("获取 SMTC 会话失败: %s", exc)
        return dict(_EMPTY_STATE)
    if session is None:
        return dict(_EMPTY_STATE)

    state = dict(_EMPTY_STATE)
    try:
        properties = await session.try_get_media_properties_async()
        if properties is not None:
            state["track"] = properties.title or ""
            state["artist"] = properties.artist or ""
            state["thumbnail"] = await _thumbnail_url(properties)
        state["app"] = session.source_app_user_model_id or ""
        state["playing"] = _status_playing(session.get_playback_info())
    except Exception as exc:
        logger.debug("读取媒体信息失败: %s", exc)
    return state


_KEYEVENTF_KEYUP = 0x0002
_user32 = None


def _keybd_event_api():
    """keybd_event 的签名单独钉住，避免 64 位下参数被默认 int 规则截断。"""
    global _user32
    if _user32 is None:
        import ctypes
        from ctypes import wintypes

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


def _send_media_key(vk_code: int) -> None:
    user32 = _keybd_event_api()
    user32.keybd_event(vk_code, 0, 0, None)
    user32.keybd_event(vk_code, 0, _KEYEVENTF_KEYUP, None)


async def media_cmd(cmd: str) -> bool:
    """执行媒体控制，返回是否成功。SMTC 不可用时退回媒体键。"""
    method_name = _CMD_METHODS.get(str(cmd or "").lower())
    if method_name is None:
        raise ValueError(f"未知媒体指令: {cmd!r}")

    try:
        session = await _current_session()
    except Exception as exc:
        logger.debug("获取 SMTC 会话失败，改用媒体键: %s", exc)
        session = None

    if session is not None:
        try:
            accepted = await getattr(session, method_name)()
            if accepted:
                await asyncio.sleep(_SETTLE_SECONDS)
                return True
            logger.info("SMTC 拒绝了 %s，退回媒体键", cmd)
        except Exception as exc:
            logger.info("SMTC 指令失败（%s），退回媒体键", exc)

    _send_media_key(_VK_MEDIA_KEYS[str(cmd).lower()])
    return True


async def media_play_pause(value: Any = None) -> bool:
    """orderlist `_handler` 入口。"""
    return await media_cmd("play_pause")
