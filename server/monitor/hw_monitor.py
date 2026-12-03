"""硬件状态轮询：音量 / 静音 / 亮度 / 媒体信息变化 → 主动推送。

每 5 秒采样一次，只有真变化才推送（ARCHITECTURE.md §5.3）。这样用户在键盘上
拧音量滚轮、按媒体键时，沙发上的手机滑块和歌曲信息会自己跟着动。

媒体信息用 5 秒轮询而不是 SMTC 事件订阅：WinRT 的事件回调落在非 asyncio
线程上，为了一个 5 秒粒度的展示去搭一套跨线程事件桥不划算。

遥测（CPU / 内存 / GPU / 温度）单独 2 秒一轮：5 秒对状态条太钝，而它读的是
几毫秒就完事的系统计数器，频率高一点不心疼。
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import telemetry
from control import brightness, media, volume

logger = logging.getLogger(__name__)

POLL_INTERVAL_SECONDS = 5.0
TELEMETRY_INTERVAL_SECONDS = 2.0

# 遥测的变化阈值：占用差这么多才推，温度差这么多才推。
# 2 秒一轮若每次都推，手机上就是一条不断跳动的无用流量。
TELEMETRY_USAGE_DELTA = 1.0
TELEMETRY_TEMP_DELTA = 2.0

_task: asyncio.Task | None = None
_telemetry_task: asyncio.Task | None = None
_last_hw: dict[str, Any] = {}
_last_media: dict[str, Any] = {}
_last_telemetry: dict[str, Any] = {}


def _phone_online() -> bool:
    """有没有手机在线。

    延迟 import：ws_handler 依赖 control.*，模块级 import 会成环。拿不到就当没有，
    宁可漏一轮亮度推送，也不要因为一个 import 失败把整轮采样打断。
    """
    try:
        from ws_handler import online_device_ids

        return bool(online_device_ids())
    except Exception:
        return False


def _safe_hw_state(include_brightness: bool = True) -> dict[str, Any]:
    state: dict[str, Any] = {}
    try:
        state.update(volume.snapshot())
    except Exception as exc:
        logger.debug("采样音量失败: %s", exc)
    if include_brightness:
        # 亮度走 DDC/CI，一次读取实测约 130ms；没有手机在看时这 130ms 纯属白花。
        state.update(brightness.snapshot())
    return state


def _differs(new_state: dict, old_state: dict) -> bool:
    for key, value in new_state.items():
        if old_state.get(key) != value:
            return True
    return False


def _telemetry_changed(new_state: dict, old_state: dict) -> bool:
    """遥测要按阈值比，不是按等值比。

    占用差 1% 以内、温度差 2°C 以内都当作没变——否则每 2 秒一条推送，
    数字在手机上跳来跳去，看着像坏了。
    """
    for key in ("cpu", "mem", "gpu"):
        new_value = new_state.get(key)
        old_value = old_state.get(key)
        if new_value is None and old_value is None:
            continue
        if new_value is None or old_value is None:
            return True
        if abs(float(new_value) - float(old_value)) >= TELEMETRY_USAGE_DELTA:
            return True
    for key in ("gpu_temp", "cpu_temp"):
        new_value = new_state.get(key)
        old_value = old_state.get(key)
        if new_value is None and old_value is None:
            continue
        if new_value is None or old_value is None:
            return True
        if abs(int(new_value) - int(old_value)) >= TELEMETRY_TEMP_DELTA:
            return True
    return False


async def _poll_telemetry_once() -> None:
    from ws_handler import push_event

    global _last_telemetry

    state = await asyncio.to_thread(telemetry.snapshot)
    if not _telemetry_changed(state, _last_telemetry):
        return
    _last_telemetry = dict(state)
    push_event("TELEMETRY_UPDATED", state)


async def _poll_once() -> None:
    from ws_handler import push_event

    global _last_hw, _last_media

    hw_state = await asyncio.to_thread(_safe_hw_state, _phone_online())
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
    _last_hw = await asyncio.to_thread(_safe_hw_state, _phone_online())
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


async def run_telemetry_forever(interval: float = TELEMETRY_INTERVAL_SECONDS) -> None:
    """遥测单独一轮：节律比硬件状态快，也不该被硬件轮询的异常带偏。"""
    logger.info("遥测轮询已启动（%ss）", interval)
    while True:
        try:
            await asyncio.sleep(interval)
            await _poll_telemetry_once()
        except asyncio.CancelledError:
            logger.info("遥测轮询已停止")
            raise
        except Exception:
            logger.exception("遥测轮询异常，继续下一轮")


def start(
    loop: asyncio.AbstractEventLoop,
    interval: float = POLL_INTERVAL_SECONDS,
    telemetry_interval: float = TELEMETRY_INTERVAL_SECONDS,
) -> None:
    """在已运行的事件循环里起轮询任务（由 main.py 的 lifespan 调用）。"""
    global _task, _telemetry_task
    if _task is None or _task.done():
        _task = loop.create_task(run_forever(interval), name="handeck-hw-monitor")
    if _telemetry_task is None or _telemetry_task.done():
        _telemetry_task = loop.create_task(
            run_telemetry_forever(telemetry_interval), name="handeck-telemetry-monitor"
        )


def stop() -> None:
    global _task, _telemetry_task
    if _task is not None and not _task.done():
        _task.cancel()
    _task = None
    if _telemetry_task is not None and not _telemetry_task.done():
        _telemetry_task.cancel()
    _telemetry_task = None
