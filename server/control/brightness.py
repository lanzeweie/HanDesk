"""主显示器亮度控制（screen-brightness-control）。

只锁定主屏 `display=0`：遍历未知辅屏在 DDC/CI 未开启的外接显示器上会直接
抛异常，而守护进程不能因为一块屏不配合就中断（见 ARCHITECTURE.md §5.8）。

台式机外接屏若未开启 DDC/CI，读取会失败，此时 `is_supported()` 为 False，
上层把 brightness 从 HW_STATE_SYNC 里省掉，手机端不渲染亮度滑块。
"""

from __future__ import annotations

import logging
import threading

logger = logging.getLogger(__name__)

PRIMARY_DISPLAY = 0
_lock = threading.RLock()

try:
    import screen_brightness_control as sbc

    _SBC_AVAILABLE = True
except ImportError:  # pragma: no cover - 依赖缺失时优雅降级
    sbc = None
    _SBC_AVAILABLE = False
    logger.warning("screen-brightness-control 未安装，亮度控制不可用")

_supported: bool | None = None


def _clamp(percent) -> int:
    return max(0, min(100, int(round(float(percent)))))


def _read_raw() -> int | None:
    values = sbc.get_brightness(display=PRIMARY_DISPLAY)
    if isinstance(values, list):
        for value in values:
            if value is not None:
                return int(value)
        return None
    return None if values is None else int(values)


def is_supported() -> bool:
    """主屏能否软调亮度；结果缓存，探测失败不反复打扰驱动。"""
    global _supported
    if _supported is not None:
        return _supported
    if not _SBC_AVAILABLE:
        _supported = False
        return False
    with _lock:
        try:
            _supported = _read_raw() is not None
        except Exception as exc:
            logger.info("主显示器不支持软件调亮度: %s", exc)
            _supported = False
    return bool(_supported)


def get_brightness() -> int:
    """主屏当前亮度（0-100）。不支持时抛 RuntimeError。"""
    if not _SBC_AVAILABLE:
        raise RuntimeError("亮度控制组件未安装")
    with _lock:
        try:
            value = _read_raw()
        except Exception as exc:
            raise RuntimeError(f"读取亮度失败：{exc}") from exc
    if value is None:
        raise RuntimeError("主显示器不支持软调亮度，请开启显示器硬件 DDC/CI")
    return _clamp(value)


def set_brightness(percent, value=None) -> int:
    """设置主屏亮度并返回生效值。`value` 供 action 分发器使用。"""
    target = percent if value is None else value
    if not _SBC_AVAILABLE:
        raise RuntimeError("亮度控制组件未安装")
    try:
        level = _clamp(target)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"亮度取值非法: {target!r}") from exc

    with _lock:
        try:
            sbc.set_brightness(level, display=PRIMARY_DISPLAY, no_return=False)
            current = _read_raw()
        except Exception as exc:
            raise RuntimeError(
                f"设置亮度失败：{exc}；主显示器可能未开启 DDC/CI"
            ) from exc
    return _clamp(level if current is None else current)


def snapshot() -> dict:
    """HW_STATE_SYNC 用：不支持亮度时返回空字典，前端据此隐藏滑块。"""
    if not is_supported():
        return {}
    try:
        return {"brightness": get_brightness()}
    except RuntimeError:
        return {}
