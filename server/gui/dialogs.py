"""统一弹窗与普通窗口底座。

托盘里的提示原先直接 `wx.MessageBox`（系统外观、改不了颜色、按钮是英文 OK），
这里换成自绘的圆角提示框；普通窗口统一继承 `BaseFrame`。所有色号与字号取自
`gui.theme`，不要在别的文件里再写一套。
"""

from __future__ import annotations

import logging
import webbrowser

import wx

from gui import theme
from gui.icons import app_icon

import i18n

logger = logging.getLogger(__name__)

KIND_INFO = "info"
KIND_WARNING = "warning"
KIND_ERROR = "error"

_KIND_COLOURS = {
    KIND_INFO: theme.ACCENT,
    KIND_WARNING: theme.WARNING,
    KIND_ERROR: theme.DANGER,
}


class AccentButton(wx.Control):
    """圆角自绘按钮。

    `wx.Button` 在 Windows 上是原生控件，`SetBackgroundColour` 不生效，
    要拿到蓝底白字的圆角样式只能自己画。``variant="accent"`` 是主操作，
    ``variant="ghost"`` 是次级操作。
    """

    def __init__(
        self,
        parent: wx.Window,
        label: str = "",
        *,
        variant: str = "accent",
    ) -> None:
        super().__init__(parent, style=wx.BORDER_NONE)
        self._label = label
        self._variant = variant
        self._hover = False
        self._pressed = False

        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        # 圆角外的四角显示的是控件底色，必须跟父窗口一致，否则抗锯齿边缘会露出系统灰。
        self.SetBackgroundColour(parent.GetBackgroundColour())
        self.SetFont(theme.ui_font(10, bold=variant == "accent"))
        self.SetCursor(wx.Cursor(wx.CURSOR_HAND))
        self._apply_size()

        self.Bind(wx.EVT_PAINT, self._on_paint)
        self.Bind(wx.EVT_ENTER_WINDOW, self._on_enter)
        self.Bind(wx.EVT_LEAVE_WINDOW, self._on_leave)
        self.Bind(wx.EVT_LEFT_DOWN, self._on_left_down)
        self.Bind(wx.EVT_LEFT_UP, self._on_left_up)
        self.Bind(wx.EVT_KEY_DOWN, self._on_key)

    # ------------------------------------------------------------------ #

    def AcceptsFocus(self) -> bool:  # noqa: N802 - wx 覆写
        return self.IsEnabled()

    def AcceptsFocusFromKeyboard(self) -> bool:  # noqa: N802 - wx 覆写
        return self.IsEnabled()

    def SetLabel(self, label: str) -> None:  # noqa: N802 - wx 覆写
        self._label = label
        self._apply_size()
        self.Refresh()

    def Enable(self, enable: bool = True) -> bool:  # noqa: N802 - wx 覆写
        changed = super().Enable(enable)
        self.Refresh()
        return changed

    # ------------------------------------------------------------------ #

    def _apply_size(self) -> None:
        dc = wx.ClientDC(self)
        dc.SetFont(self.GetFont())
        text_width = dc.GetTextExtent(self._label).width
        height = theme.dp(self, 34)
        minimum = theme.dp(self, 108)
        chosen = max(minimum, text_width + theme.dp(self, 40))
        self.SetMinSize(wx.Size(chosen, height))
        self.SetInitialSize(wx.Size(chosen, height))

    def _colours(self) -> tuple[str, str, str | None]:
        if not self.IsEnabled():
            return theme.SURFACE, theme.SUBTLE, theme.BORDER
        if self._variant == "accent":
            if self._pressed:
                return theme.ACCENT_PRESSED, theme.BG, None
            if self._hover:
                return theme.ACCENT_DARK, theme.BG, None
            return theme.ACCENT, theme.BG, None
        if self._pressed or self._hover:
            return theme.SURFACE, theme.TEXT, theme.BORDER
        return theme.BG, theme.TEXT, theme.BORDER

    # ------------------------------------------------------------------ #

    def _on_paint(self, _event: wx.PaintEvent) -> None:
        dc = wx.PaintDC(self)
        dc.SetBackground(wx.Brush(self.GetBackgroundColour()))
        dc.Clear()
        gc = wx.GraphicsContext.Create(dc)
        if gc is None:  # 极老的显示环境，退化成纯色块也强过不画
            return

        width, height = self.GetSize()
        fill, ink, border = self._colours()

        gc.SetBrush(wx.Brush(fill))
        if border:
            gc.SetPen(wx.Pen(border, 1))
        else:
            gc.SetPen(wx.TRANSPARENT_PEN)
        radius = height / 2.0
        gc.DrawRoundedRectangle(0.5, 0.5, width - 1.0, height - 1.0, radius)

        gc.SetFont(self.GetFont(), ink)
        text_width, text_height = gc.GetTextExtent(self._label)
        gc.DrawText(
            self._label,
            (width - text_width) / 2.0,
            (height - text_height) / 2.0,
        )

    def _on_enter(self, _event: wx.MouseEvent) -> None:
        self._hover = True
        self.Refresh()

    def _on_leave(self, _event: wx.MouseEvent) -> None:
        self._hover = False
        self._pressed = False
        self.Refresh()

    def _on_left_down(self, _event: wx.MouseEvent) -> None:
        self._pressed = True
        self.SetFocus()
        self.Refresh()

    def _on_left_up(self, _event: wx.MouseEvent) -> None:
        pressed = self._pressed
        self._pressed = False
        self.Refresh()
        if pressed:
            self._fire()

    def _on_key(self, event: wx.KeyEvent) -> None:
        if event.GetKeyCode() in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER, wx.WXK_SPACE):
            self._fire()
            return
        event.Skip()

    def _fire(self) -> None:
        event = wx.CommandEvent(wx.EVT_BUTTON.typeId, self.GetId())
        event.SetEventObject(self)
        self.GetEventHandler().ProcessEvent(event)


