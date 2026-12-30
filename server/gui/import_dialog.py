"""指令社区的导入确认窗。

社区站一次 POST 只进一条，但这一条会变成手机上一按就跑的卡片。所以这个窗口是
最后一道人工确认：把命令原样摆出来，用户点「导入」才落盘，点「取消」就什么都不写。

三件事决定了它必须是一个专门的窗口，而不是 `MessageDialog`：

- **置顶居中**：它是从浏览器点出来的，用户此刻盯着浏览器，窗口藏在后面等于没问。
- **测试**：命令能不能跑通只有跑一次才知道，输出直接回到窗口里，看完再决定。
- **一问一答**：上一次没处理完，下一次请求会在服务端排队，不会叠出第二个窗。

配色沿用 `gui.theme`：浅灰底 + 白色圆角卡片 + 深炭黑正文，这里不写色号。
"""

from __future__ import annotations

import logging
import subprocess
import threading

import wx

from control import process
from gui import theme
from gui.dialogs import AccentButton, RoundedPanel
from gui.icons import app_icon

import i18n

logger = logging.getLogger(__name__)

# 用户离开电脑时不至于让请求永远挂着；服务端那边比它多留一点余量。
ASK_TIMEOUT_SECONDS = 180
# 窗口里的测试是「看看它跑起来什么样」，不是长跑任务，超时直接收掉。
TEST_MAX_SECONDS = 60
# 输出全灌进 TextCtrl 会把窗口拖死，超出这个长度就不再追加。
OUTPUT_CHAR_LIMIT = 20000

_MONO_FACES = ("Cascadia Mono", "Consolas", "Courier New")
_mono_face: str | None = None


def _mono_font(size: float = 9.5) -> wx.Font:
    """等宽字体：命令和输出按列对齐才看得清。装不上就交回 wx 默认。"""
    global _mono_face
    if _mono_face is None:
        try:
            installed = {name.casefold() for name in wx.FontEnumerator.GetFacenames()}
        except Exception:
            installed = set()
        _mono_face = next((name for name in _MONO_FACES if name.casefold() in installed), "")
    info = wx.FontInfo(size)
    if _mono_face:
        info = info.FaceName(_mono_face)
    return wx.Font(info)


