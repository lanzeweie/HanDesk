"""遥测：CPU / 内存 / GPU / 温度。

手机状态条那一条。数据只走内存推送，不落盘、不进历史记录。

跨平台设计：CPU 与内存三端同一份代码（psutil），平台差异只存在于 _gpu.py
内部——将来支持别的系统，只改那一个文件。
"""

from __future__ import annotations

import logging

from telemetry import _cpu_mem, _gpu, _temp

logger = logging.getLogger(__name__)

# 快照字段：缺失一律 None，前端据此决定显示什么。
#   cpu      CPU 占用百分比
#   mem      内存占用百分比
#   gpu      GPU 占用百分比
#   gpu_temp GPU 温度（摄氏度）
#   cpu_temp CPU 温度（摄氏度）；Windows 上恒为 None


def snapshot() -> dict:
    """当前遥测快照。任何一项读不到都是 None，绝不抛异常。"""
    data: dict = {
        "cpu": None,
        "mem": None,
        "gpu": None,
        "gpu_temp": None,
        "cpu_temp": None,
    }
    try:
        data["cpu"] = _cpu_mem.cpu_percent()
        data["mem"] = _cpu_mem.memory_percent()
    except Exception as exc:
        logger.debug("采样 CPU/内存失败: %s", exc)
    try:
        gpu_usage, gpu_temp = _gpu.read()
        data["gpu"] = gpu_usage
        data["gpu_temp"] = gpu_temp
    except Exception as exc:
        logger.debug("采样 GPU 失败: %s", exc)
    try:
        data["cpu_temp"] = _temp.cpu_temp()
    except Exception as exc:
        logger.debug("采样 CPU 温度失败: %s", exc)
    return data