class LinkBadge(wx.Control):
    """可点击的圆角徽章：点一下用默认浏览器打开链接。"""

    def __init__(
        self,
        parent: wx.Window,
        label: str,
        url: str,
    ) -> None:
        super().__init__(parent, style=wx.BORDER_NONE)
        self._label = label
        self._url = url
        self._hover = False
        self._pressed = False

        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.SetBackgroundColour(parent.GetBackgroundColour())
        self.SetFont(theme.ui_font(9.5, bold=True))
        self.SetCursor(wx.Cursor(wx.CURSOR_HAND))
        self._apply_size()

        self.Bind(wx.EVT_PAINT, self._on_paint)
        self.Bind(wx.EVT_ENTER_WINDOW, self._on_enter)
        self.Bind(wx.EVT_LEAVE_WINDOW, self._on_leave)
        self.Bind(wx.EVT_LEFT_DOWN, self._on_left_down)
        self.Bind(wx.EVT_LEFT_UP, self._on_left_up)
        self.Bind(wx.EVT_KEY_DOWN, self._on_key)

    def AcceptsFocus(self) -> bool:  # noqa: N802 - wx 覆写
        return True

    # ------------------------------------------------------------------ #

    def _apply_size(self) -> None:
        dc = wx.ClientDC(self)
        dc.SetFont(self.GetFont())
        text_width = dc.GetTextExtent(self._label).width
        height = theme.dp(self, 30)
        width = text_width + theme.dp(self, 34)
        self.SetMinSize(wx.Size(width, height))
        self.SetInitialSize(wx.Size(width, height))

    def _colours(self) -> tuple[str, str, str | None]:
        if self._pressed:
            return theme.BORDER_SOFT, theme.TEXT, theme.BORDER
        if self._hover:
            return theme.SURFACE, theme.TEXT, theme.BORDER
        return theme.BG, theme.TEXT, theme.BORDER

    # ------------------------------------------------------------------ #

    def _on_paint(self, _event: wx.PaintEvent) -> None:
        dc = wx.PaintDC(self)
        dc.SetBackground(wx.Brush(self.GetBackgroundColour()))
        dc.Clear()
        gc = wx.GraphicsContext.Create(dc)
        if gc is None:
            return

        width, height = self.GetSize()
        fill, ink, border = self._colours()
        gc.SetBrush(wx.Brush(fill))
        if border:
            gc.SetPen(wx.Pen(border, 1))
        else:
            gc.SetPen(wx.TRANSPARENT_PEN)
        gc.DrawRoundedRectangle(0.5, 0.5, width - 1.0, height - 1.0, height / 2.0)

        gc.SetFont(self.GetFont(), ink)
        text_width, text_height = gc.GetTextExtent(self._label)
        gc.DrawText(
            self._label,
            (width - text_width) / 2.0,
            (height - text_height) / 2.0,
        )

    def _on_enter(self, _event: wx.MouseEvent) -> None:
        self._hover = True
        self.Refresh()

    def _on_leave(self, _event: wx.MouseEvent) -> None:
        self._hover = False
        self._pressed = False
        self.Refresh()

    def _on_left_down(self, _event: wx.MouseEvent) -> None:
        self._pressed = True
        self.SetFocus()
        self.Refresh()

    def _on_left_up(self, _event: wx.MouseEvent) -> None:
        pressed = self._pressed
        self._pressed = False
        self.Refresh()
        if pressed:
            self._open()

    def _on_key(self, event: wx.KeyEvent) -> None:
        if event.GetKeyCode() in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER, wx.WXK_SPACE):
            self._open()
            return
        event.Skip()

    def _open(self) -> None:
        try:
            webbrowser.open(self._url)
        except Exception:
            logger.exception("打开链接失败：%s", self._url)


