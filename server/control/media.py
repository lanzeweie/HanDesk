"""媒体控制。

Windows 保留 SMTC 读取播放信息与媒体键兜底；Linux 优先通过 Session D-Bus 直接
访问标准 MPRIS（`org.mpris.MediaPlayer2.*`），免安装 `playerctl` 即可同步曲目、
歌手、应用名、本地封面与播放控制；无 D-Bus 时再回退到 `playerctl`。没有播放器
或播放器拒绝指令时，查询返回空状态，控制返回 `False`，不把异常抛到 WebSocket。
"""

from __future__ import annotations

import asyncio
import base64
import io
import logging
import os
import shutil
import sys
from typing import Any
from urllib.parse import unquote, urlsplit

from control import _linux_dbus

logger = logging.getLogger(__name__)

_IS_WINDOWS = sys.platform == "win32"
_PLAYERCTL_TIMEOUT = 2.0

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

_LINUX_CMD_METHODS = {
    "play_pause": "play-pause",
    "next": "next",
    "prev": "previous",
}

_MPRIS_PREFIX = "org.mpris.MediaPlayer2."
_MPRIS_PATH = "/org/mpris/MediaPlayer2"
_MPRIS_IFACE = "org.mpris.MediaPlayer2"
_MPRIS_PLAYER_IFACE = "org.mpris.MediaPlayer2.Player"
_MPRIS_CMD_METHODS = {
    "play_pause": "PlayPause",
    "next": "Next",
    "prev": "Previous",
}
_THUMBNAIL_MAX_BYTES = 4 * 1024 * 1024
_THUMBNAIL_MAX_DIM = 256

_last_mpris_bus: str | None = None
_thumb_cache_key: tuple[str, int, int] | None = None
_thumb_cache_data: str | None = None

_EMPTY_STATE: dict[str, Any] = {
    "playing": False,
    "track": "",
    "artist": "",
    "app": "",
    "thumbnail": None,
}


_META_SEP = "\x1f"


def _extract_artist(metadata: dict[str, Any]) -> str:
    for field in ("xesam:artist", "xesam:albumArtist"):
        value = metadata.get(field)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, (list, tuple)):
            parts = [str(item).strip() for item in value if str(item).strip()]
            if parts:
                return ", ".join(parts)
    return ""


def _thumbnail_from_art_url(art_url: str) -> str | None:
    """只读取本地 file:// 封面并缩放为轻量 PNG data URL，按 mtime/size 缓存。"""
    global _thumb_cache_key, _thumb_cache_data
    if not art_url:
        return None
    try:
        parsed = urlsplit(art_url)
    except ValueError:
        return None
    if parsed.scheme != "file":
        return None
    path = unquote(parsed.path)
    if not path:
        return None
    try:
        st = os.stat(path)
    except OSError:
        return None
    if not os.path.isfile(path) or st.st_size <= 0 or st.st_size > _THUMBNAIL_MAX_BYTES:
        return None

    cache_key = (path, st.st_mtime_ns, st.st_size)
    if _thumb_cache_key == cache_key:
        return _thumb_cache_data

    try:
        from PIL import Image

        with Image.open(path) as img:
            if img.mode not in ("RGB", "RGBA"):
                img = img.convert("RGBA")
            img.thumbnail((_THUMBNAIL_MAX_DIM, _THUMBNAIL_MAX_DIM))
            buf = io.BytesIO()
            img.save(buf, format="PNG", optimize=True)
            data_url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception as exc:
        logger.debug("读取 MPRIS 本地封面失败（%s）: %s", path, exc)
        return None

    _thumb_cache_key = cache_key
    _thumb_cache_data = data_url
    return data_url


def _mpris_select_player() -> dict[str, Any] | None:
    """扫描 Session Bus 上所有 MPRIS 播放器，按播放态 > 暂停态 > 有曲目择优返回。"""
    global _last_mpris_bus
    if not _linux_dbus.is_available():
        return None
    names_reply = _linux_dbus.call(
        "session",
        "org.freedesktop.DBus",
        "/org/freedesktop/DBus",
        "org.freedesktop.DBus",
        "ListNames",
        timeout=1.5,
    )
    if not names_reply or not isinstance(names_reply[0], list):
        return None

    bus_names = [
        name for name in names_reply[0] if isinstance(name, str) and name.startswith(_MPRIS_PREFIX)
    ]
    if not bus_names:
        return None

    candidates: list[tuple[tuple[int, int, str], dict[str, Any]]] = []
    for bus_name in bus_names:
        props_reply = _linux_dbus.call(
            "session",
            bus_name,
            _MPRIS_PATH,
            "org.freedesktop.DBus.Properties",
            "GetAll",
            signature="s",
            body=[_MPRIS_PLAYER_IFACE],
            timeout=1.0,
        )
        if not props_reply:
            continue
        props = _linux_dbus.unwrap(props_reply[0])
        if not isinstance(props, dict):
            continue

        status = str(props.get("PlaybackStatus") or "").strip().lower()
        metadata = props.get("Metadata")
        if not isinstance(metadata, dict):
            metadata = {}
        track = str(metadata.get("xesam:title") or "").strip()
        artist = _extract_artist(metadata)
        art_url = str(metadata.get("mpris:artUrl") or "").strip()

        if status == "stopped" and not track:
            continue

        if status == "playing" and track:
            rank = 0
        elif status == "playing":
            rank = 1
        elif status == "paused" and track:
            rank = 2
        elif status == "paused":
            rank = 3
        elif track:
            rank = 4
        else:
            continue

        identity = _linux_dbus.get_property(
            "session", bus_name, _MPRIS_PATH, _MPRIS_IFACE, "Identity", timeout=0.8
        )
        app = str(identity).strip() if isinstance(identity, str) and identity.strip() else (
            bus_name[len(_MPRIS_PREFIX) :].split(".", 1)[0]
        )

        sticky = 0 if bus_name == _last_mpris_bus else 1
        candidates.append(
            (
                (rank, sticky, bus_name),
                {
                    "bus_name": bus_name,
                    "playing": status == "playing",
                    "track": track,
                    "artist": artist,
                    "app": app,
                    "art_url": art_url,
                },
            )
        )

    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    chosen = candidates[0][1]
    _last_mpris_bus = chosen["bus_name"]
    return chosen


