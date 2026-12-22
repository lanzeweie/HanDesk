"""GPU 占用：ctypes 直调 Windows 性能计数器（PDH）。

为什么不用 NVML：
  `nvml.dll` 从驱动包（DriverStore）加载，镜像 23 MB，`nvmlInit` 之后常驻约
  20 MB 私有内存——只为了每 2 秒读一个百分比。Windows 10 1803+ 自带
  `\\GPU Engine(*)\\Utilization Percentage` 计数器，底层数据与任务管理器同源，
  A 卡 / N 卡 / 核显通用，而 `pdh.dll` 只有几百 KB。

温度为什么恒为 None：
  GPU 温度只有厂商驱动接口能给（NVML / ADLX）。为了一个温度数字在常驻进程里
  拖一个 23 MB 的驱动 DLL 是本末倒置。前端对 `gpu_temp=None` 的处理是「藏掉那
  一格」（HanDeck-client/src/js/ui-telemetry.js 的 renderTemp），不是报错；
  状态条本来就按「读不到就不显示」设计的。

聚合口径：
  同一个引擎会被多个进程分时占用，所以先把同一 (luid, phys, eng) 上所有 pid 的
  百分比相加；再对所有引擎取**最大值**。
  取 max 而不取 sum：3D / Copy / VideoDecode 是并行工作的，相加会算出 180%
  这种没有意义的数字。状态条要回答的是「这张卡现在忙不忙」。

没有显卡、计数器缺失、或不是 Windows——全部安静返回 None，绝不抛到上层。
Linux 首版固定返回空值，不引入 NVIDIA / AMD 专用 SDK。
"""

from __future__ import annotations

import ctypes
import logging
import re
import sys
import threading
import time

_IS_WINDOWS = sys.platform == "win32"
if _IS_WINDOWS:
    import ctypes.wintypes as wt

logger = logging.getLogger(__name__)

_COUNTER_PATH = r"\GPU Engine(*)\Utilization Percentage"

_PDH_FMT_DOUBLE = 0x00000200
_PDH_MORE_DATA = 0x800007D2
# PDH_CSTATUS_VALID_DATA / PDH_CSTATUS_NEW_DATA：只有这两个状态下的值可信。
_PDH_STATUS_VALID = (0x00000000, 0x00000001)

# 两次采样间隔太短时，速率计数器算出的是噪声（甚至 0）。2 秒一轮的调用方
# 不会撞上，这里只防冷启动第一轮。
_MIN_SAMPLE_SECONDS = 0.5

# pid_1234_luid_0x00000000_0x0000d6c8_phys_0_eng_3_engtype_3d
_INSTANCE_RE = re.compile(
    r"^pid_\d+_luid_(0x[0-9a-f]+)_(0x[0-9a-f]+)_phys_(\d+)_eng_(\d+)_engtype_(\w+)$",
    re.IGNORECASE,
)


