"""配对窗口（非模态 wx.Frame）。

一个窗口两个视图：顶部两个胶囊切换「扫码」与「口令」，扫码放二维码、口令放 6 个
数字格。切换视图会重开一次会话，旧凭据立刻作废 —— 同一时刻只有一份凭据能换来授权。
窗口存活 60 秒，倒计时结束自动关闭并作废会话。

外观是浅灰底 + 白色圆角卡片，圆角与进度条都用 `wx.GraphicsContext` 自绘抗锯齿，
不引入位图资源，也不依赖新依赖。
"""

from __future__ import annotations

import io
import logging
from typing import Callable

import wx

from auth.pairing import PairingSession
from gui import theme
from gui.dialogs import BaseFrame, RoundedPanel

import i18n

logger = logging.getLogger(__name__)

# 以下都是逻辑像素，实际尺寸经 theme.dp() 按当前屏幕 DPI 换算。
_QR_PIXELS = 250  # 二维码设计边长；白卡上限 = 它 + 两侧 _QR_CARD_PADDING
_QR_CARD_PADDING = 16  # 白卡与二维码之间的留白
_WINDOW_WIDTH = 400
_WINDOW_HEIGHT = 540
_SCREEN_MARGIN = 12  # 窗口与屏幕边缘至少留出的空隙
_SEG_WIDTH = 240
_SEG_HEIGHT = 34
_SEG_INSET = 3  # 选中段与轨道之间的留白
_DIGIT_WIDTH = 46
_DIGIT_HEIGHT = 60
_DIGIT_GAP = 8
_DIGIT_SPLIT_GAP = 14  # 第 3、4 位之间额外拉开的距离
_PILL_WIDTH = 200
_PILL_HEIGHT = 30
_BAR_WIDTH = 200
_BAR_HEIGHT = 3

# 手机端安装包地址：GitHub 的 latest 恒链，永远指向最新 release，发新版不用改这里；
# 代价是资产名必须固定，所以指向构建产物一直沿用的 app-arm64-v8a-release.apk。
_RELEASE_ASSET_URL = (
    "https://github.com/lanzeweie/HanDesk-client"
    "/releases/latest/download/app-arm64-v8a-release.apk"
)
_GH_PROXY = "https://gh-proxy.org/"


def download_url() -> str:
    """中文界面走 gh 代理，非中文直连 GitHub。

    语言是「人在墙内、直连 GitHub 会卡」最省事的近似：中文界面基本等于国内网络。
    """
    if i18n.is_english():
        return _RELEASE_ASSET_URL
    return f"{_GH_PROXY}{_RELEASE_ASSET_URL}"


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


class _Segmented(wx.Control):
    """胶囊切换（扫码 / 口令 / 下载）。

    选中段是强调色实底 + 白字，未选中段只有淡色文字：状态只靠底色表达，
    不描边、不阴影。
    """

    def __init__(
        self,
        parent: wx.Window,
        options: list[tuple[str, str]],
        *,
        selected: str,
        size: tuple[int, int],
        radius: int,
        font: wx.Font,
        on_change: Callable[[str], None],
        backdrop: str = theme.SURFACE,
    ) -> None:
        super().__init__(parent, style=wx.BORDER_NONE, size=wx.Size(*size))
        self._options = options
        self._selected = selected
        self._radius = radius
        self._font = font
        self._on_change = on_change
        self._backdrop = backdrop
        self._hover = -1
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.SetBackgroundColour(backdrop)
        self.SetFont(font)
        self.SetMinSize(wx.Size(*size))
        self.SetInitialSize(wx.Size(*size))
        self.SetCursor(wx.Cursor(wx.CURSOR_HAND))
        self.Bind(wx.EVT_PAINT, self._on_paint)
        self.Bind(wx.EVT_LEFT_UP, self._on_left_up)
        self.Bind(wx.EVT_MOTION, self._on_motion)
        self.Bind(wx.EVT_LEAVE_WINDOW, self._on_leave)

    def SetSelected(self, value: str) -> None:
        if value == self._selected:
            return
        self._selected = value
        self.Refresh()

    def _segment_at(self, x: int) -> int:
        count = len(self._options)
        span = self.GetSize().width / float(count)
        index = int(x / span) if span > 0 else 0
        return max(0, min(index, count - 1))

    def _on_paint(self, _event: wx.PaintEvent) -> None:
        dc = wx.PaintDC(self)
        width, height = self.GetSize()
        dc.SetBackground(wx.Brush(self._backdrop))
        dc.Clear()
        gc = wx.GraphicsContext.Create(dc)
        if gc is None:
            return

        gc.SetPen(wx.TRANSPARENT_PEN)
        gc.SetBrush(wx.Brush(theme.BORDER_SOFT))
        gc.DrawRoundedRectangle(0, 0, width, height, self._radius)

        span = width / float(len(self._options))
        inset = theme.dp(self, _SEG_INSET)
        for index, (value, label) in enumerate(self._options):
            left = index * span
            if value == self._selected:
                gc.SetBrush(wx.Brush(theme.ACCENT))
                gc.DrawRoundedRectangle(
                    left + inset,
                    inset,
                    span - inset * 2,
                    height - inset * 2,
                    (height - inset * 2) / 2.0,
                )
                ink = theme.BG
            else:
                ink = theme.TEXT if index == self._hover else theme.SUBTLE

            gc.SetFont(self._font, ink)
            text_width, text_height = gc.GetTextExtent(label)
            gc.DrawText(
                label,
                left + (span - text_width) / 2.0,
                (height - text_height) / 2.0,
            )

    def _on_motion(self, event: wx.MouseEvent) -> None:
        index = self._segment_at(event.GetX())
        if index != self._hover:
            self._hover = index
            self.Refresh()
        event.Skip()

    def _on_leave(self, _event: wx.MouseEvent) -> None:
        if self._hover != -1:
            self._hover = -1
            self.Refresh()

    def _on_left_up(self, event: wx.MouseEvent) -> None:
        value = self._options[self._segment_at(event.GetX())][0]
        if value != self._selected:
            self._on_change(value)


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


