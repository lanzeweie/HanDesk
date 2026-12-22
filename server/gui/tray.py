"""系统托盘。

托盘是本进程唯一常驻的可见入口：显示设备名 / 服务地址 / 版本号，
提供配对、编辑器、开机自启动、退出。Windows 使用 wx.adv.TaskBarIcon，
Linux 优先走 StatusNotifierItem（GNOME AppIndicator / KDE 原生托盘），
没有 SNI watcher 的环境再退回 wxGTK 的 XEmbed 托盘。
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import threading
from typing import TYPE_CHECKING, Callable

if sys.platform == "win32":
    import ctypes
else:
    ctypes = None

import wx
import wx.adv

import version_check
from auth import pairing
from config import store
from gui import dialogs
from gui.icons import app_icon, icon_png

import i18n

if TYPE_CHECKING:  # pragma: no cover
    from main import AppRuntime

logger = logging.getLogger(__name__)

_IS_WINDOWS = sys.platform == "win32"
_IS_LINUX = sys.platform.startswith("linux")

_ID_PAIR = wx.NewIdRef()
_ID_EDITOR = wx.NewIdRef()
_ID_COMMUNITY = wx.NewIdRef()
_ID_AUTOSTART = wx.NewIdRef()
_ID_DATA_DIR = wx.NewIdRef()
_ID_VERSION = wx.NewIdRef()
_ID_ABOUT = wx.NewIdRef()
_ID_EXIT = wx.NewIdRef()
_ID_LANG_SYSTEM = wx.NewIdRef()
_ID_LANG_ZH = wx.NewIdRef()
_ID_LANG_EN = wx.NewIdRef()

_ICON_COLOR = wx.Colour(13, 132, 255)
_ICON_TEXT = wx.Colour(255, 255, 255)

# 启动后 5 秒查一次版本（别抢启动带宽）；有新版本就发一条系统通知。
_UPDATE_FIRST_DELAY = 5.0
_UPDATE_BALLOON_MSEC = 10000
_UPDATE_NOTES_LIMIT = 180


def _release_summary(notes: str | None) -> str:
    """更新说明压成一行通知文本：去 markdown 记号、空行丢掉、太长截断。"""
    lines = []
    for line in str(notes or "").splitlines():
        line = line.strip().lstrip("#").strip()
        for prefix in ("- ", "* ", "+ "):
            if line.startswith(prefix):
                line = line[len(prefix) :].strip()
                break
        if line:
            lines.append(line)
    text = " · ".join(lines)
    if not text:
        return i18n.t("有新版本可用，点开查看更新说明。")
    return text if len(text) <= _UPDATE_NOTES_LIMIT else text[: _UPDATE_NOTES_LIMIT].rstrip() + "…"


def make_tray_icon(size: int = 32) -> wx.Icon:
    """XEmbed / Windows 托盘图标：Linux 回退用 16px 源图；Windows 保留多尺寸 .ico。

    wxGTK 的 TaskBarIcon 固定创建 16×16 的 XEmbed 图标窗口；传入 32px 时
    不是缩小，而是裁掉四周只留下中心区域。Linux 必须传 16px 源图。
    """
    if not _IS_WINDOWS:
        png_path = icon_png(16)
        if png_path.is_file():
            image = wx.Image(str(png_path), wx.BITMAP_TYPE_PNG)
            if image.IsOk():
                return wx.Icon(wx.Bitmap(image))
        return _draw_fallback_icon(16)

    icon = app_icon()
    if icon is not None:
        return icon
    return _draw_fallback_icon(size)


def _draw_fallback_icon(size: int = 32) -> wx.Icon:
    """在内存里画一个圆角蓝底白 H 图标。"""
    bitmap = wx.Bitmap(size, size, 32)
    dc = wx.MemoryDC(bitmap)
    try:
        dc.SetBackground(wx.Brush(wx.Colour(0, 0, 0), wx.BRUSHSTYLE_TRANSPARENT))
        dc.Clear()
        dc.SetBrush(wx.Brush(_ICON_COLOR))
        dc.SetPen(wx.Pen(_ICON_COLOR))
        radius = max(4, size // 4)
        dc.DrawRoundedRectangle(0, 0, size, size, radius)

        font = wx.Font(
            wx.FontInfo(max(10, int(size * 0.62))).Bold().Family(wx.FONTFAMILY_SWISS)
        )
        dc.SetFont(font)
        dc.SetTextForeground(_ICON_TEXT)
        text_width, text_height = dc.GetTextExtent("H")
        dc.DrawText("H", (size - text_width) // 2, (size - text_height) // 2 - 1)
    finally:
        dc.SelectObject(wx.NullBitmap)

    icon = wx.Icon()
    icon.CopyFromBitmap(bitmap)
    return icon


def _activate_window(window: wx.Window) -> None:
    """把窗口带到前台。

    `Raise()` 只改 z-order、不激活窗口，Windows 会继续把它压在其他前台窗口后面。
    用户右键托盘时进程刚拿到用户输入，这时请求前台是允许的。
    """
    if not _IS_WINDOWS or ctypes is None:
        return
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
        user32.SetForegroundWindow.restype = ctypes.c_bool
        user32.SetForegroundWindow(ctypes.c_void_p(window.GetHandle()))
    except Exception:
        logger.debug("激活窗口失败", exc_info=True)


class HanDeckTray(wx.adv.TaskBarIcon):
    """托盘图标 + 右键菜单。所有耗时/阻塞回调都丢到后台线程。"""

    def __init__(self, runtime: "AppRuntime", on_exit: Callable[[], None]):
        super().__init__()
        self.runtime = runtime
        self._on_exit = on_exit
        # wxGTK 的 TaskBarIcon 不是顶层 Frame；GNOME/Wayland 下没有顶层窗口时
        # MainLoop 会立即返回，表现为刚打印“托盘已就绪”就退出。保留一个不显示的
        # Frame 只用于撑住事件循环，Linux 不改变 Windows 的托盘生命周期。
        self._keepalive_frame: wx.Frame | None = None
        self._pair_window: wx.Frame | None = None
        self._update_window: wx.Frame | None = None
        self._about_dialog: wx.Dialog | None = None
        self._osd_window = None
        # 仅商店渠道按需创建的隐藏宿主窗口：为 WinRT StoreContext 提供合法本进程 HWND。
        self._hidden_owner: wx.Frame | None = None
        # 仅在确认「有可用更新」时缓存，无更新或失败不锁死缓存以便手动重查。
        self._pending_update: version_check.UpdateCheckResult | None = None
        self._checking_update = False
        self._update_lock = threading.Lock()
        self._update_stop = threading.Event()
        # 通知点下去该干什么：目前只有「更新」一种会响应点击。
        self._balloon_action: str | None = None
        self._last_ip = store.get_local_ipv4()
        self._last_signature: tuple | None = None
        self._sni = None
        self._legacy_tray_enabled = _IS_WINDOWS
        self._shutting_down = False

        if not _IS_WINDOWS:
            self._keepalive_frame = wx.Frame(
                None, title="HanDeck", style=wx.FRAME_NO_TASKBAR
            )
            self._keepalive_frame.Show(False)

        if _IS_WINDOWS:
            self.SetIcon(make_tray_icon(), self._tooltip_text())
        self.Bind(wx.adv.EVT_TASKBAR_BALLOON_CLICK, self._on_balloon_click)
        # 右键按下就先把窗口提上来：模态窗口会把托盘菜单拦住，
        # 但按下消息仍然到得了这里，用户至少能看到窗口。
        if _IS_WINDOWS:
            self.Bind(wx.adv.EVT_TASKBAR_RIGHT_DOWN, self._on_tray_right_down)

        # 5 秒巡检：IP 变化或设备名变化都要刷新 tooltip 与菜单。
        self._timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._on_tick, self._timer)
        self._timer.Start(5000)

        threading.Thread(
            target=self._startup_update_check, name="handeck-update-check", daemon=True
        ).start()
        if _IS_LINUX:
            self._start_linux_tray()

    # ------------------------------------------------------------------ #
    # 托盘基础
    # ------------------------------------------------------------------ #

    def _tooltip_text(self) -> str:
        return (
            f"HanDeck · {store.get_server_name()}\n"
            + i18n.t("服务地址：{addr}", addr=f"{self._last_ip}:{self.runtime.effective_port}")
        )

    def _tray_title(self) -> str:
        return f"HanDeck · {store.get_server_name()}"

    def _linux_menu_snapshot(self) -> dict:
        """DBusMenu 的纯数据快照：主线程生成，SNI 后台线程只读。"""
        current_pref = i18n.preference()
        return {
            "id": 0,
            "children": [
                {"id": 1, "label": store.get_server_name(), "enabled": False},
                {
                    "id": 2,
                    "label": i18n.t(
                        "服务地址：{addr}",
                        addr=f"{self._last_ip}:{self.runtime.effective_port}",
                    ),
                    "enabled": False,
                },
                {"id": 3, "label": i18n.t("配对新手机"), "command": "pair"},
                {
                    "id": 4,
                    "label": self._version_label(),
                    "command": "version",
                },
                {"id": 5, "type": "separator"},
                {"id": 6, "label": i18n.t("打开编辑器"), "command": "editor"},
                {
                    "id": 7,
                    "label": i18n.t("打开命令社区"),
                    "command": "community",
                },
                {"id": 8, "label": i18n.t("打开数据目录"), "command": "data_dir"},
                {"id": 9, "type": "separator"},
                {
                    "id": 10,
                    "label": i18n.t("语言"),
                    "children": [
                        {
                            "id": 11,
                            "label": i18n.t("跟随系统"),
                            "toggle_type": "radio",
                            "toggle_state": int(current_pref == i18n.PREF_SYSTEM),
                            "command": f"lang:{i18n.PREF_SYSTEM}",
                        },
                        {
                            "id": 12,
                            "label": "中文",
                            "toggle_type": "radio",
                            "toggle_state": int(current_pref == i18n.PREF_ZH),
                            "command": f"lang:{i18n.PREF_ZH}",
                        },
                        {
                            "id": 13,
                            "label": "English",
                            "toggle_type": "radio",
                            "toggle_state": int(current_pref == i18n.PREF_EN),
                            "command": f"lang:{i18n.PREF_EN}",
                        },
                    ],
                },
                {"id": 14, "label": i18n.t("关于"), "command": "about"},
                {"id": 15, "type": "separator"},
                {
                    "id": 16,
                    "label": i18n.t("开机自启动"),
                    "toggle_type": "checkmark",
                    "toggle_state": int(store.is_autostart_enabled()),
                    "command": "autostart",
                },
                {"id": 17, "label": i18n.t("退出 HanDeck"), "command": "exit"},
            ],
        }

    def _start_linux_tray(self) -> None:
        """优先启动 StatusNotifierItem；不可用时由回调退到 XEmbed。"""
        try:
            from gui.linux_status_notifier import LinuxStatusNotifier

            sizes = (16, 24, 32, 48, 64, 128)
            paths = [(size, icon_png(size)) for size in sizes]
            paths = [(size, path) for size, path in paths if path.is_file()]
            if not paths:
                raise FileNotFoundError("没有可用的托盘 PNG 图标")
            icon_name = str(icon_png(128).resolve()) if icon_png(128).is_file() else ""
            self._sni = LinuxStatusNotifier(
                icon_name=icon_name,
                icon_paths=paths,
                menu=self._linux_menu_snapshot(),
                title=self._tray_title(),
                tooltip=self._tooltip_text(),
                on_command=lambda command: wx.CallAfter(
                    self._on_linux_menu_command, command
                ),
                on_unavailable=lambda: wx.CallAfter(self._enable_legacy_tray),
            )
            self._sni.start()
        except Exception:
            logger.exception("Linux SNI 托盘初始化失败，改用 XEmbed 托盘")
            self._enable_legacy_tray()

    def _enable_legacy_tray(self) -> None:
        if self._shutting_down or self._legacy_tray_enabled or _IS_WINDOWS:
            return
        self._legacy_tray_enabled = True
        self._sni = None
        logger.info("Linux 会话不支持 StatusNotifierItem，改用 XEmbed 托盘")
        try:
            self.Bind(wx.adv.EVT_TASKBAR_LEFT_UP, self._on_legacy_tray_left_up)
            self.Bind(wx.adv.EVT_TASKBAR_RIGHT_DOWN, self._on_tray_right_down)
            self.Bind(wx.adv.EVT_TASKBAR_RIGHT_UP, self._on_legacy_tray_right_up)
            self.SetIcon(make_tray_icon(), self._tooltip_text())
        except Exception:
            logger.exception("XEmbed 托盘回退失败")

    def _refresh_tray_surface(self) -> None:
        """把最新 tooltip 和菜单状态推给当前托盘后端。"""
        if self._sni is not None:
            self._sni.update(
                menu=self._linux_menu_snapshot(),
                title=self._tray_title(),
                tooltip=self._tooltip_text(),
            )
        elif self._legacy_tray_enabled:
            self.SetIcon(make_tray_icon(), self._tooltip_text())

    def _on_linux_menu_command(self, command: str) -> None:
        if self._shutting_down:
            return
        self._surface_windows()
        if command == "pair":
            self._on_pair()
        elif command == "version":
            self._on_version_click()
        elif command == "editor":
            self._on_open_editor(None)
        elif command == "community":
            self._on_open_community(None)
        elif command == "data_dir":
            self._on_open_data_dir(None)
        elif command == "about":
            self._on_about(None)
        elif command == "autostart":
            self._set_autostart(not store.is_autostart_enabled())
        elif command.startswith("lang:"):
            self._on_set_language(command.split(":", 1)[1])
        elif command == "exit":
            self._on_exit()

    def _on_tick(self, _event: wx.TimerEvent) -> None:
        try:
            current_ip = store.get_local_ipv4()
            if current_ip != self._last_ip:
                self._last_ip = current_ip
                logger.info("检测到 IP 变化: %s", current_ip)
                threading.Thread(
                    target=self.runtime.refresh_network, name="handeck-ip-refresh", daemon=True
                ).start()
            signature = (
                current_ip,
                self.runtime.effective_port,
                store.get_server_name(),
            )
            if signature != self._last_signature:
                self._last_signature = signature
                self._refresh_tray_surface()
        except Exception:
            logger.exception("托盘巡检失败")

    # ------------------------------------------------------------------ #
    # 菜单
    # ------------------------------------------------------------------ #

    def CreatePopupMenu(self) -> wx.Menu:
        # 窗口提置由 EVT_TASKBAR_RIGHT_DOWN 统一做：Windows 上托盘菜单在右键
        # 抬起时才弹，按下时先提窗口更早一步；在这里再提一次是重复副作用。
        menu = wx.Menu()

        header = wx.MenuItem(menu, wx.ID_ANY, f"{store.get_server_name()}")
        header.Enable(False)
        menu.Append(header)

        address = wx.MenuItem(
            menu,
            wx.ID_ANY,
            i18n.t("服务地址：{addr}", addr=f"{self._last_ip}:{self.runtime.effective_port}"),
        )
        address.Enable(False)
        menu.Append(address)

        item_pair = menu.Append(_ID_PAIR, i18n.t("配对新手机"))
        self.Bind(wx.EVT_MENU, self._on_pair, item_pair)

        # 版本号：启动时已经查过，点一下就开更新窗口；没查到时才现查一次。
        item_version = menu.Append(_ID_VERSION, self._version_label())
        self.Bind(wx.EVT_MENU, self._on_version_click, item_version)

        menu.AppendSeparator()

        item_editor = menu.Append(_ID_EDITOR, i18n.t("打开编辑器"))
        self.Bind(wx.EVT_MENU, self._on_open_editor, item_editor)

        item_community = menu.Append(_ID_COMMUNITY, i18n.t("打开命令社区"))
        self.Bind(wx.EVT_MENU, self._on_open_community, item_community)

        item_dir = menu.Append(_ID_DATA_DIR, i18n.t("打开数据目录"))
        self.Bind(wx.EVT_MENU, self._on_open_data_dir, item_dir)

        menu.AppendSeparator()

        # 语言是单选：跟随系统 / 中文 / English。首启默认跟随系统。
        lang_menu = wx.Menu()
        current_pref = i18n.preference()
        for item_id, value, label in (
            (_ID_LANG_SYSTEM, i18n.PREF_SYSTEM, i18n.t("跟随系统")),
            (_ID_LANG_ZH, i18n.PREF_ZH, "中文"),
            (_ID_LANG_EN, i18n.PREF_EN, "English"),
        ):
            lang_item = lang_menu.AppendRadioItem(item_id, label)
            lang_item.Check(current_pref == value)
            self.Bind(
                wx.EVT_MENU,
                lambda _e, chosen=value: self._on_set_language(chosen),
                lang_item,
            )
        menu.AppendSubMenu(lang_menu, i18n.t("语言"))

        item_about = menu.Append(_ID_ABOUT, i18n.t("关于"))
        self.Bind(wx.EVT_MENU, self._on_about, item_about)

        menu.AppendSeparator()

        item_autostart = menu.AppendCheckItem(_ID_AUTOSTART, i18n.t("开机自启动"))
        item_autostart.Check(store.is_autostart_enabled())
        self.Bind(wx.EVT_MENU, self._on_toggle_autostart, item_autostart)

        item_exit = menu.Append(_ID_EXIT, i18n.t("退出 HanDeck"))
        self.Bind(wx.EVT_MENU, lambda _e: self._on_exit(), item_exit)

        return menu

    def _on_set_language(self, value: str) -> None:
        """切换界面语言：托盘自己立刻换，已经打开的窗口下次打开时才是新语言。"""
        i18n.set_preference(value)
        logger.info("界面语言切换为 %s", i18n.current())
        # 签名清掉，下一次巡检就会按新语言重刷 tooltip 与菜单。
        self._last_signature = None
        self._on_tick(None)  # type: ignore[arg-type]

    def _on_tray_right_down(self, event: wx.adv.TaskBarIconEvent) -> None:
        self._surface_windows()
        event.Skip()

    def _popup_legacy_menu(self) -> None:
        self._surface_windows()
        menu = self.CreatePopupMenu()
        try:
            self.PopupMenu(menu)
        finally:
            menu.Destroy()

    def _on_legacy_tray_left_up(self, _event: wx.adv.TaskBarIconEvent) -> None:
        self._popup_legacy_menu()

    def _on_legacy_tray_right_up(self, _event: wx.adv.TaskBarIconEvent) -> None:
        self._popup_legacy_menu()

    def _surface_windows(self) -> None:
        """把已经打开、可能被挡住的窗口提到最前。

        只做置顶和聚焦，不改窗口的模态、也不解除任何操作限制：
        模态对话框仍然只有它自己能响应，配对窗口的倒计时与关闭回调照常。

        「关于」是模态窗口，但它跑的是嵌套事件循环，托盘图标不受 `wx.Dialog`
        模态禁用约束，右键托盘时它仍然收得到右键消息 —— 所以它也在提置列表里。
        """
        for window in (self._pair_window, self._update_window, self._about_dialog):
            if window is None:
                continue
            try:
                if not window.IsShown():
                    continue
                if window.IsIconized():
                    window.Iconize(False)
                window.Raise()
                window.SetFocus()
                _activate_window(window)
            except Exception:
                logger.debug("提置窗口失败", exc_info=True)

    # ------------------------------------------------------------------ #
    # 版本更新
    # ------------------------------------------------------------------ #

    def _owner_hwnd(self) -> int:
        """为商店渠道按需创建隐藏顶层窗口并返回本进程 HWND（必须在 GUI 线程调用）。"""
        if not _IS_WINDOWS:
            return 0
        import msix_store

        if msix_store.detect_channel() != msix_store.CHANNEL_STORE:
            return 0
        if self._hidden_owner is None:
            self._hidden_owner = wx.Frame(
                None, title="HanDeck", style=wx.FRAME_NO_TASKBAR
            )
        try:
            return int(self._hidden_owner.GetHandle())
        except Exception:
            return 0

    def _version_label(self) -> str:
        return i18n.t("当前版本 {version}", version=f"v{store.SERVER_VERSION}")

    def _startup_update_check(self) -> None:
        """启动后查一次；有新版本就发系统通知，点通知才开更新窗口。"""
        if self._update_stop.wait(_UPDATE_FIRST_DELAY):
            return
        # 这 5 秒里用户可能已经点过版本号并拿到更新，别再查第二遍。
        if self._pending_update is not None:
            return
        self._check_update(notify=True)

    def _on_version_click(self, _event=None) -> None:
        """版本号入口：已知有更新直接开窗，其余情况实时重查一次。"""
        if self._pending_update is not None and self._pending_update.has_update:
            self._on_open_update()
            return
        self._check_update(notify=False)

    def _check_update(self, *, notify: bool) -> None:
        """按分发渠道查一次更新。网络/商店 RPC 丢后台线程，结果回 GUI 线程。"""
        with self._update_lock:
            if self._checking_update:
                return
            self._checking_update = True
        # `_startup_update_check` 从后台线程进来，创建隐藏 wx.Frame 必须在 GUI 线程。
        if wx.IsMainThread():
            self._spawn_update_worker(notify, self._owner_hwnd())
        else:
            wx.CallAfter(self._start_update_on_gui, notify)

    def _start_update_on_gui(self, notify: bool) -> None:
        if self._update_stop.is_set():
            with self._update_lock:
                self._checking_update = False
            return
        self._spawn_update_worker(notify, self._owner_hwnd())

    def _spawn_update_worker(self, notify: bool, hwnd: int) -> None:
        threading.Thread(
            target=self._check_update_worker,
            args=(notify, hwnd),
            name="handeck-update-check",
            daemon=True,
        ).start()

    def _check_update_worker(self, notify: bool, hwnd: int) -> None:
        result = version_check.check_update(
            store.SERVER_VERSION,
            allow_fallback_probe=notify,
            ui_call=wx.CallAfter,
            hwnd=hwnd,
        )
        if self._update_stop.is_set():
            with self._update_lock:
                self._checking_update = False
            return
        wx.CallAfter(self._on_update_result, result, notify)

    def _on_update_result(
        self, result: version_check.UpdateCheckResult, notify: bool
    ) -> None:
        with self._update_lock:
            self._checking_update = False
        if self._update_stop.is_set():
            return
        if result.status == version_check.STATUS_ERROR:
            logger.info("检查更新失败（%s），按无更新处理", result.channel)
            if not notify:
                if result.is_store:
                    if dialogs.ask_confirm(
                        i18n.t("无法自动获取微软商店更新状态，是否直接打开微软商店查看？"),
                        ok_label=i18n.t("打开微软商店"),
                    ):
                        version_check.open_store_page()
                else:
                    dialogs.show_warning(i18n.t("检查更新失败，请检查网络后再试。"))
            return

        if not result.has_update:
            self._pending_update = None
            if not notify:
                if result.is_store:
                    dialogs.show_info(
                        i18n.t(
                            "当前已是商店最新版本 {version}。",
                            version=f"v{store.SERVER_VERSION}",
                        )
                    )
                else:
                    dialogs.show_info(
                        i18n.t(
                            "当前已是最新版本 {version}。",
                            version=f"v{store.SERVER_VERSION}",
                        )
                    )
            return

        self._pending_update = result
        if result.is_store:
            logger.info(
                "微软商店发现有可用更新（当前 v%s，mandatory=%s，fallback=%s）",
                store.SERVER_VERSION,
                result.mandatory,
                result.fallback_probe,
            )
        else:
            logger.info(
                "发现有新版本 v%s（当前 v%s）", result.version, store.SERVER_VERSION
            )

        if notify:
            self._notify_update(result)
        else:
            self._on_open_update()

    def _notify_update(self, result: version_check.UpdateCheckResult) -> None:
        """Windows 原生通知：点一下开更新窗口。"""
        if result.is_store:
            title = (
                i18n.t("HanDeck 有重要更新可用")
                if result.mandatory
                else i18n.t("HanDeck 有新版本可用")
            )
            body = (
                i18n.t("检测到新版本发布，请打开微软商店确认更新。")
                if result.fallback_probe
                else i18n.t("微软商店已上架新版本，点击前往更新。")
            )
            self._balloon(title, body, msec=_UPDATE_BALLOON_MSEC, action="update")
            return

        version = str(result.version or "")
        self._balloon(
            i18n.t("HanDeck 更新 {version}", version=f"v{version}"),
            _release_summary(result.notes),
            msec=_UPDATE_BALLOON_MSEC,
            action="update",
        )

    def _on_balloon_click(self, _event) -> None:
        action = self._balloon_action
        self._balloon_action = None
        if action == "update":
            self._on_open_update()

    def _on_open_update(self, _event=None) -> None:
        """有更新：用 wx 窗口展示更新说明并跳转下载页或微软商店。"""
        pending = self._pending_update
        if not pending or not pending.has_update:
            return
        if self._update_window is not None:
            try:
                self._update_window.Raise()
                self._update_window.SetFocus()
                return
            except Exception:
                self._update_window = None

        from gui.update_window import UpdateWindow

        self._update_window = UpdateWindow(
            self._visible_top_window(), store.SERVER_VERSION, pending
        )
        self._update_window.Bind(wx.EVT_CLOSE, self._on_update_window_closed)
        self._update_window.Show()

    def _on_update_window_closed(self, event: wx.CloseEvent) -> None:
        event.Skip()
        self._update_window = None

    # ------------------------------------------------------------------ #
    # 菜单回调
    # ------------------------------------------------------------------ #

    def _start_pair_session(self, method: str) -> pairing.PairingSession:
        """开一次配对会话。窗口内切换扫码 / 口令也走这里，凭据口径只有一处。"""
        return pairing.start(
            method,
            ip=store.get_local_ipv4(),
            # 二维码 / 口令里必须放实际监听端口，否则 --port 临时覆盖时手机连不上。
            port=self.runtime.effective_port,
            name=store.get_server_name(),
            mac=store.get_mac_address(),
        )

    def _visible_top_window(self) -> wx.Window | None:
        top = wx.GetApp().GetTopWindow()
        if (
            top is None
            or top is self._hidden_owner
            or top is self._keepalive_frame
            or not top.IsShown()
        ):
            return None
        return top

    def _on_pair(self, _event=None) -> None:
        from gui.qr_window import PairingWindow

        try:
            session = self._start_pair_session("qr")
        except Exception:
            logger.exception("开启配对会话失败")
            dialogs.show_error(i18n.t("无法生成配对信息，请查看日志。"))
            return

        if self._pair_window is not None:
            try:
                self._pair_window.Close(True)
            except Exception:
                pass
            self._pair_window = None
        if self._hidden_owner is not None:
            try:
                self._hidden_owner.Destroy()
            except Exception:
                pass
            self._hidden_owner = None

        self._pair_window = PairingWindow(
            self._visible_top_window(), session, start_session=self._start_pair_session
        )
        self._pair_window.Bind(wx.EVT_CLOSE, self._on_pair_window_closed)
        self._pair_window.Show()

    def _on_pair_window_closed(self, event: wx.CloseEvent) -> None:
        event.Skip()
        self._pair_window = None
        pairing.invalidate()

    def notify_pairing(self, _device_id: str, device_name: str) -> None:
        """配对成功（由 ws_handler 通过 wx.CallAfter 调度到 GUI 线程）。

        `_device_id` 是配对回调契约的一部分（hook 固定传两个参数），这里用不到。
        """
        if self._pair_window is not None:
            try:
                self._pair_window.Close(True)
            except Exception:
                pass
            self._pair_window = None
        if self._hidden_owner is not None:
            try:
                self._hidden_owner.Destroy()
            except Exception:
                pass
            self._hidden_owner = None
        self._balloon(
            i18n.t("HanDeck 配对成功"),
            i18n.t("已与「{name}」完成配对", name=device_name),
        )
        self._on_tick(None)  # type: ignore[arg-type]

    def _notify_linux(self, title: str, text: str, warning: bool = False) -> None:
        """Linux 桌面通知交给 notify-send；工具缺失或服务失败只记 debug。"""
        if shutil.which("notify-send") is None:
            logger.debug("notify-send 不存在，跳过桌面通知")
            return
        env = os.environ.copy()
        env["LC_ALL"] = "C"
        safe_title = str(title).replace("\x00", "")
        safe_text = str(text).replace("\x00", "")

        def _run() -> None:
            urgency = "critical" if warning else "normal"
            try:
                result = subprocess.run(
                    [
                        "notify-send",
                        "--app-name=HanDeck",
                        f"--urgency={urgency}",
                        "--",
                        safe_title,
                        safe_text,
                    ],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=2.0,
                    start_new_session=True,
                    env=env,
                    check=False,
                )
                if result.returncode != 0:
                    logger.debug("notify-send 返回 %s", result.returncode)
            except (OSError, subprocess.SubprocessError) as exc:
                logger.debug("Linux 桌面通知失败: %s", exc)

        threading.Thread(target=_run, name="handeck-notify", daemon=True).start()

    def _balloon(
        self,
        title: str,
        text: str,
        *,
        msec: int = 4000,
        warning: bool = False,
        action: str | None = None,
    ) -> None:
        """任务栏气泡：Windows 走 ShowBalloon，Linux 走 notify-send。"""
        flags = wx.ICON_WARNING if warning else wx.ICON_INFORMATION
        if action is not None:
            self._balloon_action = action
        if not _IS_WINDOWS:
            self._notify_linux(title, text, warning=warning)
            return
        try:
            self.ShowBalloon(title, text, msec, flags)
        except Exception:
            logger.exception("任务栏气泡通知失败")

    def suggest_autostart(self) -> None:
        """首次启动提一嘴开机自启。

        不带 `action`：气泡动作槽只有一个（`_balloon_action`），启动 5 秒后的
        更新通知也在抢它，两条一起弹会让点击落到别的动作上。用户点这颗气泡只是
        关掉，真正的入口始终是托盘右键里的勾选项。
        """
        if _IS_WINDOWS:
            hint = i18n.t("右键托盘图标可以勾选「开机自启动」，下次开机它自己就起来了。")
        else:
            hint = i18n.t("点击托盘图标可以勾选「开机自启动」，下次开机它自己就起来了。")
        self._balloon(i18n.t("HanDeck 已在后台运行"), hint, msec=10000)

    def _on_pair_failed(self, reason: str) -> None:
        self._balloon(
            i18n.t("HanDeck 配对新设备"),
            i18n.t("配对失败：{reason}", reason=reason),
            warning=True,
        )

    def _on_open_editor(self, _event) -> None:
        """打开本机浏览器编辑器。

        配置界面在 `/editor`（只在 127.0.0.1 可访问），能画圆角卡片、图标网格和
        实时手机预览。原来的 wxPython 三页编辑器已经删除：那套控件做不出这个效果，
        留着只会变成没人维护的死代码。
        """
        import webbrowser

        port = self.runtime.effective_port
        try:
            webbrowser.open(f"http://127.0.0.1:{port}/editor")
        except Exception:
            logger.exception("打开编辑器失败")
            dialogs.show_error(
                i18n.t(
                    "打不开浏览器，请手动访问 {url}",
                    url=f"http://127.0.0.1:{port}/editor",
                )
            )

    def _on_open_community(self, _event) -> None:
        """打开指令社区：配好的卡片导出成一段 JSON 贴上去，别人的复制回来导入。"""
        import webbrowser

        url = store.get_community_url()
        try:
            webbrowser.open(url)
        except Exception:
            logger.exception("打开命令社区失败")
            dialogs.show_error(i18n.t("打不开浏览器，社区地址：{url}", url=url))

    def _on_toggle_autostart(self, event: wx.CommandEvent) -> None:
        self._set_autostart(bool(event.IsChecked()))

    def _set_autostart(self, enable: bool) -> None:
        if store.set_autostart(enable):
            self._balloon(
                "HanDeck",
                i18n.t("已开启开机自启动") if enable else i18n.t("已关闭开机自启动"),
            )
        elif _IS_WINDOWS and store.in_package():
            # 商店版的自启开关在系统设置里，应用改不动时只能把人指到那儿。
            dialogs.show_error(
                i18n.t("Windows 没有接受这次改动，请到「设置 → 应用 → 启动」里手动设置。")
            )
        elif _IS_WINDOWS:
            dialogs.show_error(i18n.t("写入注册表失败，可能被安全软件拦截。"))
        else:
            dialogs.show_error(
                i18n.t("写入桌面自启动文件失败，请检查自启动目录的权限。")
            )
        self._refresh_tray_surface()
        self._on_tick(None)  # type: ignore[arg-type]

    def _open_data_dir_linux(self) -> None:
        opened = False
        executable = shutil.which("xdg-open")
        if executable is not None:
            try:
                result = subprocess.run(
                    [executable, store.DATA_DIR],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=3.0,
                    start_new_session=True,
                    check=False,
                )
                opened = result.returncode == 0
            except (OSError, subprocess.SubprocessError) as exc:
                logger.debug("xdg-open 打开数据目录失败: %s", exc)
        if opened:
            return
        logger.info("无法打开数据目录，向用户显示路径: %s", store.DATA_DIR)
        try:
            wx.CallAfter(
                dialogs.show_info, i18n.t("数据目录：{path}", path=store.DATA_DIR)
            )
        except Exception:
            logger.debug("显示数据目录路径失败", exc_info=True)

    def _on_open_data_dir(self, _event) -> None:
        if not _IS_WINDOWS:
            threading.Thread(
                target=self._open_data_dir_linux,
                name="handeck-open-data-dir",
                daemon=True,
            ).start()
            return
        try:
            os.startfile(store.DATA_DIR)  # noqa: S606 - 打开资源管理器
        except OSError:
            logger.exception("打开数据目录失败")
            dialogs.show_info(i18n.t("数据目录：{path}", path=store.DATA_DIR))

    def _on_about(self, _event) -> None:
        """关于窗口：版本、版权、联系方式和平台可用的可点击徽章。"""
        from gui.about_window import AboutDialog

        if self._about_dialog is not None:
            try:
                self._about_dialog.Raise()
                self._about_dialog.SetFocus()
                return
            except Exception:
                self._about_dialog = None

        dialog = AboutDialog(
            self._visible_top_window(),
            store.SERVER_VERSION,
            store_url=version_check.STORE_URL if _IS_WINDOWS else None,
        )
        self._about_dialog = dialog
        try:
            dialog.ShowModal()
        finally:
            self._about_dialog = None
            dialog.Destroy()

    def show_osd(self, kind: str, value: int, muted: bool = False) -> None:
        """在 Linux GUI 线程展示音量/亮度浮层 OSD（仅桌面 D-Bus OSD 不可用时调用）。"""
        if self._shutting_down or _IS_WINDOWS:
            return
        try:
            if self._osd_window is None:
                from gui.osd_window import LinuxOsdWindow

                self._osd_window = LinuxOsdWindow(self._keepalive_frame)
            self._osd_window.show_osd(kind, value, muted=muted)
        except Exception:
            logger.debug("展示内置 OSD 浮层失败", exc_info=True)

    # ------------------------------------------------------------------ #
    # 生命周期
    # ------------------------------------------------------------------ #

    def shutdown(self) -> None:
        self._shutting_down = True
        self._update_stop.set()
        if self._osd_window is not None:
            try:
                self._osd_window.shutdown()
            except Exception:
                pass
            self._osd_window = None
        if self._sni is not None:
            try:
                self._sni.stop()
            except Exception:
                logger.debug("停止 StatusNotifierItem 失败", exc_info=True)
            self._sni = None
        if self._about_dialog is not None:
            try:
                self._about_dialog.EndModal(wx.ID_CANCEL)
            except Exception:
                pass
            self._about_dialog = None
        if self._update_window is not None:
            try:
                self._update_window.Close(True)
            except Exception:
                pass
            self._update_window = None
        if self._pair_window is not None:
            try:
                self._pair_window.Close(True)
            except Exception:
                pass
            self._pair_window = None
        if self._hidden_owner is not None:
            try:
                self._hidden_owner.Destroy()
            except Exception:
                pass
            self._hidden_owner = None
        try:
            pairing.invalidate()
        except Exception:
            pass
        try:
            self._timer.Stop()
        except Exception:
            pass
        try:
            self.RemoveIcon()
        except Exception:
            pass
        try:
            self.Destroy()
        except Exception:
            pass
        if self._keepalive_frame is not None:
            try:
                self._keepalive_frame.Destroy()
            except Exception:
                pass
            self._keepalive_frame = None
