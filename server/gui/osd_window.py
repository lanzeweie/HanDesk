"""Linux 桌面音量 / 亮度浮层 OSD（GNOME Adwaita 风格圆角胶囊）。

当桌面自身的 D-Bus OSD 接口不可用或被权限拒绝（例如 GNOME 45+/51 限制外部进程调用
`org.gnome.Shell.ShowOSD`）时，在主屏底部居中弹出无焦点圆角半透明胶囊浮层，
实时响应手机端滑动，1.6 秒无操作后自动隐藏。所有方法必须在 GUI 线程调用。
"""

from __future__ import annotations

import logging
import math

import wx

logger = logging.getLogger(__name__)

_WIDTH = 264
_HEIGHT = 54
_RADIUS = 27
_BOTTOM_MARGIN = 112
_AUTO_HIDE_MS = 1600
_ALPHA = 232

_BG_COLOR = wx.Colour(34, 34, 38)
_BORDER_COLOR = wx.Colour(74, 74, 82)
_TRACK_COLOR = wx.Colour(72, 72, 80)
_FILL_COLOR = wx.Colour(242, 242, 246)
_MUTED_COLOR = wx.Colour(148, 148, 158)
_TEXT_COLOR = wx.Colour(238, 238, 242)


class LinuxOsdWindow(wx.Frame):
    """无焦点、置顶、圆角半透明的底部胶囊 OSD。"""

    def __init__(self, parent: wx.Window | None = None):
        style = (
            wx.FRAME_SHAPED
            | wx.STAY_ON_TOP
            | wx.FRAME_NO_TASKBAR
            | wx.BORDER_NONE
            | wx.FRAME_TOOL_WINDOW
        )
        super().__init__(parent, title="HanDeck OSD", style=style)
        self._kind = "volume"
        self._value = 0
        self._muted = False
        self._font = wx.Font(
            wx.FontInfo(10).Bold().Family(wx.FONTFAMILY_SWISS)
        )

        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.SetSize((_WIDTH, _HEIGHT))
        self._apply_shape()
        if self.CanSetTransparent():
            self.SetTransparent(_ALPHA)

        self._hide_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._on_hide_timer, self._hide_timer)
        self.Bind(wx.EVT_PAINT, self._on_paint)

    def _apply_shape(self) -> None:
        try:
            renderer = wx.GraphicsRenderer.GetDefaultRenderer()
            if renderer is not None:
                path = renderer.CreatePath()
                path.AddRoundedRectangle(0, 0, _WIDTH, _HEIGHT, _RADIUS)
                self.SetShape(path)
        except Exception:
            logger.debug("设置 OSD 圆角蒙版失败", exc_info=True)

    def _position_bottom_center(self) -> None:
        try:
            display = wx.Display(0)
            rect = display.GetGeometry()
        except Exception:
            rect = wx.GetClientDisplayRect()
        x = rect.x + (rect.width - _WIDTH) // 2
        y = rect.y + rect.height - _HEIGHT - _BOTTOM_MARGIN
        self.SetPosition((x, y))

    def show_osd(self, kind: str, value: int, muted: bool = False) -> None:
        self._kind = kind
        self._value = max(0, min(100, int(value)))
        self._muted = bool(muted)
        self._position_bottom_center()
        if not self.IsShown():
            if hasattr(self, "ShowWithoutActivating"):
                self.ShowWithoutActivating()
            else:
                self.Show(True)
        self.Refresh(False)
        self._hide_timer.StartOnce(_AUTO_HIDE_MS)

    def _on_hide_timer(self, _event: wx.TimerEvent) -> None:
        self.Hide()

    def shutdown(self) -> None:
        try:
            self._hide_timer.Stop()
        except Exception:
            pass
        try:
            self.Destroy()
        except Exception:
            pass

    # ------------------------------------------------------------------ #
    # 矢量绘制
    # ------------------------------------------------------------------ #

    def _on_paint(self, _event: wx.PaintEvent) -> None:
        dc = wx.AutoBufferedPaintDC(self)
        gc = wx.GraphicsContext.Create(dc)
        if gc is None:
            return

        # 背景胶囊与 1px 描边
        bg_path = gc.CreatePath()
        bg_path.AddRoundedRectangle(0.5, 0.5, _WIDTH - 1.0, _HEIGHT - 1.0, _RADIUS - 0.5)
        gc.SetBrush(gc.CreateBrush(wx.Brush(_BG_COLOR)))
        gc.SetPen(gc.CreatePen(wx.Pen(_BORDER_COLOR, 1)))
        gc.DrawPath(bg_path)

        icon_cx = 30.0
        icon_cy = _HEIGHT / 2.0
        if self._kind == "brightness":
            self._draw_sun(gc, icon_cx, icon_cy)
        else:
            self._draw_speaker(gc, icon_cx, icon_cy)

        # 进度条
        bar_x = 54.0
        bar_w = 152.0
        bar_h = 6.0
        bar_y = (_HEIGHT - bar_h) / 2.0

        track = gc.CreatePath()
        track.AddRoundedRectangle(bar_x, bar_y, bar_w, bar_h, bar_h / 2.0)
        gc.SetBrush(gc.CreateBrush(wx.Brush(_TRACK_COLOR)))
        gc.SetPen(wx.NullGraphicsPen)
        gc.DrawPath(track)

        ratio = 0.0 if (self._kind == "volume" and self._muted) else (self._value / 100.0)
        fill_w = bar_w * ratio
        if fill_w >= 2.0:
            fill = gc.CreatePath()
            fill.AddRoundedRectangle(bar_x, bar_y, max(bar_h, fill_w), bar_h, bar_h / 2.0)
            gc.SetBrush(gc.CreateBrush(wx.Brush(_FILL_COLOR)))
            gc.DrawPath(fill)

        # 右侧百分比文本
        label = "0%" if (self._kind == "volume" and self._muted) else f"{self._value}%"
        color = _MUTED_COLOR if (self._kind == "volume" and self._muted) else _TEXT_COLOR
        gc.SetFont(self._font, color)
        tw, th = gc.GetTextExtent(label)
        text_x = _WIDTH - 18.0 - tw
        text_y = (_HEIGHT - th) / 2.0
        gc.DrawText(label, text_x, text_y)

    def _draw_sun(self, gc: wx.GraphicsContext, cx: float, cy: float) -> None:
        pen = gc.CreatePen(wx.Pen(_FILL_COLOR, 2))
        gc.SetPen(pen)
        gc.SetBrush(gc.CreateBrush(wx.Brush(_FILL_COLOR)))
        r_core = 4.2
        gc.DrawEllipse(cx - r_core, cy - r_core, r_core * 2, r_core * 2)
        for index in range(8):
            angle = index * math.pi / 4.0
            x1 = cx + math.cos(angle) * 7.2
            y1 = cy + math.sin(angle) * 7.2
            x2 = cx + math.cos(angle) * 10.2
            y2 = cy + math.sin(angle) * 10.2
            gc.StrokeLine(x1, y1, x2, y2)

    def _draw_speaker(self, gc: wx.GraphicsContext, cx: float, cy: float) -> None:
        color = _MUTED_COLOR if (self._muted or self._value <= 0) else _FILL_COLOR
        gc.SetBrush(gc.CreateBrush(wx.Brush(color)))
        gc.SetPen(wx.NullGraphicsPen)

        # 喇叭主体
        body = gc.CreatePath()
        body.MoveToPoint(cx - 10.0, cy - 3.5)
        body.AddLineToPoint(cx - 5.5, cy - 3.5)
        body.AddLineToPoint(cx - 0.5, cy - 8.0)
        body.AddLineToPoint(cx - 0.5, cy + 8.0)
        body.AddLineToPoint(cx - 5.5, cy + 3.5)
        body.AddLineToPoint(cx - 10.0, cy + 3.5)
        body.CloseSubpath()
        gc.DrawPath(body)

        pen = gc.CreatePen(wx.Pen(color, 2))
        gc.SetPen(pen)
        gc.SetBrush(wx.NullGraphicsBrush)

        if self._muted or self._value <= 0:
            # 静音叉号
            gc.StrokeLine(cx + 3.0, cy - 3.5, cx + 9.5, cy + 3.5)
            gc.StrokeLine(cx + 9.5, cy - 3.5, cx + 3.0, cy + 3.5)
            return

        # 声波弧线（按音量分档显示 1~2 条）
        arc1 = gc.CreatePath()
        arc1.AddArc(cx - 0.5, cy, 5.2, -math.pi / 3.2, math.pi / 3.2, True)
        gc.StrokePath(arc1)

        if self._value > 45:
            arc2 = gc.CreatePath()
            arc2.AddArc(cx - 0.5, cy, 9.0, -math.pi / 3.0, math.pi / 3.0, True)
            gc.StrokePath(arc2)
