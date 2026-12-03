"""CPU 温度。

Windows 上拿不到：免提权没有通用接口，要塞 LibreHardwareMonitor 的 DLL 或
要求用户先装 HWiNFO，两者都跟「零额外依赖」冲突。所以 Windows 恒为 None，
状态条上那一格直接不显示。

Linux / macOS 上 psutil 提供 sensors_temperatures()，直接读。

「有没有这个 API」在导入时判定一次就够：Windows 版 psutil 压根没这个属性，
没必要每 2 秒再查一次。
"""

from __future__ import annotations

import logging

import psutil

logger = logging.getLogger(__name__)

# 导入时定一次。Windows 版 psutil 没有 sensors_temperatures（AttributeError）。
_sensors_temperatures = getattr(psutil, "sensors_temperatures", None)

# 优先认这些名字的传感器条目；认不出就取第一个有当前值的。
_PREFERRED_KEYS = ("coretemp", "cpu", "k10temp", "tctl", "zenpower")


def cpu_temp() -> int | None:
    """CPU 温度（摄氏度）。读不到返回 None。"""
    if _sensors_temperatures is None:
        # Windows：没有可用接口，直接放弃。
        return None
    try:
        entries = _sensors_temperatures()
    except Exception as exc:
        logger.debug("读取 CPU 温度失败: %s", exc)
        return None

    if not entries:
        return None

    for key in _PREFERRED_KEYS:
        for entry in entries.get(key, []) or []:
            current = getattr(entry, "current", None)
            if current:
                return int(round(float(current)))
    for group in entries.values():
        for entry in group or []:
            current = getattr(entry, "current", None)
            if current:
                return int(round(float(current)))
    return None
