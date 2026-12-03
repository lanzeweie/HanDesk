"""GPU 占用与温度：ctypes 直调 NVIDIA NVML。

不引 pynvml——它还得管 DLL 搜索路径、版本兼容和结构体布局；ctypes 直调可控，
而且不增加任何依赖（NVML 是驱动自带的 DLL，不进安装包）。

平台：
  Windows → nvml.dll（驱动装在 System32，或 Program Files\\NVIDIA Corporation\\NVSMI）
  Linux   → libnvidia-ml.so.1
  macOS   → 没有 NVML，整块返回 None

没有 NVIDIA 显卡、或驱动没装、或函数缺失——全部安静返回 None，绝不抛到上层。

多卡怎么取：状态条只有一栏 GPU，要回答的是「这台电脑现在忙不忙」，所以取
**当前占用最高的那张卡**。不按 0 号取——NVML 的设备顺序是 PCI 枚举顺序，
0 号未必是主卡（笔记本核显 + 独显时 0 号常常是核显）。
"""

from __future__ import annotations

import ctypes
import logging
import sys

logger = logging.getLogger(__name__)

# NVML_TEMPERATURE_GPU
_TEMPERATURE_GPU = 0

# 枚举设备数上限，防止驱动返回异常值把内存吃穿。
_MAX_DEVICES = 16

_WINDOWS_FALLBACK_PATHS = (
    r"C:\Program Files\NVIDIA Corporation\NVSMI\nvml.dll",
    r"C:\Windows\System32\nvml.dll",
)


class _Utilization(ctypes.Structure):
    """nvmlUtilization_t：gpu 与 memory 两个百分比。"""

    _fields_ = [
        ("gpu", ctypes.c_uint),
        ("memory", ctypes.c_uint),
    ]


class _Nvml:
    """NVML 的最小封装。加载不到就整个不要。"""

    def __init__(self, dll: ctypes.CDLL):
        self.dll = dll
        self._handles: list[ctypes.c_void_p] = []
        self._ok = self._bind()

    def _bind(self) -> bool:
        """绑定需要的函数。老驱动缺某个函数就整个弃用，不做半残状态。"""
        try:
            dll = self.dll
            dll.nvmlInit.argtypes = []
            dll.nvmlInit.restype = ctypes.c_int
            dll.nvmlShutdown.argtypes = []
            dll.nvmlShutdown.restype = ctypes.c_int
            dll.nvmlDeviceGetCount_v2.argtypes = [ctypes.POINTER(ctypes.c_uint)]
            dll.nvmlDeviceGetCount_v2.restype = ctypes.c_int
            dll.nvmlDeviceGetHandleByIndex_v2.argtypes = [
                ctypes.c_uint,
                ctypes.POINTER(ctypes.c_void_p),
            ]
            dll.nvmlDeviceGetHandleByIndex_v2.restype = ctypes.c_int
            dll.nvmlDeviceGetUtilizationRates.argtypes = [
                ctypes.c_void_p,
                ctypes.POINTER(_Utilization),
            ]
            dll.nvmlDeviceGetUtilizationRates.restype = ctypes.c_int
            dll.nvmlDeviceGetTemperature.argtypes = [
                ctypes.c_void_p,
                ctypes.c_int,
                ctypes.POINTER(ctypes.c_uint),
            ]
            dll.nvmlDeviceGetTemperature.restype = ctypes.c_int
        except AttributeError as exc:
            logger.debug("NVML 函数不全，放弃 GPU 遥测: %s", exc)
            return False
        return True

    def _ensure_handles(self) -> bool:
        """初始化 NVML 并枚举全部设备。句柄只取一次，之后复用。"""
        if self._handles:
            return True
        try:
            if self.dll.nvmlInit() != 0:
                return False
            count = ctypes.c_uint(0)
            if self.dll.nvmlDeviceGetCount_v2(ctypes.byref(count)) != 0:
                self.dll.nvmlShutdown()
                return False
            total = min(count.value, _MAX_DEVICES)
            for index in range(total):
                handle = ctypes.c_void_p()
                if self.dll.nvmlDeviceGetHandleByIndex_v2(index, ctypes.byref(handle)) == 0:
                    self._handles.append(handle)
            return bool(self._handles)
        except Exception as exc:
            logger.debug("枚举 NVML 设备失败: %s", exc)
            return False

    def _read_device(self, handle) -> tuple[float | None, int | None]:
        """读单张卡的 (占用, 温度)。"""
        usage = _Utilization()
        utilization = None
        if self.dll.nvmlDeviceGetUtilizationRates(handle, ctypes.byref(usage)) == 0:
            utilization = float(usage.gpu)

        temperature = None
        value = ctypes.c_uint(0)
        if (
            self.dll.nvmlDeviceGetTemperature(handle, _TEMPERATURE_GPU, ctypes.byref(value))
            == 0
        ):
            temperature = int(value.value)

        return utilization, temperature

    def read(self) -> tuple[float | None, int | None]:
        """返回 (占用百分比, 温度摄氏度)。

        多卡时取占用最高的那张：状态条要回答的是「这台电脑现在忙不忙」，
        不是「0 号卡忙不忙」。温度跟着占用最高的那张卡走，保持两数同源。
        """
        if not self._ok:
            return None, None
        try:
            if not self._ensure_handles():
                return None, None

            best_usage: float | None = None
            best_temp: int | None = None
            for handle in self._handles:
                utilization, temperature = self._read_device(handle)
                if utilization is None:
                    continue
                if best_usage is None or utilization > best_usage:
                    best_usage = utilization
                    best_temp = temperature

            return best_usage, best_temp
        except Exception as exc:
            logger.debug("读取 NVML 状态失败: %s", exc)
            return None, None


def _load() -> _Nvml | None:
    """按平台加载 NVML。加载不到就返回 None，不报错。"""
    try:
        if sys.platform == "win32":
            try:
                dll = ctypes.WinDLL("nvml.dll")
            except OSError:
                dll = None
                for path in _WINDOWS_FALLBACK_PATHS:
                    try:
                        dll = ctypes.WinDLL(path)
                        break
                    except OSError:
                        continue
                if dll is None:
                    return None
        elif sys.platform.startswith("linux"):
            try:
                dll = ctypes.CDLL("libnvidia-ml.so.1")
            except OSError:
                return None
        else:
            # macOS 没有 NVML
            return None
    except Exception as exc:
        logger.debug("加载 NVML 失败: %s", exc)
        return None

    nvml = _Nvml(dll)
    return nvml if nvml._ok else None


_nvml: _Nvml | None = None
_loaded = False


def _instance() -> _Nvml | None:
    global _nvml, _loaded
    if not _loaded:
        _nvml = _load()
        _loaded = True
        if _nvml is None:
            logger.info("未检测到 NVIDIA 显卡或 NVML，GPU 遥测不显示")
    return _nvml


def read() -> tuple[float | None, int | None]:
    """返回 (GPU 占用百分比, GPU 温度摄氏度)。"""
    nvml = _instance()
    if nvml is None:
        return None, None
    return nvml.read()