class _QrCard(wx.Control):
    """白卡 + 居中二维码，尺寸全交给 sizer，缩放留到 paint 时按实际像素算。

    高 DPI 下 sizer 报的 best size 和真实物理像素对不上，靠 best size 反推会把码
    一路压到看不清，所以这里一个 best size 都不读：卡最多长到设计尺寸，空间不够
    才跟着短边缩；卡片会让出全部剩余空间，屏幕再矮也不会把下面的倒计时挤出去。
    """

    def __init__(
        self,
        parent: wx.Window,
        image: wx.Image,
        *,
        radius: int,
        padding: int,
        max_side: int,
        fill: str,
        border: str,
        backdrop: str = theme.SURFACE,
    ) -> None:
        super().__init__(parent, style=wx.BORDER_NONE)
        self._image = image
        self._radius = radius
        self._padding = padding
        self._max_side = max_side
        self._fill = fill
        self._border = border
        self._backdrop = backdrop
        self._bitmap: wx.Bitmap | None = None
        self._bitmap_edge = 0
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.SetBackgroundColour(backdrop)
        self.Bind(wx.EVT_PAINT, self._on_paint)
        self.Bind(wx.EVT_SIZE, self._on_size)

    def _square(self) -> tuple[int, int, int]:
        """返回居中正方形的边长与左上角：卡最多长到设计尺寸，装不下才跟着短边缩。"""
        width, height = self.GetSize()
        if width <= 0 or height <= 0:
            return 0, 0, 0
        side = min(width, height, self._max_side)
        return side, (width - side) // 2, (height - side) // 2

    def _scaled_bitmap(self, edge: int) -> wx.Bitmap:
        """二维码是纯黑白像素，必须邻近插值：平滑插值会在模块边缘糊出灰边。"""
        edge = max(edge, 1)
        if self._bitmap is None or edge != self._bitmap_edge:
            self._bitmap = wx.Bitmap(
                self._image.Scale(edge, edge, wx.IMAGE_QUALITY_NEAREST)
            )
            self._bitmap_edge = edge
        return self._bitmap

    def _on_size(self, event: wx.SizeEvent) -> None:
        self.Refresh()
        event.Skip()

    def _on_paint(self, _event: wx.PaintEvent) -> None:
        dc = wx.PaintDC(self)
        dc.SetBackground(wx.Brush(self._backdrop))
        dc.Clear()

        side, left, top = self._square()
        if side < 2:
            return

        # 圆角半径不能超过边长的一半，否则极小尺寸下 GDI+ 会拿非法半径去画。
        radius = min(self._radius, (side - 1.0) / 2.0)
        gc = wx.GraphicsContext.Create(dc)
        if gc is not None:
            gc.SetBrush(wx.Brush(self._fill))
            gc.SetPen(wx.Pen(self._border, 1))
            gc.DrawRoundedRectangle(
                left + 0.5, top + 0.5, side - 1.0, side - 1.0, radius
            )
            # 位图要走回 GDI 画：GDI+ 缩放会插值糊边，二维码糊了就扫不动。
            del gc

        edge = side - self._padding * 2
        if edge <= 0:
            return
        dc.DrawBitmap(
            self._scaled_bitmap(edge), left + self._padding, top + self._padding, False
        )


