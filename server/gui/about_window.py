"""关于窗口（模态 wx.Dialog）。

托盘右键「关于」打开：应用图标、版本、版权与联系方式（邮箱、QQ 群），底部
GitHub 徽章固定显示；Windows 额外显示微软商店徽章。所有样式取自 `gui.theme`。
"""

from __future__ import annotations

import wx

from gui import theme
from gui.dialogs import AccentButton, LinkBadge
from gui.icons import icon_png

import i18n

_ICON_SIZE = 64
_GITHUB_URL = "https://github.com/lanzeweie/HanDesk"
_WINDOW_SIZE = (380, 420)


class AboutDialog(wx.Dialog):
    def __init__(
        self,
        parent: wx.Window | None,
        version: str,
        *,
        store_url: str | None = None,
    ) -> None:
        super().__init__(
            parent, title=i18n.t("关于 HanDeck · 涵涵轻控"), style=wx.DEFAULT_DIALOG_STYLE
        )
        theme.style_window(self)
        theme.apply_caption_colours(self, background=theme.BG)

        root = wx.BoxSizer(wx.VERTICAL)
        pad = theme.dp(self, 26)

        icon = self._build_icon()
        if icon is not None:
            root.Add(icon, 0, wx.ALIGN_CENTER_HORIZONTAL | wx.TOP, pad)

        name = wx.StaticText(self, label="HanDeck")
        theme.style_text(name, size=18, bold=True)
        root.Add(name, 0, wx.ALIGN_CENTER_HORIZONTAL | wx.TOP, theme.dp(self, 12))

        version_label = wx.StaticText(self, label=f"v{version}")
        theme.style_text(version_label, size=9.5, colour=theme.SUBTLE)
        root.Add(version_label, 0, wx.ALIGN_CENTER_HORIZONTAL | wx.TOP, theme.dp(self, 2))

        copyright_label = wx.StaticText(self, label=i18n.t("版权所有 © 涵涵大王"))
        theme.style_text(copyright_label, size=10)
        root.Add(
            copyright_label,
            0,
            wx.ALIGN_CENTER_HORIZONTAL | wx.TOP,
            theme.dp(self, 20),
        )

        contact = wx.FlexGridSizer(
            cols=2,
            vgap=theme.dp(self, 6),
            hgap=theme.dp(self, 10),
        )
        email_label = wx.StaticText(self, label=i18n.t("联系邮箱"))
        theme.style_text(email_label, size=9.5, colour=theme.SUBTLE)
        contact.Add(email_label, 0, wx.ALIGN_TOP)

        email = wx.StaticText(self, label="lanzeweie@foxmail.com")
        theme.style_text(email, size=9.5, colour=theme.SUBTLE)
        contact.Add(email, 0)

        qq_label = wx.StaticText(self, label=i18n.t("QQ群"))
        theme.style_text(qq_label, size=9.5, colour=theme.SUBTLE)
        contact.Add(qq_label, 0, wx.ALIGN_TOP)

        qq = wx.StaticText(self, label="821473246")
        theme.style_text(qq, size=9.5, colour=theme.SUBTLE)
        contact.Add(qq, 0)

        root.Add(contact, 0, wx.ALIGN_CENTER_HORIZONTAL | wx.TOP, theme.dp(self, 8))

        store_link = str(store_url or "").strip()
        badges = wx.BoxSizer(wx.HORIZONTAL)
        badges.Add(
            LinkBadge(self, "GitHub", _GITHUB_URL),
            0,
            wx.RIGHT if store_link else 0,
            theme.dp(self, 10) if store_link else 0,
        )
        if store_link:
            badges.Add(LinkBadge(self, i18n.t("微软商店"), store_link), 0)
        root.Add(
            badges,
            0,
            wx.ALIGN_CENTER_HORIZONTAL | wx.TOP,
            theme.dp(self, 20),
        )

        root.AddStretchSpacer(1)

        close = AccentButton(self, i18n.t("关闭"))
        close.Bind(wx.EVT_BUTTON, self._on_close)
        root.Add(close, 0, wx.ALIGN_CENTER_HORIZONTAL | wx.BOTTOM, pad)

        self.SetSizer(root)
        size = self.FromDIP(wx.Size(*_WINDOW_SIZE))
        self.SetMinSize(size)
        self.SetSize(size)
        self.CentreOnScreen()

        self.Bind(wx.EVT_CHAR_HOOK, self._on_char)
        self.Bind(wx.EVT_CLOSE, self._on_close)

    # ------------------------------------------------------------------ #

    def _build_icon(self) -> wx.StaticBitmap | None:
        path = icon_png(128)
        if not path.is_file():
            return None
        image = wx.Image(str(path), wx.BITMAP_TYPE_PNG)
        if not image.IsOk():
            return None
        pixels = theme.dp(self, _ICON_SIZE)
        image = image.Scale(pixels, pixels, wx.IMAGE_QUALITY_HIGH)
        return wx.StaticBitmap(self, bitmap=wx.Bitmap(image))

    def _on_char(self, event: wx.KeyEvent) -> None:
        if event.GetKeyCode() == wx.WXK_ESCAPE:
            self.EndModal(wx.ID_OK)
            return
        event.Skip()

    def _on_close(self, _event: wx.Event) -> None:
        self.EndModal(wx.ID_OK)
