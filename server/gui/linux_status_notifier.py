"""Linux 系统托盘：StatusNotifierItem + com.canonical.dbusmenu。

GNOME 的 AppIndicator 扩展、KDE Plasma 等现代 Linux 桌面都通过 SNI 显示托盘，
不会经过 wxGTK 的老式 16×16 XEmbed 窗口。这里用后台 asyncio 线程导出 SNI 和
DBusMenu，主线程只负责把菜单快照和图标推送进来、在收到点击命令后操作 wx。
"""

from __future__ import annotations

import asyncio
import copy
import logging
import os
import threading
from pathlib import Path
from typing import Any, Callable

from dbus_next import BusType, Message, MessageType, Variant
from dbus_next.aio import MessageBus
from dbus_next.constants import NameFlag, PropertyAccess, RequestNameReply
from dbus_next.service import ServiceInterface, dbus_property, method, signal
from PIL import Image

logger = logging.getLogger(__name__)

_SNI_PATH = "/StatusNotifierItem"
_MENU_PATH = "/MenuBar"
_WATCHER_NAME = "org.kde.StatusNotifierWatcher"
_WATCHER_PATH = "/StatusNotifierWatcher"


def load_icon_pixmaps(paths: list[tuple[int, Path]]) -> list[tuple[int, int, bytes]]:
    """读取 PNG 并转成 SNI 的 IconPixmap 数据（每像素 A、R、G、B）。"""
    pixmaps: list[tuple[int, int, bytes]] = []
    for size, path in sorted(paths):
        try:
            with Image.open(path) as source:
                image = source.convert("RGBA")
                if image.size != (size, size):
                    image = image.resize((size, size), Image.Resampling.LANCZOS)
                rgba = image.tobytes()
        except Exception as exc:
            logger.warning("读取托盘图标失败 %s: %s", path, exc)
            continue
        argb = bytearray(len(rgba))
        argb[0::4] = rgba[3::4]
        argb[1::4] = rgba[0::4]
        argb[2::4] = rgba[1::4]
        argb[3::4] = rgba[2::4]
        pixmaps.append([size, size, bytes(argb)])
    return pixmaps


def _normalize_node(node: dict[str, Any]) -> dict[str, Any]:
    children = [_normalize_node(child) for child in node.get("children", [])]
    return {
        "id": int(node["id"]),
        "label": str(node.get("label", "")),
        "enabled": bool(node.get("enabled", True)),
        "visible": bool(node.get("visible", True)),
        "type": str(node.get("type", "standard")),
        "toggle_type": node.get("toggle_type"),
        "toggle_state": node.get("toggle_state"),
        "command": node.get("command"),
        "children": children,
    }


class _StatusNotifierItem(ServiceInterface):
    def __init__(self, owner: "LinuxStatusNotifier"):
        super().__init__("org.kde.StatusNotifierItem")
        self._owner = owner

    @dbus_property(access=PropertyAccess.READ)
    def Category(self) -> "s":
        return "ApplicationStatus"

    @dbus_property(access=PropertyAccess.READ)
    def Id(self) -> "s":
        return "HanDeck"

    @dbus_property(access=PropertyAccess.READ)
    def Title(self) -> "s":
        return self._owner._title

    @dbus_property(access=PropertyAccess.READ)
    def Status(self) -> "s":
        return "Active"

    @dbus_property(access=PropertyAccess.READ)
    def WindowId(self) -> "i":
        return 0

    @dbus_property(access=PropertyAccess.READ)
    def IconThemePath(self) -> "s":
        return ""

    @dbus_property(access=PropertyAccess.READ)
    def Menu(self) -> "o":
        return _MENU_PATH

    @dbus_property(access=PropertyAccess.READ)
    def ItemIsMenu(self) -> "b":
        return True

    @dbus_property(access=PropertyAccess.READ)
    def IconName(self) -> "s":
        return self._owner._icon_name

    @dbus_property(access=PropertyAccess.READ)
    def IconPixmap(self) -> "a(iiay)":
        return self._owner._pixmaps

    @dbus_property(access=PropertyAccess.READ)
    def OverlayIconName(self) -> "s":
        return ""

    @dbus_property(access=PropertyAccess.READ)
    def OverlayIconPixmap(self) -> "a(iiay)":
        return []

    @dbus_property(access=PropertyAccess.READ)
    def AttentionIconName(self) -> "s":
        return ""

    @dbus_property(access=PropertyAccess.READ)
    def AttentionIconPixmap(self) -> "a(iiay)":
        return []

    @dbus_property(access=PropertyAccess.READ)
    def AttentionMovieName(self) -> "s":
        return ""

    @dbus_property(access=PropertyAccess.READ)
    def ToolTip(self) -> "(sa(iiay)ss)":
        return ["", [], self._owner._title, self._owner._tooltip]

    @signal()
    def NewTitle(self):
        pass

    @signal()
    def NewIcon(self):
        pass

    @signal()
    def NewToolTip(self):
        pass

    @signal()
    def NewStatus(self, status: str) -> "s":
        return status


