"""主显示器亮度控制。

Windows 保留 screen-brightness-control 的主屏 DDC/CI 实现；Linux 优先走原生
D-Bus / sysfs（GNOME Mutter DisplayConfig → GNOME SettingsDaemon → KDE
PowerManagement → systemd-logind + /sys/class/backlight），再按
`brightnessctl` → `ddcutil`（外接屏 DDC/CI）兜底。写入后触发桌面原生 OSD。
没有可用设备、权限不足或命令超时都安全降级，`snapshot()` 返回空字典，
手机端继续隐藏亮度滑块。
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time

from control import _linux_dbus

logger = logging.getLogger(__name__)

_IS_WINDOWS = sys.platform == "win32"
_COMMAND_TIMEOUT = 2.5
_DDCUTIL_DISPLAY_TTL = 60.0
_DDCUTIL_UNAVAILABLE_BACKOFF = 30.0

PRIMARY_DISPLAY = 0
_lock = threading.RLock()

if _IS_WINDOWS:
    try:
        import screen_brightness_control as sbc

        _SBC_AVAILABLE = True
    except ImportError:  # pragma: no cover - 依赖缺失时优雅降级
        sbc = None
        _SBC_AVAILABLE = False
        logger.warning("screen-brightness-control 未安装，亮度控制不可用")
else:
    sbc = None
    _SBC_AVAILABLE = False

_supported: bool | None = None
_cached_linux_backend: str | None = None
_ddcutil_displays_cache: list[int] | None = None
_ddcutil_cache_until: float = 0.0

_SYSFS_BACKLIGHT_DIR = "/sys/class/backlight"
_SYSFS_TYPE_PRIORITY = {"firmware": 0, "platform": 1, "raw": 2}


def _clamp(percent) -> int:
    return max(0, min(100, int(round(float(percent)))))


def _coerce_level(value) -> int:
    try:
        return _clamp(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"亮度取值非法: {value!r}") from exc


# --------------------------------------------------------------------------- #
# Linux 后端：brightnessctl → ddcutil
# --------------------------------------------------------------------------- #


def _linux_run(args: list[str]) -> subprocess.CompletedProcess[str] | None:
    env = os.environ.copy()
    env["LC_ALL"] = "C"
    try:
        return subprocess.run(
            args,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=_COMMAND_TIMEOUT,
            start_new_session=True,
            env=env,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.debug("执行 %s 失败: %s", args[0], exc)
        return None


def _brightnessctl_state() -> dict | None:
    result = _linux_run(["brightnessctl", "-m"])
    if result is not None and result.returncode == 0:
        for line in result.stdout.splitlines():
            parts = [part.strip() for part in line.split(",")]
            if len(parts) >= 5:
                try:
                    current = int(parts[2])
                    maximum = int(parts[4])
                except ValueError:
                    current = 0
                    maximum = 0
                if maximum > 0:
                    return {"brightness": _clamp(current * 100.0 / maximum)}
            if len(parts) >= 4 and parts[3].endswith("%"):
                try:
                    return {"brightness": _clamp(parts[3][:-1])}
                except ValueError:
                    pass

    current_result = _linux_run(["brightnessctl", "get"])
    max_result = _linux_run(["brightnessctl", "max"])
    if (
        current_result is None
        or current_result.returncode != 0
        or max_result is None
        or max_result.returncode != 0
    ):
        return None
    try:
        current = int(current_result.stdout.strip())
        maximum = int(max_result.stdout.strip())
    except ValueError:
        return None
    if maximum <= 0:
        return None
    return {"brightness": _clamp(current * 100.0 / maximum)}


def _brightnessctl_set(level: int) -> bool:
    result = _linux_run(["brightnessctl", "set", f"{level}%"])
    return bool(result is not None and result.returncode == 0)


_VCP_BRIEF_RE = re.compile(
    r"VCP\s+10\b[^\n]*?\bC\s+(\d+)\s+(\d+)",
    re.IGNORECASE,
)
_VCP_VERBOSE_RE = re.compile(
    r"current\s+value\s*=\s*(\d+)[\s\S]*?max\s+value\s*=\s*(\d+)",
    re.IGNORECASE,
)


def _ddcutil_displays() -> list[int]:
    for idx, args in enumerate(
        (
            ["ddcutil", "detect", "--brief"],
            ["ddcutil", "detect"],
        )
    ):
        result = _linux_run(args)
        if result is None:
            return []
        if result.returncode != 0:
            continue
        displays: list[int] = []
        for match in re.finditer(r"(?im)^\s*Display\s+(\d+)\b", result.stdout):
            number = int(match.group(1))
            if number not in displays:
                displays.append(number)
        if displays or idx == 0:
            return displays
    return []


def _get_ddcutil_displays() -> list[int]:
    global _ddcutil_displays_cache, _ddcutil_cache_until
    now = time.monotonic()
    if _ddcutil_displays_cache is not None and now < _ddcutil_cache_until:
        return list(_ddcutil_displays_cache)
    displays = _ddcutil_displays()
    _ddcutil_displays_cache = list(displays)
    ttl = _DDCUTIL_DISPLAY_TTL if displays else _DDCUTIL_UNAVAILABLE_BACKOFF
    _ddcutil_cache_until = time.monotonic() + ttl
    return displays


def _mark_ddcutil_unavailable() -> None:
    global _ddcutil_displays_cache, _ddcutil_cache_until
    _ddcutil_displays_cache = []
    _ddcutil_cache_until = time.monotonic() + _DDCUTIL_UNAVAILABLE_BACKOFF


def _parse_vcp_brightness(text: str) -> tuple[int, int] | None:
    for pattern in (_VCP_BRIEF_RE, _VCP_VERBOSE_RE):
        match = pattern.search(text or "")
        if match is not None:
            current = int(match.group(1))
            maximum = int(match.group(2))
            if maximum > 0:
                return current, maximum
    return None


def _ddcutil_read(display: int) -> dict | None:
    for extra in (["--brief"], []):
        result = _linux_run(
            ["ddcutil", "--display", str(display), "getvcp", "10", *extra]
        )
        if result is None or result.returncode != 0:
            continue
        parsed = _parse_vcp_brightness(result.stdout)
        if parsed is not None:
            current, maximum = parsed
            return {
                "display": display,
                "raw": current,
                "maximum": maximum,
                "brightness": _clamp(current * 100.0 / maximum),
            }
    return None


def _ddcutil_state() -> dict | None:
    displays = _get_ddcutil_displays()
    if not displays:
        return None
    for display in displays:
        state = _ddcutil_read(display)
        if state is not None:
            return state
    _mark_ddcutil_unavailable()
    return None


# --------------------------------------------------------------------------- #
# Linux 原生 D-Bus / sysfs 后端（免外部 CLI）
# --------------------------------------------------------------------------- #


def _mutter_backlight_info() -> dict | None:
    """GNOME 49+/51+：org.gnome.Mutter.DisplayConfig 的 Backlight 属性。"""
    if not _linux_dbus.is_available():
        return None
    raw = _linux_dbus.get_property(
        "session",
        "org.gnome.Mutter.DisplayConfig",
        "/org/gnome/Mutter/DisplayConfig",
        "org.gnome.Mutter.DisplayConfig",
        "Backlight",
    )
    if not isinstance(raw, (list, tuple)) or len(raw) < 2:
        return None
    serial, entries = raw[0], raw[1]
    if not isinstance(serial, int) or not isinstance(entries, list) or not entries:
        return None
    chosen = None
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        if entry.get("active") and entry.get("connector"):
            chosen = entry
            break
    if chosen is None:
        for entry in entries:
            if isinstance(entry, dict) and entry.get("connector"):
                chosen = entry
                break
    if chosen is None:
        return None
    try:
        min_val = int(chosen.get("min", 0))
        max_val = int(chosen["max"])
        value = int(chosen["value"])
        connector = str(chosen["connector"])
    except (KeyError, TypeError, ValueError):
        return None
    if max_val <= min_val:
        return None
    percent = _clamp((value - min_val) * 100.0 / (max_val - min_val))
    return {
        "serial": serial,
        "connector": connector,
        "min": min_val,
        "max": max_val,
        "value": value,
        "brightness": percent,
    }


def _mutter_state() -> dict | None:
    info = _mutter_backlight_info()
    return {"brightness": info["brightness"]} if info is not None else None


def _mutter_set(level: int) -> int | None:
    info = _mutter_backlight_info()
    if info is None:
        return None
    min_val, max_val = info["min"], info["max"]
    raw = int(round(min_val + (max_val - min_val) * level / 100.0))
    raw = max(min_val, min(max_val, raw))
    result = _linux_dbus.call(
        "session",
        "org.gnome.Mutter.DisplayConfig",
        "/org/gnome/Mutter/DisplayConfig",
        "org.gnome.Mutter.DisplayConfig",
        "SetBacklight",
        signature="usi",
        body=[info["serial"], info["connector"], raw],
    )
    if result is None:
        return None
    readback = _mutter_state()
    return int(readback["brightness"]) if readback is not None else level


def _gsd_state() -> dict | None:
    """旧版 GNOME（<= 48）：org.gnome.SettingsDaemon.Power.Screen。"""
    if not _linux_dbus.is_available():
        return None
    value = _linux_dbus.get_property(
        "session",
        "org.gnome.SettingsDaemon.Power",
        "/org/gnome/SettingsDaemon/Power",
        "org.gnome.SettingsDaemon.Power.Screen",
        "Brightness",
    )
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return {"brightness": _clamp(value)}


def _gsd_set(level: int) -> int | None:
    if not _linux_dbus.is_available():
        return None
    if not _linux_dbus.set_property(
        "session",
        "org.gnome.SettingsDaemon.Power",
        "/org/gnome/SettingsDaemon/Power",
        "org.gnome.SettingsDaemon.Power.Screen",
        "Brightness",
        "i",
        int(level),
    ):
        return None
    readback = _gsd_state()
    return int(readback["brightness"]) if readback is not None else level


def _kde_state() -> dict | None:
    """KDE Plasma：org.kde.Solid.PowerManagement BrightnessControl。"""
    if not _linux_dbus.is_available():
        return None
    cur = _linux_dbus.call(
        "session",
        "org.kde.Solid.PowerManagement",
        "/org/kde/Solid/PowerManagement/Actions/BrightnessControl",
        "org.kde.Solid.PowerManagement.Actions.BrightnessControl",
        "brightness",
    )
    maximum = _linux_dbus.call(
        "session",
        "org.kde.Solid.PowerManagement",
        "/org/kde/Solid/PowerManagement/Actions/BrightnessControl",
        "org.kde.Solid.PowerManagement.Actions.BrightnessControl",
        "brightnessMax",
    )
    if not cur or not maximum:
        return None
    try:
        cur_val = int(cur[0])
        max_val = int(maximum[0])
    except (TypeError, ValueError):
        return None
    if max_val <= 0:
        return None
    return {"brightness": _clamp(cur_val * 100.0 / max_val), "max": max_val}


def _kde_set(level: int) -> int | None:
    info = _kde_state()
    if info is None:
        return None
    max_val = int(info["max"])
    raw = max(0, min(max_val, int(round(level * max_val / 100.0))))
    result = _linux_dbus.call(
        "session",
        "org.kde.Solid.PowerManagement",
        "/org/kde/Solid/PowerManagement/Actions/BrightnessControl",
        "org.kde.Solid.PowerManagement.Actions.BrightnessControl",
        "setBrightness",
        signature="i",
        body=[raw],
    )
    if result is None:
        return None
    readback = _kde_state()
    return int(readback["brightness"]) if readback is not None else level


def _sysfs_backlight_device() -> dict | None:
    """扫描 /sys/class/backlight，按 firmware > platform > raw 选取主背光设备。"""
    if not os.path.isdir(_SYSFS_BACKLIGHT_DIR):
        return None
    candidates: list[tuple[int, str, int, int, str]] = []
    try:
        names = sorted(os.listdir(_SYSFS_BACKLIGHT_DIR))
    except OSError:
        return None
    for name in names:
        dev_dir = os.path.join(_SYSFS_BACKLIGHT_DIR, name)
        if not os.path.isdir(dev_dir):
            continue
        try:
            with open(os.path.join(dev_dir, "max_brightness"), encoding="utf-8") as fp:
                max_val = int(fp.read().strip())
            if max_val <= 0:
                continue
            cur_val = None
            for fname in ("actual_brightness", "brightness"):
                fpath = os.path.join(dev_dir, fname)
                if os.path.isfile(fpath):
                    with open(fpath, encoding="utf-8") as fp:
                        cur_val = int(fp.read().strip())
                    break
            if cur_val is None:
                continue
            dev_type = "raw"
            type_path = os.path.join(dev_dir, "type")
            if os.path.isfile(type_path):
                with open(type_path, encoding="utf-8") as fp:
                    dev_type = fp.read().strip().lower()
        except (OSError, ValueError):
            continue
        rank = _SYSFS_TYPE_PRIORITY.get(dev_type, 3)
        candidates.append((rank, name, cur_val, max_val, dev_dir))
    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], item[1]))
    _, name, cur_val, max_val, dev_dir = candidates[0]
    return {
        "name": name,
        "dir": dev_dir,
        "raw": cur_val,
        "max": max_val,
        "brightness": _clamp(cur_val * 100.0 / max_val),
    }


def _logind_state() -> dict | None:
    info = _sysfs_backlight_device()
    return {"brightness": info["brightness"]} if info is not None else None


def _logind_set(level: int) -> int | None:
    info = _sysfs_backlight_device()
    if info is None:
        return None
    max_val = int(info["max"])
    raw = max(0, min(max_val, int(round(level * max_val / 100.0))))
    if level > 0 and raw == 0:
        raw = 1
    written = False
    if _linux_dbus.is_available():
        result = _linux_dbus.call(
            "system",
            "org.freedesktop.login1",
            "/org/freedesktop/login1/session/auto",
            "org.freedesktop.login1.Session",
            "SetBrightness",
            signature="ssu",
            body=["backlight", info["name"], raw],
        )
        written = result is not None
    if not written:
        try:
            with open(os.path.join(info["dir"], "brightness"), "w", encoding="utf-8") as fp:
                fp.write(str(raw))
            written = True
        except OSError:
            return None
    readback = _logind_state()
    return int(readback["brightness"]) if readback is not None else level


def _brightnessctl_set_and_read(level: int) -> int | None:
    if shutil.which("brightnessctl") is None:
        return None
    if not _brightnessctl_set(level):
        return None
    readback = _brightnessctl_state()
    if readback is None:
        raise RuntimeError("设置亮度后无法通过 brightnessctl 回读真实值")
    return int(readback["brightness"])


def _ddcutil_set_and_read(level: int) -> int | None:
    if shutil.which("ddcutil") is None:
        return None
    displays = _get_ddcutil_displays()
    for display in displays:
        current = _ddcutil_read(display)
        if current is None:
            continue
        raw = int(round(level * current["maximum"] / 100.0))
        raw = max(0, min(current["maximum"], raw))
        result = _linux_run(
            ["ddcutil", "--display", str(display), "setvcp", "10", str(raw)]
        )
        if result is None or result.returncode != 0:
            continue
        readback = _ddcutil_read(display)
        if readback is None:
            raise RuntimeError("设置亮度后无法通过 ddcutil 回读真实值")
        return int(readback["brightness"])
    if displays:
        _mark_ddcutil_unavailable()
    return None


def _brightnessctl_probe_state() -> dict | None:
    if shutil.which("brightnessctl") is None:
        return None
    return _brightnessctl_state()


def _ddcutil_probe_state() -> dict | None:
    if shutil.which("ddcutil") is None:
        return None
    return _ddcutil_state()


def _linux_backends():
    """返回 (名称, 读状态, 写并返回生效值, 写入后是否已自带系统 OSD) 列表。"""
    backends = (
        ("mutter", _mutter_state, _mutter_set, False),
        ("gsd", _gsd_state, _gsd_set, False),
        ("kde", _kde_state, _kde_set, True),
        ("logind", _logind_state, _logind_set, False),
        ("brightnessctl", _brightnessctl_probe_state, _brightnessctl_set_and_read, False),
        ("ddcutil", _ddcutil_probe_state, _ddcutil_set_and_read, False),
    )
    if _cached_linux_backend is None:
        return backends
    preferred = tuple(b for b in backends if b[0] == _cached_linux_backend)
    others = tuple(b for b in backends if b[0] != _cached_linux_backend)
    return preferred + others


def _linux_state() -> dict | None:
    global _cached_linux_backend
    for name, read_state, _set_fn, _has_osd in _linux_backends():
        state = read_state()
        if state is not None:
            _cached_linux_backend = name
            return state
    _cached_linux_backend = None
    return None


def _linux_set_brightness(level: int) -> int:
    global _cached_linux_backend
    for name, _read_state, set_fn, native_osd in _linux_backends():
        actual = set_fn(level)
        if actual is not None:
            _cached_linux_backend = name
            if not native_osd:
                _linux_dbus.show_brightness_osd(actual)
            return int(actual)
    _cached_linux_backend = None
    raise RuntimeError("设置亮度失败：没有可用设备或权限不足")


# --------------------------------------------------------------------------- #
# Windows 后端（screen-brightness-control）
# --------------------------------------------------------------------------- #


def _read_raw() -> int | None:
    values = sbc.get_brightness(display=PRIMARY_DISPLAY)
    if isinstance(values, list):
        for value in values:
            if value is not None:
                return int(value)
        return None
    return None if values is None else int(values)


# --------------------------------------------------------------------------- #
# 对外接口
# --------------------------------------------------------------------------- #


def is_supported() -> bool:
    """当前是否有可读写的亮度后端；Linux 按需探测并对 ddcutil 做缓存退避。"""
    if not _IS_WINDOWS:
        with _lock:
            return _linux_state() is not None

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
    if not _IS_WINDOWS:
        with _lock:
            state = _linux_state()
        if state is None:
            raise RuntimeError("没有可用的亮度控制后端")
        return int(state["brightness"])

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
    if not _IS_WINDOWS:
        level = _coerce_level(target)
        with _lock:
            return _linux_set_brightness(level)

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
    if not _IS_WINDOWS:
        with _lock:
            state = _linux_state()
        return {"brightness": int(state["brightness"])} if state is not None else {}

    if not is_supported():
        return {}
    try:
        return {"brightness": get_brightness()}
    except RuntimeError:
        return {}
