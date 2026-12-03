"""更新窗口（非模态 wx.Frame，和配对窗口同一套外观）。

只负责展示与跳转：正文是 GitHub 最新 release 的更新说明，两个按钮分别打开
GitHub 最新 release 页面和微软商店页面。程序自己不下载、不安装。
"""

from __future__ import annotations

import logging
import webbrowser

import wx

from gui import dialogs, theme
from gui.dialogs import AccentButton, BaseFrame
from version_check import DOWNLOAD_URL, STORE_URL

import i18n

logger = logging.getLogger(__name__)


class UpdateWindow(BaseFrame):
    def __init__(self, parent: wx.Window | None, current: str, release: dict):
        latest = str(release.get("version") or "")
        super().__init__(parent, i18n.t("HanDeck · 版本更新"), (460, 520))
        self._download_url = str(release.get("url") or DOWNLOAD_URL)
        self.SetMinSize((420, 400))

        panel = theme.style_panel(wx.Panel(self))
        root = wx.BoxSizer(wx.VERTICAL)

        heading = wx.StaticText(panel, label=i18n.t("新版本 {version}", version=f"v{latest}"))
        theme.style_text(heading, size=15, bold=True)
        root.Add(heading, 0, wx.BOTTOM, theme.dp(self, 4))

        current_label = wx.StaticText(
            panel, label=i18n.t("当前 {version}", version=f"v{current}")
        )
        theme.style_text(current_label, size=9, colour=theme.SUBTLE)
        root.Add(current_label, 0, wx.BOTTOM, theme.dp(self, 12))

        notes = wx.TextCtrl(
            panel,
            value=str(release.get("notes") or i18n.t("这个版本没有写更新说明。")),
            style=wx.TE_MULTILINE | wx.TE_READONLY | wx.BORDER_NONE,
        )
        notes.SetBackgroundColour(theme.BG)
        notes.SetFont(theme.ui_font(10))
        notes.SetForegroundColour(theme.TEXT)
        root.Add(notes, 1, wx.EXPAND | wx.BOTTOM, theme.dp(self, 12))

        download = AccentButton(panel, i18n.t("前往 GitHub 下载"))
        store_button = AccentButton(panel, i18n.t("微软商店"), variant="ghost")
        buttons = wx.BoxSizer(wx.HORIZONTAL)
        buttons.AddStretchSpacer(1)
        buttons.Add(download, 0, wx.RIGHT, theme.dp(self, 8))
        buttons.Add(store_button, 0)
        root.Add(buttons, 0, wx.EXPAND)

        outer = wx.BoxSizer(wx.VERTICAL)
        outer.Add(root, 1, wx.EXPAND | wx.ALL, theme.dp(self, 20))
        panel.SetSizer(outer)

        download.Bind(wx.EVT_BUTTON, lambda _event: self._open(self._download_url))
        store_button.Bind(wx.EVT_BUTTON, lambda _event: self._open(STORE_URL))

    # ------------------------------------------------------------------ #

    def _open(self, url: str) -> None:
        try:
            webbrowser.open(url)
        except Exception:
            logger.exception("打开浏览器失败")
            dialogs.show_error(i18n.t("打不开浏览器，地址：{url}", url=url), parent=self)
