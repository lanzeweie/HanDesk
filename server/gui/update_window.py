"""更新窗口（非模态 wx.Frame，和配对窗口同一套外观）。

按渠道展示与跳转：
- GitHub 渠道：正文是最新 release 的更新说明；Windows 另给微软商店入口，Linux 只保留 GitHub。
- 微软商店渠道：隐藏 GitHub 下载入口（避免误装绿色包造成双实例冲突），主按钮直接拉起本机微软商店客户端。

程序自己不下载、不安装。
"""

from __future__ import annotations

import logging
import sys
import webbrowser

import wx

import version_check
from gui import dialogs, theme
from gui.dialogs import AccentButton, BaseFrame
from version_check import DOWNLOAD_URL, STORE_URL, UpdateCheckResult

import i18n

logger = logging.getLogger(__name__)

_IS_WINDOWS = sys.platform == "win32"


class UpdateWindow(BaseFrame):
    def __init__(
        self,
        parent: wx.Window | None,
        current: str,
        release: UpdateCheckResult | dict,
    ):
        is_store = isinstance(release, UpdateCheckResult) and release.is_store
        if isinstance(release, UpdateCheckResult):
            latest = str(release.version or "")
            notes_text = release.notes
            download_url = str(release.url or DOWNLOAD_URL)
            mandatory = release.mandatory
            fallback_probe = release.fallback_probe
        else:
            latest = str(release.get("version") or "")
            notes_text = str(release.get("notes") or "")
            download_url = str(release.get("url") or DOWNLOAD_URL)
            mandatory = False
            fallback_probe = False

        window_size = (440, 280) if is_store else (460, 520)
        super().__init__(parent, i18n.t("HanDeck · 版本更新"), window_size)
        self._download_url = download_url
        self.SetMinSize((400, 240) if is_store else (420, 400))

        panel = theme.style_panel(wx.Panel(self))
        root = wx.BoxSizer(wx.VERTICAL)

        if is_store:
            heading_text = (
                i18n.t("微软商店有重要更新可用")
                if mandatory
                else i18n.t("微软商店有新版本可用")
            )
        else:
            heading_text = i18n.t("新版本 {version}", version=f"v{latest}")

        heading = wx.StaticText(panel, label=heading_text)
        theme.style_text(heading, size=15, bold=True)
        root.Add(heading, 0, wx.BOTTOM, theme.dp(self, 4))

        current_label = wx.StaticText(
            panel, label=i18n.t("当前 {version}", version=f"v{current}")
        )
        theme.style_text(current_label, size=9, colour=theme.SUBTLE)
        root.Add(current_label, 0, wx.BOTTOM, theme.dp(self, 12))

        if is_store:
            if fallback_probe:
                body_text = i18n.t(
                    "检测到 HanDeck 已发布新版本。本机当前无法自动查询商店状态，请打开微软商店确认是否已上架。"
                )
            elif mandatory:
                body_text = i18n.t(
                    "微软商店已发布重要更新，建议尽快安装。在商店点击更新后，HanDeck 会自动关闭以完成升级。"
                )
            else:
                body_text = i18n.t(
                    "微软商店已发布新版本。在商店点击更新后，HanDeck 会自动关闭以完成升级。"
                )
        else:
            body_text = notes_text or i18n.t("这个版本没有写更新说明。")

        notes = wx.TextCtrl(
            panel,
            value=body_text,
            style=wx.TE_MULTILINE | wx.TE_READONLY | wx.BORDER_NONE,
        )
        notes.SetBackgroundColour(theme.BG)
        notes.SetFont(theme.ui_font(10))
        notes.SetForegroundColour(theme.TEXT)
        root.Add(notes, 1, wx.EXPAND | wx.BOTTOM, theme.dp(self, 12))

        buttons = wx.BoxSizer(wx.HORIZONTAL)
        buttons.AddStretchSpacer(1)
        if is_store:
            open_store = AccentButton(panel, i18n.t("打开微软商店更新"))
            close_btn = AccentButton(panel, i18n.t("关闭"), variant="ghost")
            buttons.Add(open_store, 0, wx.RIGHT, theme.dp(self, 8))
            buttons.Add(close_btn, 0)
            open_store.Bind(wx.EVT_BUTTON, lambda _event: self._open_store())
            close_btn.Bind(wx.EVT_BUTTON, lambda _event: self.Close())
        else:
            download = AccentButton(panel, i18n.t("前往 GitHub 下载"))
            download.Bind(wx.EVT_BUTTON, lambda _event: self._open(self._download_url))
            if _IS_WINDOWS:
                store_button = AccentButton(panel, i18n.t("微软商店"), variant="ghost")
                buttons.Add(download, 0, wx.RIGHT, theme.dp(self, 8))
                buttons.Add(store_button, 0)
                store_button.Bind(wx.EVT_BUTTON, lambda _event: self._open(STORE_URL))
            else:
                buttons.Add(download, 0)
        root.Add(buttons, 0, wx.EXPAND)

        outer = wx.BoxSizer(wx.VERTICAL)
        outer.Add(root, 1, wx.EXPAND | wx.ALL, theme.dp(self, 20))
        panel.SetSizer(outer)

    # ------------------------------------------------------------------ #

    def _open_store(self) -> None:
        if not version_check.open_store_page():
            dialogs.show_error(i18n.t("打不开浏览器，地址：{url}", url=STORE_URL), parent=self)

    def _open(self, url: str) -> None:
        try:
            webbrowser.open(url)
        except Exception:
            logger.exception("打开浏览器失败")
            dialogs.show_error(i18n.t("打不开浏览器，地址：{url}", url=url), parent=self)