class ImportDialog(wx.Dialog):
    """确认窗本体。`ShowModal()` 返回 `wx.ID_OK` 才表示用户点了导入。"""

    _MIN_WIDTH = 460
    _MAX_WIDTH = 560
    _CONTENT_WIDTH = 412
    _COMMAND_HEIGHT = 72
    _OFF_COMMAND_HEIGHT = 56
    _OUTPUT_HEIGHT = 96

    def __init__(self, payload: dict) -> None:
        super().__init__(
            None,
            title=i18n.t("从指令社区导入"),
            style=wx.DEFAULT_DIALOG_STYLE | wx.STAY_ON_TOP,
        )
        self._payload = payload
        self._proc: subprocess.Popen | None = None
        self._proc_lock = threading.Lock()
        self._test_starting = False
        self._stop_requested = False
        self._closed = False

        theme.style_window(self)
        # 浅灰底，白色卡片才立得起来。标题栏一起换色，Windows 11 上不会留一条白边。
        self.SetBackgroundColour(theme.SURFACE)
        theme.apply_caption_colours(self, background=theme.SURFACE)

        icon = app_icon()
        if icon is not None:
            self.SetIcon(icon)

        self._build()
        self.Bind(wx.EVT_CHAR_HOOK, self._on_char)
        self.Bind(wx.EVT_CLOSE, self._on_cancel)

    # ------------------------------------------------------------------ #
    # 布局
    # ------------------------------------------------------------------ #

    def _build(self) -> None:
        stripe = wx.Panel(self)
        stripe.SetBackgroundColour(theme.ACCENT)
        stripe.SetMinSize(wx.Size(-1, theme.dp(self, 4)))

        body = wx.BoxSizer(wx.VERTICAL)
        body.Add(self._wrapped(i18n.t("从指令社区导入"), 16, theme.TEXT, bold=True), 0, wx.EXPAND)
        body.Add(
            self._wrapped(i18n.t("确认后这张卡片会出现在手机主界面"), 10.5, theme.SUBTLE),
            0,
            wx.EXPAND | wx.TOP,
            theme.dp(self, 6),
        )

        body.Add(self._info_card(), 0, wx.EXPAND | wx.TOP, theme.dp(self, 18))

        command_block, _ = self._text_block(
            i18n.t("命令"), self._payload["command"], height=self._COMMAND_HEIGHT
        )
        body.Add(command_block, 0, wx.EXPAND | wx.TOP, theme.dp(self, 14))

        off_command = self._payload.get("command_off") or ""
        if off_command:
            off_block, _ = self._text_block(
                i18n.t("关闭时执行"), off_command, height=self._OFF_COMMAND_HEIGHT
            )
            body.Add(off_block, 0, wx.EXPAND | wx.TOP, theme.dp(self, 10))

        output_block, self._output = self._text_block(
            i18n.t("测试输出"),
            i18n.t("点「测试」会真的执行一次这条命令"),
            height=self._OUTPUT_HEIGHT,
        )
        body.Add(output_block, 1, wx.EXPAND | wx.TOP, theme.dp(self, 14))

        body.Add(self._actions(), 0, wx.EXPAND | wx.TOP, theme.dp(self, 20))

        outer = wx.BoxSizer(wx.VERTICAL)
        outer.Add(stripe, 0, wx.EXPAND)
        outer.Add(body, 1, wx.EXPAND | wx.ALL, theme.dp(self, 22))

        self.SetSizer(outer)
        self.Fit()

        size = self.GetSize()
        minimum = theme.dp(self, self._MIN_WIDTH)
        maximum = theme.dp(self, self._MAX_WIDTH)
        if size.width < minimum:
            size = wx.Size(minimum, size.height)
        elif size.width > maximum:
            size = wx.Size(maximum, size.height)
        self.SetSize(size)
        self.SetMinSize(self.GetSize())
        self.CentreOnScreen()

    def _label(
        self,
        parent: wx.Window,
        text: str,
        size: float,
        colour: str,
        *,
        background: str,
        bold: bool = False,
    ) -> wx.StaticText:
        label = wx.StaticText(parent, label=text)
        theme.style_text(label, size=size, colour=colour, bold=bold, background=background)
        return label

    def _wrapped(
        self, text: str, size: float, colour: str, *, bold: bool = False
    ) -> wx.StaticText:
        """窗口直排的文字：长标题按内容宽换行，不把窗口顶宽。"""
        label = self._label(self, text, size, colour, background=theme.SURFACE, bold=bold)
        label.Wrap(theme.dp(self, self._CONTENT_WIDTH))
        return label

    def _info_card(self) -> wx.Window:
        """白色圆角卡片：这条命令是什么、谁写的、有没有额外代价。"""
        card = RoundedPanel(
            self,
            radius=theme.dp(self, 16),
            fill=theme.BG,
            border=theme.BORDER_SOFT,
            backdrop=theme.SURFACE,
        )

        inner = wx.BoxSizer(wx.VERTICAL)
        title = self._label(
            card, self._payload["title"], 12.5, theme.TEXT, background=theme.BG, bold=True
        )
        title.Wrap(theme.dp(card, self._CONTENT_WIDTH - 28))
        inner.Add(title, 0, wx.EXPAND)

        meta = [self._payload["shell"]]
        kind = self._payload.get("card_type") or "button"
        if kind == "toggle":
            meta.append(i18n.t("开关卡片"))
        elif kind == "slider":
            meta.append(i18n.t("滑块卡片"))
        if int(self._payload.get("span") or 1) == 2:
            meta.append(i18n.t("整行"))
        if self._payload.get("wait"):
            meta.append(i18n.t("等待完成"))
        if self._payload.get("show_window") and process.is_windows_platform():
            meta.append(i18n.t("会弹出终端窗口"))
        if self._payload["author"]:
            meta.append(i18n.t("来自 {author}", author=self._payload["author"]))
        inner.Add(
            self._label(card, " · ".join(meta), 9.5, theme.SUBTLE, background=theme.BG),
            0,
            wx.TOP,
            theme.dp(card, 3),
        )

        if self._payload["needs_confirm"]:
            msg = self._payload.get("confirm_msg") or ""
            text = i18n.t("手机上执行前会先弹确认")
            if msg:
                text = i18n.t("{text}：{msg}", text=text, msg=msg)
            inner.Add(
                self._label(card, text, 9.5, theme.DANGER, background=theme.BG),
                0,
                wx.TOP,
                theme.dp(card, 6),
            )
        elif self._payload.get("risky"):
            # 开关和滑块在手机上没有二次确认，危险命令只能在这里提醒一句
            inner.Add(
                self._label(
                    card,
                    i18n.t("这张卡在手机上一按就执行，没有二次确认"),
                    9.5,
                    theme.DANGER,
                    background=theme.BG,
                ),
                0,
                wx.TOP,
                theme.dp(card, 6),
            )
        if self._payload["overwrites"]:
            inner.Add(
                self._label(
                    card,
                    i18n.t("会覆盖编辑器里已有的同名卡片"),
                    9.5,
                    theme.DANGER,
                    background=theme.BG,
                ),
                0,
                wx.TOP,
                theme.dp(card, 6),
            )

        wrap = wx.BoxSizer(wx.VERTICAL)
        wrap.Add(inner, 1, wx.EXPAND | wx.ALL, theme.dp(card, 14))
        card.SetSizer(wrap)
        return card

    def _text_block(self, caption: str, value: str, *, height: int):
        """「小标题 + 白底圆角框 + 等宽只读文本」的一块，命令和输出共用。

        TextCtrl 自己是方的，套进圆角卡片时内边距必须不小于圆角半径，否则它的直角
        会把圆角啃掉一块；两边同色，用户看到的就是一个规整的圆角块。
        """
        radius = 12
        box = wx.BoxSizer(wx.VERTICAL)
        box.Add(
            self._label(self, caption, 9.5, theme.SUBTLE, background=theme.SURFACE),
            0,
            wx.BOTTOM,
            theme.dp(self, 6),
        )

        card = RoundedPanel(
            self,
            radius=theme.dp(self, radius),
            fill=theme.BG,
            border=theme.BORDER_SOFT,
            backdrop=theme.SURFACE,
        )
        text = wx.TextCtrl(
            card,
            value=value,
            style=wx.TE_MULTILINE | wx.TE_READONLY | wx.BORDER_NONE,
        )
        text.SetBackgroundColour(theme.BG)
        text.SetForegroundColour(theme.TEXT)
        text.SetFont(_mono_font())
        text.SetMinSize(wx.Size(-1, theme.dp(card, height)))

        wrap = wx.BoxSizer(wx.VERTICAL)
        wrap.Add(text, 1, wx.EXPAND | wx.ALL, theme.dp(card, radius))
        card.SetSizer(wrap)

        box.Add(card, 1, wx.EXPAND)
        return box, text

    def _actions(self) -> wx.Sizer:
        row = wx.BoxSizer(wx.HORIZONTAL)

        cancel = AccentButton(self, i18n.t("取消"), variant="ghost")
        cancel.Bind(wx.EVT_BUTTON, self._on_cancel)

        self._test_button = AccentButton(self, i18n.t("测试"), variant="ghost")
        self._test_button.Bind(wx.EVT_BUTTON, self._on_test)

        confirm = AccentButton(self, i18n.t("导入"))
        confirm.Bind(wx.EVT_BUTTON, self._on_confirm)

        row.Add(cancel, 0, wx.ALIGN_CENTER_VERTICAL)
        row.AddStretchSpacer(1)
        row.Add(self._test_button, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, theme.dp(self, 8))
        row.Add(confirm, 0, wx.ALIGN_CENTER_VERTICAL)
        return row

    # ------------------------------------------------------------------ #
    # 测试
    # ------------------------------------------------------------------ #

    def _on_test(self, _event: wx.Event) -> None:
        with self._proc_lock:
            if self._test_starting or self._proc is not None:
                return
            self._test_starting = True
            self._stop_requested = False
        self._test_button.Enable(False)
        # 每次测试从干净的一屏开始：上一次的输出留着会让人看不出这次的结果。
        self._output.SetValue("")
        self._append_output(i18n.t("正在执行…") + "\n")
        threading.Thread(target=self._run_test, daemon=True).start()

    def _run_test(self) -> None:
        """整段跑完再回一次结果：窗口里看的是「能不能跑通」，不是实时流水。"""
        decoder = process.StreamDecoder()
        timed_out = False
        with self._proc_lock:
            if self._stop_requested:
                self._test_starting = False
                return
        kwargs: dict[str, object] = {
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.STDOUT,
        }
        if process.is_windows_platform():
            kwargs["creationflags"] = process.hidden_flags(True)
        else:
            kwargs["start_new_session"] = True
        try:
            proc = subprocess.Popen(
                process.program_args(self._payload["command"], self._payload["shell_kind"]),
                **kwargs,
            )
        except OSError as exc:
            with self._proc_lock:
                self._test_starting = False
                stopped = self._stop_requested
            if not stopped:
                wx.CallAfter(self._finish_test, None, i18n.t("启动失败：{error}", error=exc))
            return

        with self._proc_lock:
            self._test_starting = False
            if self._stop_requested:
                should_kill = True
            else:
                self._proc = proc
                should_kill = False
        if should_kill:
            self._kill(proc)
            try:
                proc.communicate(timeout=5)
            except Exception:
                pass
            return

        try:
            output, _ = proc.communicate(timeout=TEST_MAX_SECONDS)
        except subprocess.TimeoutExpired:
            timed_out = True
            self._kill(proc)
            try:
                output, _ = proc.communicate(timeout=5)
            except Exception:  # pragma: no cover - 已经被杀掉
                output = b""
        finally:
            with self._proc_lock:
                if self._proc is proc:
                    self._proc = None

        with self._proc_lock:
            if self._stop_requested:
                return

        text = decoder.feed(output or b"")
        if len(text) > OUTPUT_CHAR_LIMIT:
            text = text[:OUTPUT_CHAR_LIMIT] + "\n…"
        if timed_out:
            tail = i18n.t("跑满 {seconds} 秒还没结束，已经停掉", seconds=TEST_MAX_SECONDS)
        else:
            tail = i18n.t("命令返回码 {code}", code=proc.returncode)
        wx.CallAfter(self._finish_test, text, tail)

    def _kill(self, proc: subprocess.Popen) -> None:
        if not process.is_windows_platform():
            try:
                if not process.kill_tree_sync(proc.pid):
                    logger.warning("Linux 测试进程 %s 未能完全终止", proc.pid)
            except Exception:
                logger.debug("收掉测试进程失败", exc_info=True)
            return
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True,
                timeout=5,
                creationflags=process.hidden_flags(True),
            )
        except (OSError, subprocess.SubprocessError):
            logger.debug("收掉测试进程失败", exc_info=True)

    def _append_output(self, text: str) -> None:
        if self._closed:
            return
        self._output.AppendText(text)
        self._output.ShowPosition(self._output.GetLastPosition())

    def _finish_test(self, output: str | None, tail: str) -> None:
        if self._closed:
            return
        if output:
            self._append_output(output if output.endswith("\n") else output + "\n")
        self._append_output(tail + "\n")
        self._test_button.Enable(True)
        self._test_button.SetLabel(i18n.t("再测一次"))
        # 按钮文字变长后自己不会重排，不 Layout 会把「导入」挤歪。
        self.Layout()

    def _stop_test(self) -> None:
        with self._proc_lock:
            self._stop_requested = True
            proc = self._proc
            self._proc = None
        if proc is None or proc.poll() is not None:
            return
        # 收进程树可能阻塞几秒，放后台线程避免冻住 GUI 主线程。
        threading.Thread(target=self._kill, args=(proc,), daemon=True).start()

    def close_silently(self) -> None:
        """服务端等超时时把窗口收掉：留一个点了也不会生效的窗比关掉更坑人。"""
        if self._closed:
            return
        self._closed = True
        self._stop_test()
        self.EndModal(wx.ID_CANCEL)

    # ------------------------------------------------------------------ #
    # 结果
    # ------------------------------------------------------------------ #

    def _on_confirm(self, _event: wx.Event) -> None:
        self._closed = True
        self._stop_test()
        self.EndModal(wx.ID_OK)

    def _on_cancel(self, _event: wx.Event) -> None:
        self._closed = True
        self._stop_test()
        self.EndModal(wx.ID_CANCEL)

    def _on_char(self, event: wx.KeyEvent) -> None:
        if event.GetKeyCode() == wx.WXK_ESCAPE:
            self._on_cancel(event)
            return
        event.Skip()


