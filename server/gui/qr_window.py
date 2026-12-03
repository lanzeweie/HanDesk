"""配对窗口（非模态 wx.Frame）。

扫码模式放一张二维码，口令模式放 6 个数字格：两种都不用再让用户抄随机码。
窗口存活 60 秒，倒计时结束自动关闭并作废会话 —— 一次配对只换一次授权。

外观是浅灰底 + 白色圆角卡片，圆角与进度条都用 `wx.GraphicsContext` 自绘抗锯齿，
不引入位图资源，也不依赖新依赖。
"""

from __future__ import annotations

import io
import logging

import wx

from auth.pairing import PairingSession
from gui import theme
from gui.dialogs import BaseFrame, RoundedPanel

import i18n

logger = logging.getLogger(__name__)

# 以下都是逻辑像素，实际尺寸经 theme.dp() 按当前屏幕 DPI 换算。
_QR_PIXELS = 260
_QR_CARD_PADDING = 16
_WINDOW_WIDTH = 400
_QR_WINDOW_HEIGHT = 500
_PIN_WINDOW_HEIGHT = 340
_DIGIT_WIDTH = 46
_DIGIT_HEIGHT = 60
_DIGIT_GAP = 8
_DIGIT_SPLIT_GAP = 14  # 第 3、4 位之间额外拉开的距离
_PILL_WIDTH = 200
_PILL_HEIGHT = 30
_BAR_WIDTH = 200
_BAR_HEIGHT = 3


class _Badge(wx.Control):
    """自绘圆角块 + 居中文字：口令数字格和倒计时胶囊共用。"""

    def __init__(
        self,
        parent: wx.Window,
        text: str,
        *,
        size: tuple[int, int],
        radius: int,
        font: wx.Font,
        ink: str,
        fill: str,
        border: str | None = None,
        backdrop: str = theme.SURFACE,
    ) -> None:
        # wx.BORDER_NONE 是 0x200000 标志位，不写就等于吃默认的 2px 系统边框。
        super().__init__(parent, style=wx.BORDER_NONE, size=wx.Size(*size))
        self._text = text
        self._radius = radius
        self._font = font
        self._ink = ink
        self._fill = fill
        self._border = border
        self._backdrop = backdrop
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.SetBackgroundColour(backdrop)
        self.SetFont(font)
        self.SetMinSize(wx.Size(*size))
        self.SetInitialSize(wx.Size(*size))
        self.Bind(wx.EVT_PAINT, self._on_paint)

    def SetText(self, text: str) -> None:
        self._text = text
        self.Refresh()

    def _on_paint(self, _event: wx.PaintEvent) -> None:
        dc = wx.PaintDC(self)
        width, height = self.GetSize()
        # 先用 GDI 铺满客户区：GraphicsContext 的矩形边缘是抗锯齿半透明的，
        # 直接画会漏出控件底层，四周出现一圈灰边。
        dc.SetBackground(wx.Brush(self._backdrop))
        dc.Clear()
        gc = wx.GraphicsContext.Create(dc)
        if gc is None:
            return

        gc.SetBrush(wx.Brush(self._fill))
        if self._border:
            gc.SetPen(wx.Pen(self._border, 1))
        else:
            gc.SetPen(wx.TRANSPARENT_PEN)
        gc.DrawRoundedRectangle(0.5, 0.5, width - 1.0, height - 1.0, self._radius)

        gc.SetFont(self._font, self._ink)
        text_width, text_height = gc.GetTextExtent(self._text)
        gc.DrawText(
            self._text,
            (width - text_width) / 2.0,
            (height - text_height) / 2.0,
        )