class BaseFrame(wx.Frame):
    """普通窗口的公共外壳：统一背景、字体、应用图标、屏幕居中。

    ``resizable=False`` 会一并去掉最小化、最大化和边框拖动，只留标题栏与关闭按钮。
    """

    def __init__(
        self,
        parent: wx.Window | None,
        title: str,
        size: tuple[int, int],
        *,
        resizable: bool = True,
        background: str = theme.BG,
    ) -> None:
        style = wx.DEFAULT_FRAME_STYLE
        if not resizable:
            style &= ~(wx.MINIMIZE_BOX | wx.MAXIMIZE_BOX | wx.RESIZE_BORDER)
        super().__init__(parent, title=title, size=size, style=style)
        icon = app_icon()
        if icon is not None:
            self.SetIcon(icon)
        self.SetBackgroundColour(background)
        self.SetFont(theme.ui_font(10))
        theme.apply_caption_colours(self, background=background)
        self.CentreOnScreen()


class RoundedPanel(wx.Panel):
    """抗锯齿圆角容器：先铺父窗口底色，再画圆角卡片。

    圆角以外的四角必须填父窗口底色，否则会露出系统默认灰边。
    """

    def __init__(
        self,
        parent: wx.Window,
        *,
        radius: int = 16,
        fill: str = theme.BG,
        border: str | None = theme.BORDER_SOFT,
        backdrop: str = theme.SURFACE,
    ) -> None:
        super().__init__(parent)
        self._radius = radius
        self._fill = fill
        self._border = border
        self._backdrop = backdrop
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.SetBackgroundColour(backdrop)
        self.Bind(wx.EVT_PAINT, self._on_paint)
        self.Bind(wx.EVT_SIZE, self._on_size)

    def _on_size(self, event: wx.SizeEvent) -> None:
        event.Skip()
        self.Refresh()

    def _on_paint(self, _event: wx.PaintEvent) -> None:
        dc = wx.PaintDC(self)
        width, height = self.GetSize()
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


