"""CPU 占用与内存占用。

只用 psutil——它已经在服务端依赖里（网卡/MAC 探测用的是同一个包），跨平台
三端同一份代码，打包体积增量为 0。
"""

from __future__ import annotations

import logging

import psutil

logger = logging.getLogger(__name__)

# psutil 的 cpu_percent 是「相对上一次调用」的差值：没有参照区间时首次调用
# 恒返回 0.0。模块导入时先空跑一次把计数器推起来，服务真正采样时才有意义。
psutil.cpu_percent(interval=None)


def cpu_percent() -> float | None:
    """CPU 占用百分比。读不到返回 None。"""
    try:
        return float(psutil.cpu_percent(interval=None))
    except Exception as exc:
        logger.debug("读取 CPU 占用失败: %s", exc)
        return None


def memory_percent() -> float | None:
    """内存占用百分比。读不到返回 None。"""
    try:
        return float(psutil.virtual_memory().percent)
    except Exception as exc:
        logger.debug("读取内存占用失败: %s", exc)
        return None