if _IS_WINDOWS:
    class _CounterValue(ctypes.Structure):
        """PDH_FMT_COUNTERVALUE。"""

        _fields_ = [
            ("status", wt.DWORD),
            ("value", ctypes.c_double),
        ]


    class _CounterValueItem(ctypes.Structure):
        """PDH_FMT_COUNTERVALUE_ITEM_W：实例名 + 值。"""

        _fields_ = [
            ("name", wt.LPWSTR),
            ("value", _CounterValue),
        ]


    class _PdhReader:
        """一个常开的查询：打开一次，之后每轮只 collect + 读数组。"""

        def __init__(self, pdh):
            self._pdh = pdh
            self._query = ctypes.c_void_p()
            self._counter = ctypes.c_void_p()
            self._last_usage: float | None = None
            self._last_collect = 0.0
            self._ok = self._open()

        @property
        def usable(self) -> bool:
            return self._ok

        def _open(self) -> bool:
            try:
                if self._pdh.PdhOpenQueryW(None, 0, ctypes.byref(self._query)) != 0:
                    return False
                if (
                    self._pdh.PdhAddEnglishCounterW(
                        self._query, _COUNTER_PATH, 0, ctypes.byref(self._counter)
                    )
                    != 0
                ):
                    return False
            except Exception as exc:  # pragma: no cover - 系统接口异常时兜底
                logger.debug("打开 GPU 计数器失败: %s", exc)
                return False

            # 速率计数器的第一次 collect 只是建基线，还读不出值。
            self._collect()
            return True

        def _collect(self) -> None:
            try:
                self._pdh.PdhCollectQueryData(self._query)
                self._last_collect = time.monotonic()
            except Exception:
                pass

        def read(self) -> float | None:
            if not self._ok:
                return None
            with _LOCK:
                if time.monotonic() - self._last_collect < _MIN_SAMPLE_SECONDS:
                    return self._last_usage

                try:
                    if self._pdh.PdhCollectQueryData(self._query) != 0:
                        return self._last_usage
                    self._last_collect = time.monotonic()

                    # 实例数随时在变（每个进程每个引擎一条），缓冲区不够就重来，
                    # 三次拿不到就放弃这一轮，不至于把整条状态条拖死。
                    for _ in range(3):
                        size = wt.DWORD(0)
                        count = wt.DWORD(0)
                        status = self._pdh.PdhGetFormattedCounterArrayW(
                            self._counter,
                            _PDH_FMT_DOUBLE,
                            ctypes.byref(size),
                            ctypes.byref(count),
                            None,
                        )
                        if status not in (_PDH_MORE_DATA, 0) or not size.value:
                            break
                        buffer = ctypes.create_string_buffer(size.value)
                        status = self._pdh.PdhGetFormattedCounterArrayW(
                            self._counter,
                            _PDH_FMT_DOUBLE,
                            ctypes.byref(size),
                            ctypes.byref(count),
                            buffer,
                        )
                        if status == 0:
                            usage = self._aggregate(buffer, count.value)
                            if usage is not None:
                                self._last_usage = usage
                            return self._last_usage
                except Exception as exc:
                    logger.debug("读取 GPU 计数器失败: %s", exc)
                return self._last_usage

        @staticmethod
        def _aggregate(buffer, count: int) -> float | None:
            items = ctypes.cast(buffer, ctypes.POINTER(_CounterValueItem))
            engines: dict[tuple[str, str, str, str], float] = {}
            for index in range(count):
                item = items[index]
                if item.value.status not in _PDH_STATUS_VALID:
                    continue
                match = _INSTANCE_RE.match(item.name or "")
                if match is None:
                    continue
                key = (match.group(1), match.group(2), match.group(3), match.group(4))
                engines[key] = engines.get(key, 0.0) + item.value.value
            if not engines:
                return None
            return min(100.0, max(engines.values()))


def _load() -> _PdhReader | None:
    """加载 pdh.dll 并打开查询。拿不到就返回 None，不报错。"""
    if not _IS_WINDOWS:
        return None
    try:
        pdh = ctypes.WinDLL("pdh.dll")
    except OSError as exc:
        logger.debug("加载 pdh.dll 失败: %s", exc)
        return None

    # 签名钉死：HQUERY / HCOUNTER 在 64 位下是指针，让 ctypes 用默认 c_int
    # 会截断句柄，调用必然失败。
    pdh.PdhOpenQueryW.argtypes = [
        wt.LPCWSTR,
        ctypes.c_size_t,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    pdh.PdhOpenQueryW.restype = ctypes.c_ulong
    pdh.PdhAddEnglishCounterW.argtypes = [
        ctypes.c_void_p,
        wt.LPCWSTR,
        ctypes.c_size_t,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    pdh.PdhAddEnglishCounterW.restype = ctypes.c_ulong
    pdh.PdhCollectQueryData.argtypes = [ctypes.c_void_p]
    pdh.PdhCollectQueryData.restype = ctypes.c_ulong
    pdh.PdhGetFormattedCounterArrayW.argtypes = [
        ctypes.c_void_p,
        wt.DWORD,
        ctypes.POINTER(wt.DWORD),
        ctypes.POINTER(wt.DWORD),
        ctypes.c_void_p,
    ]
    pdh.PdhGetFormattedCounterArrayW.restype = ctypes.c_ulong

    try:
        reader = _PdhReader(pdh)
    except Exception as exc:  # pragma: no cover - 系统接口异常时兜底
        logger.debug("初始化 GPU 计数器失败: %s", exc)
        return None
    return reader if reader.usable else None


_LOCK = threading.Lock()
_reader: _PdhReader | None = None
_loaded = False


def _instance() -> _PdhReader | None:
    global _reader, _loaded
    if not _loaded:
        with _LOCK:
            if not _loaded:
                _reader = _load()
                _loaded = True
                if _reader is None:
                    logger.info("未检测到可用的 GPU 计数器，状态条不显示 GPU")
    return _reader


def read() -> tuple[float | None, int | None]:
    """返回 (GPU 占用百分比, GPU 温度)。

    温度恒为 None：要温度就得把 23 MB 的厂商驱动 DLL 拉进常驻进程，
    不划算（详见模块头）。前端对 None 的处理是藏掉那一格。
    """
    if not _IS_WINDOWS:
        return None, None
    reader = _instance()
    if reader is None:
        return None, None
    return reader.read(), None