class _DBusMenu(ServiceInterface):
    def __init__(self, owner: "LinuxStatusNotifier"):
        super().__init__("com.canonical.dbusmenu")
        self._owner = owner

    @dbus_property(access=PropertyAccess.READ)
    def Version(self) -> "u":
        return 3

    @dbus_property(access=PropertyAccess.READ)
    def TextDirection(self) -> "s":
        return "ltr"

    @dbus_property(access=PropertyAccess.READ)
    def Status(self) -> "s":
        return "normal"

    @dbus_property(access=PropertyAccess.READ)
    def IconThemePath(self) -> "as":
        return []

    @method(name="GetLayout")
    def get_layout(
        self, parent_id: "i", recursion_depth: "i", property_names: "as"
    ) -> "u(ia{sv}av)":
        return self._owner._get_layout(parent_id, recursion_depth, property_names)

    @method(name="GetGroupProperties")
    def get_group_properties(
        self, ids: "ai", property_names: "as"
    ) -> "a(ia{sv})":
        return self._owner._get_group_properties(ids, property_names)

    @method(name="GetProperty")
    def get_property(self, item_id: "i", name: "s") -> "v":
        return self._owner._get_property(item_id, name)

    @method(name="Event")
    def event(self, item_id: "i", event_id: "s", data: "v", timestamp: "u"):
        if event_id == "clicked":
            self._owner._dispatch_item(item_id)

    @method(name="AboutToShow")
    def about_to_show(self, _item_id: "i") -> "b":
        return False

    @method(name="AboutToShowGroup")
    def about_to_show_group(self, ids: "ai") -> "aiai":
        return [[], []]

    @method(name="EventGroup")
    def event_group(self, events: "a(isvu)") -> "ai":
        for item_id, event_id, _data, _timestamp in events:
            if event_id == "clicked":
                self._owner._dispatch_item(item_id)
        return []

    @signal()
    def LayoutUpdated(self, revision: int, parent: int) -> "ui":
        return [revision, parent]

    @signal()
    def ItemsPropertiesUpdated(
        self, updated_props: list[Any], removed_props: list[Any]
    ) -> "a(ia{sv})a(ias)":
        return [updated_props, removed_props]


