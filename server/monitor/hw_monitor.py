"""硬件状态轮询：音量 / 静音 / 亮度 / 媒体信息变化 → 主动推送。

每 5 秒采样一次，只有真变化才推送（ARCHITECTURE.md §5.3）。这样用户在键盘上
拧音量滚轮、按媒体键时，沙发上的手机滑块和歌曲信息会自己跟着动。

媒体信息用 5 秒轮询而不是 SMTC 事件订阅：WinRT 的事件回调落在非 asyncio
线程上，为了一个 5 秒粒度的展示去搭一套跨线程事件桥不划算。
"""

from __future__ import annotations

import asyncio
import logging
import threading
from typing import Any

from control import brightness, media, volume

logger = logging.getLogger(__name__)

POLL_INTERVAL_SECONDS = 5.0

_task: asyncio.Task | None = None
_last_hw: dict[str, Any] = {}
_last_media: dict[str, Any] = {}
_stop_event: threading.Event | None = None


def _safe_hw_state() -> dict[str, Any]:
    state: dict[str, Any] = {}
    try:
        state.update(volume.snapshot())
    except Exception as exc:
        logger.debug("采样音量失败: %s", exc)
    state.update(brightness.snapshot())
    return state


def _differs(new_state: dict, old_state: dict) -> bool:
    for key, value in new_state.items():
        if old_state.get(key) != value:
            return True
    return False


async def _poll_once() -> None:
    from ws_handler import push_event

    global _last_hw, _last_media

    hw_state = await asyncio.to_thread(_safe_hw_state)
    if hw_state and _differs(hw_state, _last_hw):
        _last_hw = dict(hw_state)
        push_event("SERVER_PUSH", {"type": "HW_STATE_SYNC", "data": hw_state})

    try:
        media_state = await media.get_media_info()
    except Exception as exc:
        logger.debug("采样媒体信息失败: %s", exc)
        media_state = None
    if media_state and media_state != _last_media:
        _last_media = dict(media_state)
        push_event("MEDIA_UPDATED", media_state)


async def run_forever(interval: float = POLL_INTERVAL_SECONDS) -> None:
    global _last_hw, _last_media
    # 启动即采一次基线，避免首轮把「开机时的状态」当成变化推爆客户端。
    _last_hw = await asyncio.to_thread(_safe_hw_state)
    try:
        _last_media = await media.get_media_info()
    except Exception:
        _last_media = {}

    logger.info("硬件状态轮询已启动（%ss）", interval)
    while True:
        try:
            await asyncio.sleep(interval)
            await _poll_once()
        except asyncio.CancelledError:
            logger.info("硬件状态轮询已停止")
            raise
        except Exception:
            logger.exception("硬件状态轮询异常，继续下一轮")


def start(loop: asyncio.AbstractEventLoop, interval: float = POLL_INTERVAL_SECONDS) -> None:
    """在已运行的事件循环里起轮询任务（由 main.py 的 lifespan 调用）。"""
    global _task
    if _task is not None and not _task.done():
        return
    _task = loop.create_task(run_forever(interval), name="handeck-hw-monitor")


def stop() -> None:
    global _task
    if _task is not None and not _task.done():
        _task.cancel()
    _task = None


def refresh_baseline() -> None:
    """设置页改过状态后重置基线，避免下一次轮询误报。"""
    global _last_hw
    _last_hw = _safe_hw_state()
