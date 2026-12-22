"""Linux D-Bus 客户端与原生 OSD 提示（GNOME Shell / KDE Plasma）。

复用单一后台 asyncio 线程维持持久的 Session / System Bus 连接，避免高频滑块
拖动时反复建连或派生外部进程。所有调用均安全降级：无桌面总线或缺少对应服务时
返回 None / 静默跳过，不影响实际硬件调节。
"""

from __future__ import annotations

import asyncio
import logging
import sys
import threading
import time
from typing import Any, Callable

logger = logging.getLogger(__name__)

_IS_LINUX = sys.platform.startswith("linux")
_DEFAULT_TIMEOUT = 1.5
_CONNECT_BACKOFF = 15.0
_OSD_BACKEND_TTL = 60.0

try:
    from dbus_next import BusType, Message, MessageType, Variant
    from dbus_next.aio import MessageBus

    _DBUS_AVAILABLE = _IS_LINUX
except Exception:  # pragma: no cover - 非 Linux 或缺少 dbus-next
    BusType = None
    Message = None
    MessageType = None
    Variant = None
    MessageBus = None
    _DBUS_AVAILABLE = False


class _DbusRuntime:
    """后台常驻 asyncio 线程，管理 Session / System 两条持久 D-Bus 连接。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._buses: dict[str, Any] = {}
        self._failed_until: dict[str, float] = {}
        self._bus_locks: dict[str, asyncio.Lock] = {}
        self._osd_backend: str | None = None
        self._osd_checked_at: float = 0.0
        self._osd_fallback_hook: Callable[[str, int, bool], None] | None = None

    def _ensure_loop(self) -> asyncio.AbstractEventLoop | None:
        if not _DBUS_AVAILABLE:
            return None
        with self._lock:
            if self._loop is not None and self._loop.is_running():
                return self._loop
            self._ready.clear()
            thread = threading.Thread(
                target=self._run_loop, name="handeck-linux-dbus", daemon=True
            )
            self._thread = thread
            thread.start()
        self._ready.wait(timeout=2.0)
        return self._loop if self._loop is not None and self._loop.is_running() else None

    def _run_loop(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        self._ready.set()
        try:
            loop.run_forever()
        finally:
            loop.close()

    def _bus_lock(self, bus_name: str) -> asyncio.Lock:
        lock = self._bus_locks.get(bus_name)
        if lock is None:
            lock = asyncio.Lock()
            self._bus_locks[bus_name] = lock
        return lock

    async def _get_bus(self, bus_name: str):
        bus = self._buses.get(bus_name)
        if bus is not None and getattr(bus, "connected", False):
            return bus
        async with self._bus_lock(bus_name):
            bus = self._buses.get(bus_name)
            if bus is not None and getattr(bus, "connected", False):
                return bus
            now = time.monotonic()
            if now < self._failed_until.get(bus_name, 0.0):
                return None
            bus_type = BusType.SYSTEM if bus_name == "system" else BusType.SESSION
            try:
                bus = await asyncio.wait_for(
                    MessageBus(bus_type=bus_type).connect(), timeout=_DEFAULT_TIMEOUT
                )
                self._buses[bus_name] = bus
                self._failed_until[bus_name] = 0.0
                return bus
            except Exception as exc:
                self._buses.pop(bus_name, None)
                self._failed_until[bus_name] = time.monotonic() + _CONNECT_BACKOFF
                logger.debug("连接 Linux %s D-Bus 失败: %s", bus_name, exc)
                return None

    async def _call_async(
        self,
        bus_name: str,
        destination: str,
        path: str,
        interface: str,
        member: str,
        signature: str = "",
        body: list[Any] | None = None,
        timeout: float = _DEFAULT_TIMEOUT,
    ) -> list[Any] | None:
        bus = await self._get_bus(bus_name)
        if bus is None:
            return None
        msg = Message(
            destination=destination,
            path=path,
            interface=interface,
            member=member,
            signature=signature,
            body=list(body) if body is not None else [],
        )
        try:
            reply = await asyncio.wait_for(bus.call(msg), timeout=timeout)
        except Exception as exc:
            logger.debug("D-Bus 调用 %s.%s 失败: %s", interface, member, exc)
            if not getattr(bus, "connected", False):
                self._buses.pop(bus_name, None)
            return None
        if reply is None or reply.message_type != MessageType.METHOD_RETURN:
            return None
        return list(reply.body)

    def call(
        self,
        bus_name: str,
        destination: str,
        path: str,
        interface: str,
        member: str,
        signature: str = "",
        body: list[Any] | None = None,
        timeout: float = _DEFAULT_TIMEOUT,
    ) -> list[Any] | None:
        """同步执行一次 D-Bus 方法调用；失败返回 None。"""
        loop = self._ensure_loop()
        if loop is None:
            return None
        future = asyncio.run_coroutine_threadsafe(
            self._call_async(
                bus_name,
                destination,
                path,
                interface,
                member,
                signature=signature,
                body=body,
                timeout=timeout,
            ),
            loop,
        )
        try:
            return future.result(timeout=timeout + 0.5)
        except Exception as exc:
            future.cancel()
            logger.debug("等待 D-Bus 返回超时或失败（%s.%s）: %s", interface, member, exc)
            return None

    async def _has_owner(self, bus_name: str, name: str) -> bool:
        result = await self._call_async(
            bus_name,
            "org.freedesktop.DBus",
            "/org/freedesktop/DBus",
            "org.freedesktop.DBus",
            "NameHasOwner",
            signature="s",
            body=[name],
            timeout=1.0,
        )
        return bool(result and result[0])

    async def _detect_osd_backend(self) -> str:
        now = time.monotonic()
        if self._osd_backend is not None and (now - self._osd_checked_at) < _OSD_BACKEND_TTL:
            return self._osd_backend
        if await self._has_owner("session", "org.gnome.Shell"):
            self._osd_backend = "gnome"
        elif await self._has_owner("session", "org.kde.plasmashell"):
            self._osd_backend = "kde"
        else:
            self._osd_backend = "none"
        self._osd_checked_at = now
        return self._osd_backend

    async def _show_gnome_osd(self, icon: str, level: float) -> str:
        """返回 'ok' / 'denied' / 'error'。GNOME 45+ 会以 AccessDenied 拒绝非 gsd 调用方。"""
        bus = await self._get_bus("session")
        if bus is None:
            return "error"
        clamped = max(0.0, min(1.0, float(level)))
        msg = Message(
            destination="org.gnome.Shell",
            path="/org/gnome/Shell",
            interface="org.gnome.Shell",
            member="ShowOSD",
            signature="a{sv}",
            body=[
                {
                    "icon": Variant("s", icon),
                    "level": Variant("d", clamped),
                }
            ],
        )
        try:
            reply = await asyncio.wait_for(bus.call(msg), timeout=1.0)
        except Exception as exc:
            logger.debug("调用 GNOME ShowOSD 失败: %s", exc)
            if not getattr(bus, "connected", False):
                self._buses.pop("session", None)
            return "error"
        if reply is not None and reply.message_type == MessageType.METHOD_RETURN:
            return "ok"
        error_name = getattr(reply, "error_name", "") or ""
        if "AccessDenied" in error_name:
            logger.debug("GNOME Shell 拒绝外部 ShowOSD，改用内置浮层 OSD")
            return "denied"
        return "error"

    def _invoke_fallback_osd(self, kind: str, value: int, muted: bool) -> None:
        hook = self._osd_fallback_hook
        if hook is None:
            return
        try:
            hook(kind, int(value), bool(muted))
        except Exception as exc:
            logger.debug("触发内置 OSD 浮层失败: %s", exc)

    async def _show_volume_osd_async(self, volume: int, muted: bool) -> None:
        backend = await self._detect_osd_backend()
        if backend == "gnome":
            if muted or volume <= 0:
                icon = "audio-volume-muted-symbolic"
                level = 0.0
            elif volume <= 33:
                icon = "audio-volume-low-symbolic"
                level = volume / 100.0
            elif volume <= 66:
                icon = "audio-volume-medium-symbolic"
                level = volume / 100.0
            else:
                icon = "audio-volume-high-symbolic"
                level = volume / 100.0
            status = await self._show_gnome_osd(icon, level)
            if status == "ok":
                return
            if status == "denied":
                self._osd_backend = "fallback"
                self._osd_checked_at = time.monotonic()
                self._invoke_fallback_osd("volume", volume, muted)
                return
            self._osd_backend = None
            self._invoke_fallback_osd("volume", volume, muted)
            return
        if backend == "kde":
            value = 0 if muted else max(0, min(100, int(volume)))
            result = await self._call_async(
                "session",
                "org.kde.plasmashell",
                "/org/kde/osdService",
                "org.kde.osdService",
                "volumeChanged",
                signature="i",
                body=[value],
                timeout=1.0,
            )
            if result is not None:
                return
            self._osd_backend = None
        self._invoke_fallback_osd("volume", volume, muted)

    async def _show_brightness_osd_async(self, brightness: int) -> None:
        backend = await self._detect_osd_backend()
        clamped = max(0, min(100, int(brightness)))
        if backend == "gnome":
            status = await self._show_gnome_osd("display-brightness-symbolic", clamped / 100.0)
            if status == "ok":
                return
            if status == "denied":
                self._osd_backend = "fallback"
                self._osd_checked_at = time.monotonic()
                self._invoke_fallback_osd("brightness", clamped, False)
                return
            self._osd_backend = None
            self._invoke_fallback_osd("brightness", clamped, False)
            return
        if backend == "kde":
            result = await self._call_async(
                "session",
                "org.kde.plasmashell",
                "/org/kde/osdService",
                "org.kde.osdService",
                "brightnessChanged",
                signature="i",
                body=[clamped],
                timeout=1.0,
            )
            if result is not None:
                return
            self._osd_backend = None
        self._invoke_fallback_osd("brightness", clamped, False)

    def set_osd_fallback_hook(
        self, hook: Callable[[str, int, bool], None] | None
    ) -> None:
        self._osd_fallback_hook = hook

    def fire_volume_osd(self, volume: int, muted: bool) -> None:
        loop = self._ensure_loop()
        if loop is None:
            self._invoke_fallback_osd("volume", volume, muted)
            return
        asyncio.run_coroutine_threadsafe(
            self._show_volume_osd_async(volume, muted), loop
        )

    def fire_brightness_osd(self, brightness: int) -> None:
        loop = self._ensure_loop()
        if loop is None:
            self._invoke_fallback_osd("brightness", brightness, False)
            return
        asyncio.run_coroutine_threadsafe(
            self._show_brightness_osd_async(brightness), loop
        )


_runtime = _DbusRuntime()


def is_available() -> bool:
    return _DBUS_AVAILABLE


def variant(signature: str, value: Any):
    if Variant is None:
        raise RuntimeError("dbus-next 未安装")
    return Variant(signature, value)


def unwrap(value: Any) -> Any:
    """递归解包 dbus-next Variant，便于上层直接按 Python 原生类型读取。"""
    if Variant is not None and isinstance(value, Variant):
        return unwrap(value.value)
    if isinstance(value, dict):
        return {k: unwrap(v) for k, v in value.items()}
    if isinstance(value, list):
        return [unwrap(item) for item in value]
    if isinstance(value, tuple):
        return tuple(unwrap(item) for item in value)
    return value


def call(
    bus_name: str,
    destination: str,
    path: str,
    interface: str,
    member: str,
    signature: str = "",
    body: list[Any] | None = None,
    timeout: float = _DEFAULT_TIMEOUT,
) -> list[Any] | None:
    return _runtime.call(
        bus_name,
        destination,
        path,
        interface,
        member,
        signature=signature,
        body=body,
        timeout=timeout,
    )


def get_property(
    bus_name: str,
    destination: str,
    path: str,
    interface: str,
    prop: str,
    timeout: float = _DEFAULT_TIMEOUT,
) -> Any:
    result = call(
        bus_name,
        destination,
        path,
        "org.freedesktop.DBus.Properties",
        "Get",
        signature="ss",
        body=[interface, prop],
        timeout=timeout,
    )
    if not result:
        return None
    return unwrap(result[0])


def set_property(
    bus_name: str,
    destination: str,
    path: str,
    interface: str,
    prop: str,
    signature: str,
    value: Any,
    timeout: float = _DEFAULT_TIMEOUT,
) -> bool:
    if Variant is None:
        return False
    result = call(
        bus_name,
        destination,
        path,
        "org.freedesktop.DBus.Properties",
        "Set",
        signature="ssv",
        body=[interface, prop, Variant(signature, value)],
        timeout=timeout,
    )
    return result is not None


def set_osd_fallback_hook(
    hook: Callable[[str, int, bool], None] | None,
) -> None:
    """注册桌面 D-Bus OSD 不可用或被拒绝时的 GUI 浮层回退钩子。"""
    _runtime.set_osd_fallback_hook(hook)


def show_volume_osd(volume: int, muted: bool) -> None:
    """异步触发桌面原生音量/静音 OSD（优先 KDE/GNOME D-Bus，回退 GUI 浮层）。"""
    if not _IS_LINUX:
        return
    try:
        _runtime.fire_volume_osd(int(volume), bool(muted))
    except Exception as exc:
        logger.debug("触发 Linux 音量 OSD 失败: %s", exc)


def show_brightness_osd(brightness: int) -> None:
    """异步触发桌面原生亮度 OSD（优先 KDE/GNOME D-Bus，回退 GUI 浮层）。"""
    if not _IS_LINUX:
        return
    try:
        _runtime.fire_brightness_osd(int(brightness))
    except Exception as exc:
        logger.debug("触发 Linux 亮度 OSD 失败: %s", exc)