class LinuxStatusNotifier:
    """在独立线程里维护 SNI + DBusMenu 服务；不阻塞 wx 主循环。"""

    def __init__(
        self,
        *,
        icon_name: str,
        icon_paths: list[tuple[int, Path]],
        menu: dict[str, Any],
        title: str,
        tooltip: str,
        on_command: Callable[[str], None],
        on_unavailable: Callable[[], None] | None = None,
        on_ready: Callable[[], None] | None = None,
    ) -> None:
        self._icon_name = icon_name
        self._pixmaps = load_icon_pixmaps(icon_paths)
        self._title = title
        self._tooltip = tooltip
        self._on_command = on_command
        self._on_unavailable = on_unavailable
        self._on_ready = on_ready

        self._lock = threading.Lock()
        self._root = _normalize_node(menu)
        self._by_id: dict[int, dict[str, Any]] = {}
        self._index_nodes(self._root)
        self._revision = 1

        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._bus: MessageBus | None = None
        self._sni: _StatusNotifierItem | None = None
        self._menu_iface: _DBusMenu | None = None
        self._available = False
        self._stopping = False
        self._failed_notified = False
        self._bus_name = f"org.kde.StatusNotifierItem-{os.getpid()}-1"

    def start(self) -> None:
        self._thread = threading.Thread(
            target=self._thread_main, name="handeck-sni", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stopping = True
        loop = self._loop
        if loop is not None:
            try:
                loop.call_soon_threadsafe(loop.stop)
            except RuntimeError:
                pass
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=1.0)

    def update(
        self,
        *,
        menu: dict[str, Any] | None = None,
        title: str | None = None,
        tooltip: str | None = None,
    ) -> None:
        with self._lock:
            changed_title = title is not None and title != self._title
            changed_tooltip = tooltip is not None and tooltip != self._tooltip
            if title is not None:
                self._title = title
            if tooltip is not None:
                self._tooltip = tooltip
            changed_menu = False
            updated_props: list[Any] = []
            if menu is not None:
                root = _normalize_node(menu)
                if root != self._root:
                    old_by_id = self._by_id
                    self._root = root
                    self._by_id = {}
                    self._index_nodes(root)
                    self._revision += 1
                    changed_menu = True
                    for item_id, node in self._by_id.items():
                        if item_id == 0:
                            continue
                        old_node = old_by_id.get(item_id)
                        if old_node is None:
                            continue
                        new_props = self._properties_for(node, [])
                        old_props = self._properties_for(old_node, [])
                        if new_props != old_props:
                            updated_props.append([item_id, new_props])
            revision = self._revision
            changed_props: dict[str, Any] = {}
            if changed_title:
                changed_props["Title"] = self._title
            if changed_tooltip:
                changed_props["ToolTip"] = ["", [], self._title, self._tooltip]
        if not (changed_title or changed_tooltip or changed_menu):
            return
        loop = self._loop
        if loop is None or not self._available:
            return
        try:
            loop.call_soon_threadsafe(
                self._emit_updates,
                changed_menu,
                revision,
                updated_props,
                changed_title,
                changed_tooltip,
                changed_props,
            )
        except RuntimeError:
            pass

    def _index_nodes(self, node: dict[str, Any]) -> None:
        self._by_id[int(node["id"])] = node
        for child in node.get("children", []):
            self._index_nodes(child)

    def _thread_main(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        try:
            started = loop.run_until_complete(self._async_start())
            if started and not self._stopping:
                loop.run_forever()
            elif self._stopping:
                loop.run_until_complete(self._async_stop())
        except Exception:
            logger.debug("Linux StatusNotifierItem 初始化失败", exc_info=True)
            self._notify_unavailable()
        finally:
            try:
                if self._bus is not None:
                    self._bus.disconnect()
            except Exception:
                pass
            try:
                loop.close()
            except Exception:
                pass
            self._loop = None

    async def _async_start(self) -> bool:
        self._bus = await MessageBus(bus_type=BusType.SESSION).connect()
        self._sni = _StatusNotifierItem(self)
        self._menu_iface = _DBusMenu(self)
        self._bus.export(_SNI_PATH, self._sni)
        self._bus.export(_MENU_PATH, self._menu_iface)

        reply = await self._bus.request_name(self._bus_name, NameFlag.DO_NOT_QUEUE)
        if reply != RequestNameReply.PRIMARY_OWNER:
            raise RuntimeError(f"无法获取 StatusNotifierItem 总线名（返回 {reply}）")

        register = Message(
            destination=_WATCHER_NAME,
            path=_WATCHER_PATH,
            interface=_WATCHER_NAME,
            member="RegisterStatusNotifierItem",
            signature="s",
            body=[_SNI_PATH],
        )
        reply = await self._bus.call(register)
        if reply.message_type == MessageType.ERROR:
            raise RuntimeError(
                f"StatusNotifierWatcher 不可用：{reply.error_name} {reply.body}"
            )

        self._available = True
        logger.info("Linux StatusNotifierItem 托盘已就绪")
        if self._on_ready is not None:
            try:
                self._on_ready()
            except Exception:
                logger.debug("StatusNotifierItem ready 回调失败", exc_info=True)
        return True

    async def _async_stop(self) -> None:
        if self._bus is None:
            return
        try:
            self._bus.unexport(_SNI_PATH, self._sni)
            self._bus.unexport(_MENU_PATH, self._menu_iface)
        except Exception:
            pass
        try:
            await self._bus.release_name(self._bus_name)
        except Exception:
            pass

    def _notify_unavailable(self) -> None:
        if self._failed_notified:
            return
        self._failed_notified = True
        if self._on_unavailable is not None:
            try:
                self._on_unavailable()
            except Exception:
                logger.debug("StatusNotifierItem unavailable 回调失败", exc_info=True)

    def _emit_updates(
        self,
        changed_menu: bool,
        revision: int,
        updated_props: list[Any],
        changed_title: bool,
        changed_tooltip: bool,
        changed_props: dict[str, Any],
    ) -> None:
        if not self._available or self._sni is None or self._menu_iface is None:
            return
        try:
            if changed_props:
                self._sni.emit_properties_changed(changed_props)
            if changed_title:
                self._sni.NewTitle()
            if changed_tooltip:
                self._sni.NewToolTip()
            if updated_props:
                self._menu_iface.ItemsPropertiesUpdated(updated_props, [])
            if changed_menu:
                self._menu_iface.LayoutUpdated(revision, 0)
        except Exception:
            logger.debug("发送托盘更新信号失败", exc_info=True)

    def _properties_for(
        self, node: dict[str, Any], names: list[str]
    ) -> dict[str, Variant]:
        item_type = node.get("type", "standard")
        props: dict[str, Variant] = {}
        if int(node.get("id", 0)) != 0:
            props["label"] = Variant("s", str(node.get("label", "")))
            props["enabled"] = Variant("b", bool(node.get("enabled", True)))
            props["visible"] = Variant("b", bool(node.get("visible", True)))
        if item_type != "standard":
            props["type"] = Variant("s", item_type)
        if node.get("children"):
            props["children-display"] = Variant("s", "submenu")
        toggle_type = node.get("toggle_type")
        if toggle_type:
            props["toggle-type"] = Variant("s", str(toggle_type))
            props["toggle-state"] = Variant("i", int(node.get("toggle_state") or 0))
        if names:
            props = {key: value for key, value in props.items() if key in names}
        return props

    def _layout_node(
        self,
        node: dict[str, Any],
        depth: int,
        property_names: list[str],
    ) -> list[Any]:
        children: list[Variant] = []
        if depth != 0:
            next_depth = depth - 1 if depth > 0 else -1
            for child in node.get("children", []):
                child_layout = self._layout_node(child, next_depth, property_names)
                children.append(Variant("(ia{sv}av)", child_layout))
        return [
            int(node["id"]),
            self._properties_for(node, property_names),
            children,
        ]

    def _get_layout(
        self, parent_id: int, recursion_depth: int, property_names: list[str]
    ) -> list[Any]:
        with self._lock:
            node = self._root if parent_id == 0 else self._by_id.get(parent_id)
            revision = self._revision
            if node is None:
                node = self._root
            depth = recursion_depth if recursion_depth >= 0 else -1
            layout = self._layout_node(node, depth, list(property_names))
        return [revision, layout]

    def _get_group_properties(
        self, ids: list[int], property_names: list[str]
    ) -> list[tuple[int, dict[str, Variant]]]:
        with self._lock:
            result: list[list[Any]] = []
            for item_id in ids:
                node = self._by_id.get(int(item_id))
                if node is None:
                    continue
                result.append(
                    [
                        int(item_id),
                        self._properties_for(node, list(property_names)),
                    ]
                )
            return result

    def _get_property(self, item_id: int, name: str) -> Variant:
        with self._lock:
            node = self._by_id.get(int(item_id))
            if node is None:
                return Variant("s", "")
            props = self._properties_for(node, [])
            return props.get(name, Variant("s", ""))

    def _dispatch_item(self, item_id: int) -> None:
        with self._lock:
            node = self._by_id.get(int(item_id))
            command = node.get("command") if node else None
        if command:
            try:
                self._on_command(str(command))
            except Exception:
                logger.debug("处理托盘菜单命令失败: %s", command, exc_info=True)