class _ThinBar(wx.Control):
    """极细的圆角倒计时进度条。"""

    def __init__(
        self,
        parent: wx.Window,
        *,
        size: tuple[int, int],
        track: str,
        fill: str,
        backdrop: str = theme.SURFACE,
    ) -> None:
        super().__init__(parent, style=wx.BORDER_NONE, size=wx.Size(*size))
        self._track = track
        self._fill = fill
        self._backdrop = backdrop
        self._fraction = 1.0
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.SetBackgroundColour(backdrop)
        self.SetMinSize(wx.Size(*size))
        self.SetInitialSize(wx.Size(*size))
        self.Bind(wx.EVT_PAINT, self._on_paint)

    def SetFraction(self, fraction: float) -> None:
        fraction = max(0.0, min(1.0, fraction))
        if abs(fraction - self._fraction) < 0.002:
            return
        self._fraction = fraction
        self.Refresh()

    def _on_paint(self, _event: wx.PaintEvent) -> None:
        dc = wx.PaintDC(self)
        width, height = self.GetSize()
        dc.SetBackground(wx.Brush(self._backdrop))
        dc.Clear()
        gc = wx.GraphicsContext.Create(dc)
        if gc is None:
            return

        radius = height / 2.0
        gc.SetBrush(wx.Brush(self._track))
        gc.SetPen(wx.TRANSPARENT_PEN)
        gc.DrawRoundedRectangle(0, 0, width, height, radius)

        filled = width * self._fraction
        if filled <= 0:
            return
        gc.SetBrush(wx.Brush(self._fill))
        gc.DrawRoundedRectangle(0, 0, max(filled, float(height)), height, radius)


