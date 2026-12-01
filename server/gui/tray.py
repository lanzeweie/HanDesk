"""系统托盘（wx.adv.TaskBarIcon）。

托盘是本进程唯一常驻的可见入口：显示设备名 / 服务地址 / 在线设备数，
提供配对、编辑器、开机自启动、退出。图标用内置的 `server/assets/handeck.ico`，
文件缺失时才退回在内存里手绘。
"""

from __future__ import annotations

import logging
import os
import threading
from typing import TYPE_CHECKING, Callable

import wx
import wx.adv

from auth import pairing
from config import store
from gui.icons import app_icon

if TYPE_CHECKING:  # pragma: no cover
    from main import AppRuntime

logger = logging.getLogger(__name__)

_ID_PAIR_QR = wx.NewIdRef()
_ID_PAIR_PIN = wx.NewIdRef()
_ID_EDITOR = wx.NewIdRef()
_ID_COMMUNITY = wx.NewIdRef()
_ID_AUTOSTART = wx.NewIdRef()
_ID_DATA_DIR = wx.NewIdRef()
_ID_EXIT = wx.NewIdRef()

_ICON_COLOR = wx.Colour(13, 132, 255)
_ICON_TEXT = wx.Colour(255, 255, 255)


def make_tray_icon(size: int = 32) -> wx.Icon:
    """托盘图标：内置真实图标，取不到才手绘一个圆角蓝底白 H。"""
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