class MessageDialog(wx.Dialog):
    """轻量提示框：顶部一条状态色条区分通知 / 警告 / 错误。

    只有一个关窗按钮，Enter 与 Esc 都能关。弹窗由 `show_info` 这类快捷函数
    创建并负责销毁，调用方不要自己 Destroy。
    """

    _MAX_TEXT_WIDTH = 380
    _MIN_WIDTH = 320

    def __init__(
        self,
        parent: wx.Window | None,
        message: str,
        *,
        title: str = "HanDeck",
        kind: str = KIND_INFO,
        ok_label: str | None = None,
        cancel_label: str | None = None,
    ) -> None:
        # 默认按钮文字必须在这里取，不能写成默认参数：默认参数在导入时求值，
        # 之后切语言就不生效了。
        ok_label = ok_label or i18n.t("知道了")
        self._has_cancel = cancel_label is not None
        super().__init__(parent, title=title, style=wx.DEFAULT_DIALOG_STYLE)
        theme.style_window(self)
        theme.apply_caption_colours(self, background=theme.BG)

        stripe = wx.Panel(self)
        stripe.SetBackgroundColour(_KIND_COLOURS.get(kind, theme.ACCENT))
        stripe.SetMinSize(wx.Size(-1, theme.dp(self, 4)))

        text = wx.StaticText(self, label=message)
        theme.style_text(text, size=10.5, colour=theme.TEXT)
        text.Wrap(theme.dp(self, self._MAX_TEXT_WIDTH))

        button = AccentButton(self, ok_label)
        button.Bind(wx.EVT_BUTTON, self._on_confirm)

        actions = wx.BoxSizer(wx.HORIZONTAL)
        actions.AddStretchSpacer(1)
        if cancel_label is not None:
            cancel_btn = AccentButton(self, cancel_label, variant="ghost")
            cancel_btn.Bind(wx.EVT_BUTTON, self._on_cancel)
            actions.Add(cancel_btn, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, theme.dp(self, 8))
        actions.Add(button, 0, wx.ALIGN_CENTER_VERTICAL)

        body = wx.BoxSizer(wx.VERTICAL)
        body.Add(text, 0, wx.EXPAND)
        body.Add(actions, 0, wx.EXPAND | wx.TOP, theme.dp(self, 20))

        outer = wx.BoxSizer(wx.VERTICAL)
        outer.Add(stripe, 0, wx.EXPAND)
        outer.Add(body, 1, wx.EXPAND | wx.ALL, theme.dp(self, 24))

        self.SetSizer(outer)
        self.Fit()

        size = self.GetSize()
        minimum = theme.dp(self, self._MIN_WIDTH)
        if size.width < minimum:
            self.SetSize(wx.Size(minimum, size.height))
        self.SetMinSize(self.GetSize())
        self.CentreOnScreen()

        self.Bind(wx.EVT_CHAR_HOOK, self._on_char)
        self.Bind(wx.EVT_CLOSE, self._on_cancel if self._has_cancel else self._on_confirm)

    # ------------------------------------------------------------------ #

    def _on_char(self, event: wx.KeyEvent) -> None:
        key = event.GetKeyCode()
        if key in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER):
            self.EndModal(wx.ID_OK)
            return
        if key == wx.WXK_ESCAPE:
            self.EndModal(wx.ID_CANCEL if self._has_cancel else wx.ID_OK)
            return
        event.Skip()

    def _on_confirm(self, _event: wx.Event) -> None:
        self.EndModal(wx.ID_OK)

    def _on_cancel(self, _event: wx.Event) -> None:
        self.EndModal(wx.ID_CANCEL)


# --------------------------------------------------------------------------- #
# 快捷入口
# --------------------------------------------------------------------------- #


def _parent_window(parent: wx.Window | None) -> wx.Window | None:
    if parent is not None:
        return parent
    app = wx.GetApp()
    if app is None:
        return None
    top = app.GetTopWindow()
    # 跳过不显示的隐藏宿主窗，避免模态对话框挂到隐藏父窗下丢失激活态。
    return top if (top is not None and top.IsShown()) else None


def _present(
    message: str,
    *,
    title: str,
    kind: str,
    ok_label: str,
    parent: wx.Window | None,
) -> int:
    dialog = MessageDialog(
        _parent_window(parent),
        message,
        title=title,
        kind=kind,
        ok_label=ok_label,
    )
    try:
        return dialog.ShowModal()
    finally:
        dialog.Destroy()


def show_info(
    message: str,
    *,
    title: str = "HanDeck",
    ok_label: str | None = None,
    parent: wx.Window | None = None,
) -> int:
    return _present(
        message, title=title, kind=KIND_INFO, ok_label=ok_label, parent=parent
    )


def show_warning(
    message: str,
    *,
    title: str = "HanDeck",
    ok_label: str | None = None,
    parent: wx.Window | None = None,
) -> int:
    return _present(
        message, title=title, kind=KIND_WARNING, ok_label=ok_label, parent=parent
    )


def show_error(
    message: str,
    *,
    title: str = "HanDeck",
    ok_label: str | None = None,
    parent: wx.Window | None = None,
) -> int:
    return _present(
        message, title=title, kind=KIND_ERROR, ok_label=ok_label, parent=parent
    )


def ask_confirm(
    message: str,
    *,
    title: str = "HanDeck",
    kind: str = KIND_WARNING,
    ok_label: str | None = None,
    cancel_label: str | None = None,
    parent: wx.Window | None = None,
) -> bool:
    """带确认/取消双按钮的轻量提示框，用户点确认返回 True。"""
    dialog = MessageDialog(
        _parent_window(parent),
        message,
        title=title,
        kind=kind,
        ok_label=ok_label or i18n.t("知道了"),
        cancel_label=cancel_label or i18n.t("取消"),
    )
    try:
        return dialog.ShowModal() == wx.ID_OK
    finally:
        dialog.Destroy()