class PairingWindow(BaseFrame):
    def __init__(self, parent: wx.Window | None, session: PairingSession):
        is_qr = session.method == "qr"
        height = _QR_WINDOW_HEIGHT if is_qr else _PIN_WINDOW_HEIGHT
        super().__init__(
            parent,
            i18n.t("HanDeck · 添加手机") if is_qr else i18n.t("HanDeck · 6 位口令"),
            (_WINDOW_WIDTH, height),
            resizable=False,
            background=theme.SURFACE,
        )
        self.session = session
        self._total_seconds = max(session.remaining, 1)

        # 构造参数按物理像素给了初值，这里再按逻辑尺寸换算，避免高缩放下挤成一团。
        self.SetClientSize(self.FromDIP(wx.Size(_WINDOW_WIDTH, height)))
        self.CentreOnScreen()

        panel = theme.style_panel(wx.Panel(self), colour=theme.SURFACE)
        root = wx.BoxSizer(wx.VERTICAL)
        pad = theme.dp(self, 28)

        if is_qr:
            self._build_qr_content(panel, root, pad)
        else:
            self._build_pin_content(panel, root, pad)

        self._pill = _Badge(
            panel,
            "",
            size=(theme.dp(self, _PILL_WIDTH), theme.dp(self, _PILL_HEIGHT)),
            radius=theme.dp(self, _PILL_HEIGHT) // 2,
            font=theme.ui_font(9),
            ink=theme.SUBTLE,
            fill=theme.BORDER_SOFT,
        )
        self._bar = _ThinBar(
            panel,
            size=(theme.dp(self, _BAR_WIDTH), theme.dp(self, _BAR_HEIGHT)),
            track=theme.BORDER,
            fill=theme.ACCENT,
        )
        root.AddStretchSpacer(1)
        root.Add(self._pill, 0, wx.ALIGN_CENTER_HORIZONTAL)
        root.Add(self._bar, 0, wx.ALIGN_CENTER_HORIZONTAL | wx.TOP, theme.dp(self, 8))
        root.AddSpacer(pad)

        panel.SetSizer(root)
        self._refresh_countdown()

        self._timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._on_tick, self._timer)
        self._timer.Start(1000)
        self.Bind(wx.EVT_CLOSE, self._on_close)

    # ------------------------------------------------------------------ #

    def _build_qr_content(
        self, panel: wx.Panel, root: wx.BoxSizer, pad: int
    ) -> None:
        heading = wx.StaticText(panel, label=i18n.t("用手机相机扫这张码"))
        theme.style_text(
            heading, size=15, colour=theme.TEXT, bold=True, background=theme.SURFACE
        )
        root.Add(heading, 0, wx.ALIGN_CENTER_HORIZONTAL | wx.TOP, pad)

        subtitle = wx.StaticText(
            panel,
            label=i18n.t("手机上点「添加电脑」，把这个码扫进去就行"),
            style=wx.ALIGN_CENTER_HORIZONTAL,
        )
        theme.style_text(
            subtitle, size=9.5, colour=theme.SUBTLE, background=theme.SURFACE
        )
        subtitle.Wrap(theme.dp(self, 320))
        root.Add(
            subtitle,
            0,
            wx.ALIGN_CENTER_HORIZONTAL | wx.TOP,
            theme.dp(self, 6),
        )

        card = RoundedPanel(
            panel,
            radius=theme.dp(self, 16),
            fill=theme.BG,
            border=theme.BORDER_SOFT,
            backdrop=theme.SURFACE,
        )
        card_inner = wx.BoxSizer(wx.VERTICAL)
        try:
            from auth.pairing import qr_png_bytes

            image = wx.Image(io.BytesIO(qr_png_bytes(self.session.qr_url or "")))
            if not image.IsOk():
                raise ValueError("二维码图片解码失败")
            pixels = theme.dp(self, _QR_PIXELS)
            # 二维码是纯黑白像素，必须用邻近插值：平滑插值会在模块边缘糊出灰边，扫不出来。
            image = image.Scale(pixels, pixels, wx.IMAGE_QUALITY_NEAREST)
            bitmap = wx.StaticBitmap(card, bitmap=wx.Bitmap(image))
            bitmap.SetBackgroundColour(theme.BG)
            card_inner.Add(bitmap, 0, wx.ALL, theme.dp(self, _QR_CARD_PADDING))
        except Exception:
            logger.exception("生成二维码失败")
            error = wx.StaticText(card, label=i18n.t("二维码生成失败，请查看日志"))
            theme.style_text(error, size=9.5, colour=theme.DANGER, background=theme.BG)
            card_inner.Add(error, 0, wx.ALL, theme.dp(self, _QR_CARD_PADDING))

        card.SetSizerAndFit(card_inner)
        root.Add(
            card,
            0,
            wx.ALIGN_CENTER_HORIZONTAL | wx.TOP,
            theme.dp(self, 22),
        )

    def _build_pin_content(
        self, panel: wx.Panel, root: wx.BoxSizer, pad: int
    ) -> None:
        heading = wx.StaticText(panel, label=i18n.t("在手机上输入这 6 位数字"))
        theme.style_text(
            heading, size=15, colour=theme.TEXT, bold=True, background=theme.SURFACE
        )
        root.Add(heading, 0, wx.ALIGN_CENTER_HORIZONTAL | wx.TOP, pad)

        digits = (self.session.pin or "------")[:6]
        row = wx.BoxSizer(wx.HORIZONTAL)
        for index, digit in enumerate(digits):
            if index == 3:
                row.AddSpacer(theme.dp(self, _DIGIT_GAP + _DIGIT_SPLIT_GAP))
            elif index > 0:
                row.AddSpacer(theme.dp(self, _DIGIT_GAP))
            row.Add(
                _Badge(
                    panel,
                    digit,
                    size=(
                        theme.dp(self, _DIGIT_WIDTH),
                        theme.dp(self, _DIGIT_HEIGHT),
                    ),
                    radius=theme.dp(self, 10),
                    font=theme.ui_font(20, bold=True),
                    ink=theme.TEXT,
                    fill=theme.BG,
                    border=theme.BORDER,
                ),
                0,
                wx.ALIGN_CENTER_VERTICAL,
            )
        root.Add(row, 0, wx.ALIGN_CENTER_HORIZONTAL | wx.TOP, theme.dp(self, 24))

        explain = wx.StaticText(
            panel,
            label=i18n.t("手机和电脑在同一个 Wi-Fi 下，输错 3 次这张口令就作废"),
            style=wx.ALIGN_CENTER_HORIZONTAL,
        )
        theme.style_text(
            explain, size=9, colour=theme.SUBTLE, background=theme.SURFACE
        )
        explain.Wrap(theme.dp(self, 320))
        root.Add(
            explain,
            0,
            wx.ALIGN_CENTER_HORIZONTAL | wx.TOP,
            theme.dp(self, 20),
        )

    # ------------------------------------------------------------------ #

    def _refresh_countdown(self) -> None:
        remaining = self.session.remaining
        if self.session.method == "qr":
            text = i18n.t("这张码 {seconds} 秒后失效", seconds=remaining)
        else:
            text = i18n.t("这串口令 {seconds} 秒后失效", seconds=remaining)
        self._pill.SetText(text)
        self._bar.SetFraction(remaining / self._total_seconds)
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