class HanDeckTray(wx.adv.TaskBarIcon):
    """托盘图标 + 右键菜单。所有耗时/阻塞回调都丢到后台线程。"""

    def __init__(self, runtime: "AppRuntime", on_exit: Callable[[], None]):
        super().__init__()
        self.runtime = runtime
        self._on_exit = on_exit
        self._pair_window: wx.Window | None = None
        self._last_ip = store.get_local_ipv4()
        self._last_signature: tuple | None = None

        self.SetIcon(make_tray_icon(), self._tooltip_text())
        self.Bind(wx.adv.EVT_TASKBAR_LEFT_DCLICK, self._on_open_editor)

        # 5 秒巡检：IP 变化或设备上下线都要刷新 tooltip 与菜单。
        self._timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._on_tick, self._timer)
        self._timer.Start(5000)

    # ------------------------------------------------------------------ #
    # 托盘基础
    # ------------------------------------------------------------------ #

    def _tooltip_text(self) -> str:
        online = len(self.runtime.online_device_ids())
        return (
            f"HanDeck · {store.get_server_name()}\n"
            f"服务地址：{self._last_ip}:{self.runtime.effective_port}\n"
            f"在线设备：{online} 台"
        )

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
                len(self.runtime.online_device_ids()),
                store.get_server_name(),
                store.is_autostart_enabled(),
            )
            if signature != self._last_signature:
                self._last_signature = signature
                self.SetIcon(make_tray_icon(), self._tooltip_text())
        except Exception:
            logger.exception("托盘巡检失败")

    # ------------------------------------------------------------------ #
    # 菜单
    # ------------------------------------------------------------------ #

    def CreatePopupMenu(self) -> wx.Menu:
        menu = wx.Menu()

        online = self.runtime.online_device_ids()
        header = wx.MenuItem(menu, wx.ID_ANY, f"{store.get_server_name()}")
        header.Enable(False)
        menu.Append(header)

        address = wx.MenuItem(
            menu, wx.ID_ANY, f"服务地址：{self._last_ip}:{self.runtime.effective_port}"
        )
        address.Enable(False)
        menu.Append(address)

        online_item = wx.MenuItem(menu, wx.ID_ANY, f"在线设备：{len(online)} 台")
        online_item.Enable(False)
        menu.Append(online_item)

        menu.AppendSeparator()

        item_pair_qr = menu.Append(_ID_PAIR_QR, "配对新手机（扫码）")
        item_pair_pin = menu.Append(_ID_PAIR_PIN, "配对新手机（6 位口令）")
        self.Bind(wx.EVT_MENU, lambda e: self._on_pair("qr"), item_pair_qr)
        self.Bind(wx.EVT_MENU, lambda e: self._on_pair("pin"), item_pair_pin)

        menu.AppendSeparator()

        item_editor = menu.Append(_ID_EDITOR, "打开编辑器")
        self.Bind(wx.EVT_MENU, self._on_open_editor, item_editor)

        item_community = menu.Append(_ID_COMMUNITY, "打开命令社区")
        self.Bind(wx.EVT_MENU, self._on_open_community, item_community)

        item_autostart = menu.AppendCheckItem(_ID_AUTOSTART, "开机自启动")
        item_autostart.Check(store.is_autostart_enabled())
        self.Bind(wx.EVT_MENU, self._on_toggle_autostart, item_autostart)

        item_dir = menu.Append(_ID_DATA_DIR, "打开数据目录")
        self.Bind(wx.EVT_MENU, self._on_open_data_dir, item_dir)

        menu.AppendSeparator()

        item_exit = menu.Append(_ID_EXIT, "退出 HanDeck")
        self.Bind(wx.EVT_MENU, lambda e: self._on_exit(), item_exit)

        return menu

    # ------------------------------------------------------------------ #
    # 菜单回调
    # ------------------------------------------------------------------ #

    def _on_pair(self, method: str) -> None:
        from gui.qr_window import PairingWindow

        try:
            session = pairing.start(
                method,
                ip=store.get_local_ipv4(),
                # 二维码 / 口令里必须放实际监听端口，否则 --port 临时覆盖时手机连不上。
                port=self.runtime.effective_port,
                name=store.get_server_name(),
                mac=store.get_mac_address(),
            )
        except Exception:
            logger.exception("开启配对会话失败")
            wx.MessageBox("无法生成配对信息，请查看日志。", "HanDeck", wx.ICON_ERROR)
            return

        if self._pair_window is not None:
            try:
                self._pair_window.Close(True)
            except Exception:
                pass
            self._pair_window = None

        self._pair_window = PairingWindow(wx.GetApp().GetTopWindow(), session)
        self._pair_window.Bind(wx.EVT_CLOSE, self._on_pair_window_closed)
        self._pair_window.Show()

    def _on_pair_window_closed(self, event: wx.CloseEvent) -> None:
        event.Skip()
        self._pair_window = None
        pairing.invalidate()

    def notify_pairing(self, device_id: str, device_name: str) -> None:
        """配对成功（由 ws_handler 通过 wx.CallAfter 调度到 GUI 线程）。"""
        if self._pair_window is not None:
            try:
                self._pair_window.Close(True)
            except Exception:
                pass
            self._pair_window = None
        self._balloon("HanDeck 配对成功", f"已与「{device_name}」完成配对")
        self._on_tick(None)  # type: ignore[arg-type]

    def _balloon(self, title: str, text: str, warning: bool = False) -> None:
        """任务栏气泡。

        `ShowBalloon(title, text, msec, flags)` —— 第三个位置参数是毫秒不是图标，
        flags 用 `wx.ICON_INFORMATION` / `wx.ICON_WARNING`（`wx.adv` 下没有 ICON_*）。
        """
        flags = wx.ICON_WARNING if warning else wx.ICON_INFORMATION
        try:
            self.ShowBalloon(title, text, 4000, flags)
        except Exception:
            logger.exception("任务栏气泡通知失败")

    def _on_pair_failed(self, reason: str) -> None:
        self._balloon("HanDeck 配对新设备", f"配对失败：{reason}", warning=True)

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
            wx.MessageBox(
                f"打不开浏览器，请手动访问 http://127.0.0.1:{port}/editor",
                "HanDeck",
                wx.ICON_ERROR,
            )

    def _on_open_community(self, _event) -> None:
        """打开指令社区：配好的卡片导出成一段 JSON 贴上去，别人的复制回来导入。"""
        import webbrowser

        url = store.get_community_url()
        try:
            webbrowser.open(url)
        except Exception:
            logger.exception("打开命令社区失败")
            wx.MessageBox(f"打不开浏览器，社区地址：{url}", "HanDeck", wx.ICON_ERROR)

    def _on_toggle_autostart(self, event: wx.CommandEvent) -> None:
        enable = bool(event.IsChecked())
        if store.set_autostart(enable):
            self._balloon("HanDeck", "已开启开机自启动" if enable else "已关闭开机自启动")
        else:
            wx.MessageBox("写入注册表失败，可能被安全软件拦截。", "HanDeck", wx.ICON_ERROR)
        self._on_tick(None)  # type: ignore[arg-type]

    def _on_open_data_dir(self, _event) -> None:
        try:
            os.startfile(store.DATA_DIR)  # noqa: S606 - 打开资源管理器
        except OSError:
            logger.exception("打开数据目录失败")
            wx.MessageBox(f"数据目录：{store.DATA_DIR}", "HanDeck", wx.ICON_INFORMATION)

    # ------------------------------------------------------------------ #
    # 生命周期
    # ------------------------------------------------------------------ #

    def shutdown(self) -> None:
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