def _mpris_media_info_sync() -> dict[str, Any] | None:
    if not _linux_dbus.is_available():
        return None
    player = _mpris_select_player()
    if player is None:
        return dict(_EMPTY_STATE)
    return {
        "playing": bool(player["playing"]),
        "track": player["track"],
        "artist": player["artist"],
        "app": player["app"],
        "thumbnail": _thumbnail_from_art_url(player["art_url"]),
    }


def _mpris_cmd_sync(key: str) -> bool | None:
    if not _linux_dbus.is_available():
        return None
    player = _mpris_select_player()
    if player is None:
        return False
    method = _MPRIS_CMD_METHODS[key]
    reply = _linux_dbus.call(
        "session",
        player["bus_name"],
        _MPRIS_PATH,
        _MPRIS_PLAYER_IFACE,
        method,
        timeout=1.5,
    )
    return reply is not None


async def _linux_playerctl(args: list[str]) -> tuple[int, str] | None:
    """短超时执行 playerctl；Linux 子进程单独建会话，不向它传 Windows 参数。"""
    env = os.environ.copy()
    # playerctl 依赖 GLib g_print：LC_ALL=C 会把中文/日文/Emoji 转码损坏，
    # 仅固定 LC_MESSAGES=C 并保留 UTF-8 字符集（缺失时兜底 C.UTF-8）。
    current_ctype = env.get("LC_ALL") or env.get("LC_CTYPE") or env.get("LANG") or ""
    env.pop("LC_ALL", None)
    if "utf-8" in current_ctype.lower() or "utf8" in current_ctype.lower():
        env["LC_CTYPE"] = current_ctype
    else:
        env["LC_CTYPE"] = "C.UTF-8"
    env["LC_MESSAGES"] = "C"
    try:
        proc = await asyncio.create_subprocess_exec(
            "playerctl",
            *args,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=True,
            env=env,
        )
    except OSError as exc:
        logger.debug("启动 playerctl 失败: %s", exc)
        return None
    try:
        stdout, _stderr = await asyncio.wait_for(
            proc.communicate(), timeout=_PLAYERCTL_TIMEOUT
        )
    except asyncio.TimeoutError:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
        try:
            await asyncio.wait_for(proc.wait(), timeout=0.5)
        except (asyncio.TimeoutError, ProcessLookupError):
            pass
        logger.debug("playerctl 执行超时")
        return None
    except Exception as exc:
        logger.debug("playerctl 执行失败: %s", exc)
        return None
    return proc.returncode if proc.returncode is not None else 1, stdout.decode(
        "utf-8", errors="replace"
    )


async def _linux_media_info() -> dict[str, Any]:
    if _linux_dbus.is_available():
        info = await asyncio.to_thread(_mpris_media_info_sync)
        if info is not None:
            return info
    if shutil.which("playerctl") is None:
        return dict(_EMPTY_STATE)
    result = await _linux_playerctl(
        [
            "metadata",
            "--format",
            f"{{{{title}}}}{_META_SEP}{{{{artist}}}}{_META_SEP}{{{{playerName}}}}{_META_SEP}{{{{status}}}}",
        ]
    )
    if result is None or result[0] != 0:
        return dict(_EMPTY_STATE)
    raw = result[1].rstrip("\r\n")
    fields = raw.split(_META_SEP)
    if len(fields) < 4:
        return dict(_EMPTY_STATE)
    return {
        "playing": fields[3].strip().lower() == "playing",
        "track": fields[0].strip(),
        "artist": fields[1].strip(),
        "app": fields[2].strip(),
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
    if not _IS_WINDOWS:
        return await _linux_media_info()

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
    """执行媒体控制，返回是否成功。"""
    key = str(cmd or "").lower()
    if key not in _CMD_METHODS:
        raise ValueError(f"未知媒体指令: {cmd!r}")

    if not _IS_WINDOWS:
        if _linux_dbus.is_available():
            ok = await asyncio.to_thread(_mpris_cmd_sync, key)
            if ok is not None:
                if ok:
                    await asyncio.sleep(_SETTLE_SECONDS)
                return bool(ok)
        if shutil.which("playerctl") is None:
            return False
        result = await _linux_playerctl([_LINUX_CMD_METHODS[key]])
        return bool(result is not None and result[0] == 0)

    method_name = _CMD_METHODS[key]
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

    _send_media_key(_VK_MEDIA_KEYS[key])
    return True


async def media_play_pause(value: Any = None) -> bool:
    """orderlist `_handler` 入口。"""
    return await media_cmd("play_pause")