# --------------------------------------------------------------------------- #
# 供服务端线程调用的阻塞入口
# --------------------------------------------------------------------------- #


class _Request:
    def __init__(self) -> None:
        self.done = threading.Event()
        self.choice = "cancel"
        self.dialog: ImportDialog | None = None


def _present(request: _Request, payload: dict) -> None:
    dialog = ImportDialog(payload)
    request.dialog = dialog
    try:
        # 置顶 + 居中，用户当前在浏览器上，窗口必须自己冒到前面来。
        dialog.Raise()
        choice = dialog.ShowModal()
    finally:
        dialog.Destroy()
    request.choice = "import" if choice == wx.ID_OK else "cancel"
    request.done.set()


def _dismiss(request: _Request) -> None:
    """服务端那边已经放弃了，把还挂在屏幕上的窗收掉。"""
    dialog = request.dialog
    if dialog is None:
        return
    try:
        dialog.close_silently()
    except Exception:  # pragma: no cover - 窗口可能正在被销毁
        logger.debug("收掉超时的确认窗失败", exc_info=True)


def ask(payload: dict) -> str:
    """在 GUI 线程弹出确认窗，阻塞到用户做决定。返回 "import" / "cancel" / "timeout"。

    调用方在非 GUI 线程（uvicorn 的 asyncio 线程），wx 控件只能由主线程创建，
    所以走 `wx.CallAfter` 投递，再用 Event 把结果带回来。超时不是一个静默的取消：
    窗口会被一并收掉，调用方据此告诉网页「电脑上没确认」。
    """
    if wx.GetApp() is None:
        return "cancel"
    request = _Request()
    wx.CallAfter(_present, request, payload)
    if not request.done.wait(ASK_TIMEOUT_SECONDS):
        logger.info("导入确认窗 %s 秒没有结果，收窗并放弃", ASK_TIMEOUT_SECONDS)
        wx.CallAfter(_dismiss, request)
        return "timeout"
    return request.choice
