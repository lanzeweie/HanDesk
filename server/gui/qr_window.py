"""配对窗口（非模态 wx.Frame）。

扫码模式放一张二维码，口令模式放 6 位数字：两种都不用再让用户抄随机码。
窗口存活 60 秒，倒计时结束自动关闭并作废会话 —— 一次配对只换一次授权。
"""

from __future__ import annotations

import io
import logging

import wx

from auth.pairing import PairingSession
from gui.icons import app_icon

logger = logging.getLogger(__name__)

_QR_PIXELS = 260


class PairingWindow(wx.Frame):
    def __init__(self, parent: wx.Window | None, session: PairingSession):
        is_qr = session.method == "qr"
        super().__init__(
            parent,
            title="HanDeck · 添加手机" if is_qr else "HanDeck · 6 位口令",
            size=(360, 460 if is_qr else 340),
            style=wx.DEFAULT_FRAME_STYLE,
        )
        self.session = session
        self.SetMinSize((340, 320))
        icon = app_icon()
        if icon is not None:
            self.SetIcon(icon)
        self.SetFont(wx.Font(wx.FontInfo(10).Family(wx.FONTFAMILY_SWISS)))

        panel = wx.Panel(self)
        panel.SetBackgroundColour(wx.Colour(245, 246, 248))
        root = wx.BoxSizer(wx.VERTICAL)
        section = self._build_qr_section(panel) if is_qr else self._build_pin_section(panel)
        root.Add(section, 1, wx.EXPAND | wx.ALL, 18)

        self._countdown = wx.StaticText(panel, label="")
        self._countdown.SetForegroundColour(wx.Colour(134, 140, 152))
        self._countdown.SetFont(wx.Font(wx.FontInfo(9)))
        root.Add(self._countdown, 0, wx.ALIGN_CENTER | wx.BOTTOM, 12)

        panel.SetSizer(root)
        self._refresh_countdown()
        self.CentreOnScreen()

        self._timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._on_tick, self._timer)
        self._timer.Start(1000)
        self.Bind(wx.EVT_CLOSE, self._on_close)

    # ------------------------------------------------------------------ #

    def _build_qr_section(self, panel: wx.Panel) -> wx.Sizer:
        sizer = wx.BoxSizer(wx.VERTICAL)

        heading = wx.StaticText(panel, label="用手机相机扫这张码")
        heading.SetFont(wx.Font(wx.FontInfo(13).Bold().Family(wx.FONTFAMILY_SWISS)))
        sizer.Add(heading, 0, wx.ALIGN_CENTER | wx.BOTTOM, 4)

        hint = wx.StaticText(panel, label="手机上点「添加电脑」，把这个码扫进去就行")
        hint.SetForegroundColour(wx.Colour(134, 140, 152))
        hint.SetFont(wx.Font(wx.FontInfo(9)))
        sizer.Add(hint, 0, wx.ALIGN_CENTER | wx.BOTTOM, 14)

        try:
            from auth.pairing import qr_png_bytes

            image = wx.Image(io.BytesIO(qr_png_bytes(self.session.qr_url or "")))
            if not image.IsOk():
                raise ValueError("二维码图片解码失败")
            image = image.Scale(_QR_PIXELS, _QR_PIXELS, wx.IMAGE_QUALITY_HIGH)
            bitmap = wx.StaticBitmap(panel, bitmap=wx.Bitmap(image))
            bitmap.SetBackgroundColour(wx.Colour(255, 255, 255))
            sizer.Add(bitmap, 0, wx.ALIGN_CENTER)
        except Exception:
            logger.exception("生成二维码失败")
            error = wx.StaticText(panel, label="二维码生成失败，请查看日志")
            error.SetForegroundColour(wx.Colour(214, 69, 69))
            sizer.Add(error, 0, wx.ALIGN_CENTER)

        return sizer

    def _build_pin_section(self, panel: wx.Panel) -> wx.Sizer:
        sizer = wx.BoxSizer(wx.VERTICAL)

        heading = wx.StaticText(panel, label="在手机上输入这 6 位数字")
        heading.SetFont(wx.Font(wx.FontInfo(13).Bold().Family(wx.FONTFAMILY_SWISS)))
        sizer.Add(heading, 0, wx.ALIGN_CENTER | wx.BOTTOM, 14)

        pin = wx.StaticText(panel, label=self.session.pin or "------")
        pin.SetFont(wx.Font(wx.FontInfo(30).Bold().Family(wx.FONTFAMILY_SWISS)))
        pin.SetForegroundColour(wx.Colour(13, 132, 255))
        sizer.Add(pin, 0, wx.ALIGN_CENTER | wx.BOTTOM, 14)

        explain = wx.StaticText(panel, label="手机和电脑在同一个 Wi-Fi 下，输错 3 次这张口令就作废")
        explain.SetForegroundColour(wx.Colour(134, 140, 152))
        explain.SetFont(wx.Font(wx.FontInfo(9)))
        sizer.Add(explain, 0, wx.ALIGN_CENTER)

        return sizer

    # ------------------------------------------------------------------ #

    def _refresh_countdown(self) -> None:
        label = "这张码" if self.session.method == "qr" else "这串口令"
        self._countdown.SetLabel(f"{label} {self.session.remaining} 秒后失效")
        self.Layout()

    def _on_tick(self, _event: wx.TimerEvent) -> None:
        if self.session.expired:
            self.Close(True)
            return
        self._refresh_countdown()

    def _on_close(self, event: wx.CloseEvent) -> None:
        try:
            self._timer.Stop()
        except Exception:
            pass
        event.Skip()