class PairingWindow(BaseFrame):
    def __init__(
        self,
        parent: wx.Window | None,
        session: PairingSession,
        *,
        start_session: Callable[[str], PairingSession],
    ) -> None:
        super().__init__(
            parent,
            i18n.t("HanDeck · 添加手机"),
            (_WINDOW_WIDTH, _WINDOW_HEIGHT),
            resizable=False,
            background=theme.SURFACE,
        )
        self.session = session
        # 当前看的是哪一页：qr / pin 对应一次配对会话，download 只是安装包下载码。
        self._view = session.method
        # 切换视图要换一份新凭据：会话由调用方（托盘）开，窗口只管显示。
        self._start_session = start_session
        self._total_seconds = max(session.remaining, 1)
        self._preferred_height = theme.dp(self, _WINDOW_HEIGHT)

        # 构造参数按物理像素给了初值，这里再按逻辑尺寸换算，避免高缩放下挤成一团。
        self.SetClientSize(self.FromDIP(wx.Size(_WINDOW_WIDTH, _WINDOW_HEIGHT)))
        self.CentreOnScreen()

        panel = theme.style_panel(wx.Panel(self), colour=theme.SURFACE)
        self._panel = panel
        root = wx.BoxSizer(wx.VERTICAL)
        pad = theme.dp(self, 28)

        self._segments = _Segmented(
            panel,
            [
                ("qr", i18n.t("扫码")),
                ("pin", i18n.t("口令")),
                ("download", i18n.t("下载")),
            ],
            selected=self._view,
            size=(theme.dp(self, _SEG_WIDTH), theme.dp(self, _SEG_HEIGHT)),
            radius=theme.dp(self, _SEG_HEIGHT) // 2,
            font=theme.ui_font(10, bold=True),
            on_change=self._on_switch,
        )
        root.Add(self._segments, 0, wx.ALIGN_CENTER_HORIZONTAL | wx.TOP, pad)

        # 内容区吃掉剩余高度，切页时窗口尺寸不动。
        self._body = wx.BoxSizer(wx.VERTICAL)
        root.Add(self._body, 1, wx.EXPAND)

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
        root.AddSpacer(theme.dp(self, 12))
        root.Add(self._pill, 0, wx.ALIGN_CENTER_HORIZONTAL)
        root.Add(self._bar, 0, wx.ALIGN_CENTER_HORIZONTAL | wx.TOP, theme.dp(self, 8))
        root.AddSpacer(pad)

        panel.SetSizer(root)
        self._build_body()
        self._fit_to_screen()
        self._refresh_countdown()

        self._timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._on_tick, self._timer)
        self._timer.Start(1000)
        self.Bind(wx.EVT_CLOSE, self._on_close)

    # ------------------------------------------------------------------ #
    # 内容区
    # ------------------------------------------------------------------ #

    def _build_body(self) -> None:
        """按当前页重画内容区。

        旧控件整块丢掉重画：二维码要按新 URL 重新生成，口令格也要换成新的 6 位数字，
        留着旧控件只会把两页的凭据混在一个窗口里。
        """
        self._body.Clear(delete_windows=True)
        if self._view == "qr":
            self._build_qr_content(self._panel, self._body)
        elif self._view == "pin":
            # 口令页内容高度固定，上下留白把它顶到中间。
            self._body.AddStretchSpacer(1)
            self._build_pin_content(self._panel, self._body)
            self._body.AddStretchSpacer(1)
        else:
            self._build_download_content(self._panel, self._body)
        self._panel.Layout()

    def _build_qr_content(self, panel: wx.Window, root: wx.BoxSizer) -> None:
        heading = wx.StaticText(panel, label=i18n.t("用手机相机扫这张码"))
        theme.style_text(
            heading, size=15, colour=theme.TEXT, bold=True, background=theme.SURFACE
        )
        root.Add(heading, 0, wx.ALIGN_CENTER_HORIZONTAL | wx.TOP, theme.dp(self, 16))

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

        self._add_qr_card(panel, root, self.session.qr_url or "")

    def _add_qr_card(self, panel: wx.Window, root: wx.BoxSizer, text: str) -> None:
        """把 text 编成二维码塞进白卡。生成失败就写一行错误，不让窗口跟着崩。

        卡片吃满 body 的剩余高度，但白卡自己封顶在设计尺寸：窗口再高也不会被撑大，
        再矮也只是卡跟着缩，不会再出现「溢出就压码」那套反推。
        """
        try:
            from auth.pairing import qr_png_bytes

            image = wx.Image(io.BytesIO(qr_png_bytes(text)))
            if not image.IsOk():
                raise ValueError("二维码图片解码失败")
            pad = theme.dp(self, _QR_CARD_PADDING)
            card: wx.Window = _QrCard(
                panel,
                image,
                radius=theme.dp(self, 16),
                padding=pad,
                max_side=pad * 2 + theme.dp(self, _QR_PIXELS),
                fill=theme.BG,
                border=theme.BORDER_SOFT,
                backdrop=theme.SURFACE,
            )
        except Exception:
            logger.exception("生成二维码失败")
            card = RoundedPanel(
                panel,
                radius=theme.dp(self, 16),
                fill=theme.BG,
                border=theme.BORDER_SOFT,
                backdrop=theme.SURFACE,
            )
            inner = wx.BoxSizer(wx.VERTICAL)
            error = wx.StaticText(card, label=i18n.t("二维码生成失败，请查看日志"))
            theme.style_text(error, size=9.5, colour=theme.DANGER, background=theme.BG)
            inner.Add(error, 0, wx.ALL, theme.dp(self, _QR_CARD_PADDING))
            card.SetSizerAndFit(inner)
            root.Add(card, 0, wx.ALIGN_CENTER_HORIZONTAL | wx.TOP, theme.dp(self, 20))
            return

        root.Add(card, 1, wx.EXPAND | wx.TOP, theme.dp(self, 20))

    def _build_pin_content(self, panel: wx.Window, root: wx.BoxSizer) -> None:
        heading = wx.StaticText(panel, label=i18n.t("在手机上输入这 6 位数字"))
        theme.style_text(
            heading, size=15, colour=theme.TEXT, bold=True, background=theme.SURFACE
        )
        root.Add(heading, 0, wx.ALIGN_CENTER_HORIZONTAL)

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

    def _build_download_content(self, panel: wx.Window, root: wx.BoxSizer) -> None:
        heading = wx.StaticText(panel, label=i18n.t("用手机扫码下载手机端"))
        theme.style_text(
            heading, size=15, colour=theme.TEXT, bold=True, background=theme.SURFACE
        )
        root.Add(heading, 0, wx.ALIGN_CENTER_HORIZONTAL | wx.TOP, theme.dp(self, 16))

        subtitle = wx.StaticText(
            panel,
            label=i18n.t("安卓 64 位安装包"),
            style=wx.ALIGN_CENTER_HORIZONTAL,
        )
        theme.style_text(
            subtitle, size=9.5, colour=theme.SUBTLE, background=theme.SURFACE
        )
        root.Add(
            subtitle,
            0,
            wx.ALIGN_CENTER_HORIZONTAL | wx.TOP,
            theme.dp(self, 6),
        )

        self._add_qr_card(panel, root, download_url())

    def _on_switch(self, view: str) -> None:
        """换一页：扫码 / 口令换一份新凭据，下载页不动会话。"""
        if view == self._view:
            return

        if view == "download":
            # 下载码是固定地址，不随会话过期：不重开会话，也不让 60 秒倒计时把窗口关了。
            self._view = view
            self._segments.SetSelected(view)
            self._set_countdown_visible(False)
            self._build_body()
            self._panel.Layout()
            return

        try:
            session = self._start_session(view)
        except Exception:
            logger.exception("切换配对方式失败")
            return

        self._view = view
        self.session = session
        self._total_seconds = max(session.remaining, 1)
        self._segments.SetSelected(view)
        self._set_countdown_visible(True)
        self._build_body()
        self._refresh_countdown()

    def _set_countdown_visible(self, visible: bool) -> None:
        self._pill.Show(visible)
        self._bar.Show(visible)
        self._panel.Layout()

    # ------------------------------------------------------------------ #
    # 尺寸自适应
    # ------------------------------------------------------------------ #

    def _work_area(self) -> wx.Rect:
        """窗口所在显示器的可用区域，已经扣掉任务栏。"""
        index = wx.Display.GetFromWindow(self)
        if not 0 <= index < wx.Display.GetCount():
            index = 0
        return wx.Display(index).GetClientArea()

    def _fit_to_screen(self) -> None:
        """窗口就用设计尺寸，装不下的空间由二维码卡自己让出来。

        高缩放下字体和边距一起放大，如果窗口跟着内容长高就会比设计稿大一圈。
        所以窗口尺寸只取设计值（屏幕实在放不下时才收），剩余高度交给二维码卡
        按实际像素自绘铺满。
        """
        work = self._work_area()
        margin = theme.dp(self, _SCREEN_MARGIN)
        chrome = max(self.GetSize().height - self.GetClientSize().height, 0)
        width = min(
            theme.dp(self, _WINDOW_WIDTH),
            max(work.width - margin * 2, theme.dp(self, 200)),
        )
        height = min(
            self._preferred_height,
            max(work.height - chrome - margin, theme.dp(self, 200)),
        )

        self.SetClientSize(wx.Size(width, height))
        self._panel.SetSize(self.GetClientSize())
        self._panel.Layout()
        self.CentreOnScreen()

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
        if self._view == "download":
            return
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
