"""窗口外观预览：把统一弹窗和两个窗口逐个弹一遍，截图后自动关掉。

用法（在 server 目录）：
    ..\\.venv\\Scripts\\python.exe tools\\preview_windows.py [输出目录]

这不是自动化测试，只是改完 gui/theme.py 或 gui/dialogs.py 之后肉眼过一遍的入口：
每个窗口停留约半秒，截图落在输出目录，然后自己关闭。
"""

from __future__ import annotations

import ctypes
import os
import sys
import tempfile
from collections.abc import Callable
from typing import cast

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import wx  # noqa: E402

from gui import dialogs, theme  # noqa: E402

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_user32.PrintWindow.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint]
_user32.PrintWindow.restype = ctypes.c_bool


def _capture(window: wx.Window, path: str) -> bool:
    """用 PrintWindow 抓窗口自身。

    屏幕取像素会被前台窗口遮挡（Windows 会拦住后台进程抢前台），
    PrintWindow 不受影响；窗口圆角外的透明区域会是黑的，属正常现象。
    """
    rect = window.GetScreenRect()
    width, height = max(rect.width, 1), max(rect.height, 1)
    bitmap = wx.Bitmap(width, height, 32)
    memory = wx.MemoryDC(bitmap)
    painted = False
    try:
        painted = bool(
            _user32.PrintWindow(ctypes.c_void_p(window.GetHandle()), memory.GetHandle(), 2)
        )
        if not painted:
            screen = wx.ScreenDC()
            memory.Blit(0, 0, width, height, screen, rect.x, rect.y)
    finally:
        memory.SelectObject(wx.NullBitmap)
    saved = bitmap.SaveFile(path, wx.BITMAP_TYPE_PNG)
    print(
        f"[{'print' if painted else 'blit '}] {path} ({width}x{height}) {'ok' if saved else 'FAILED'}",
        flush=True,
    )
    return bool(saved)


def _modal_dialog() -> wx.Dialog | None:
    """当前打开的模态对话框。按类型找，不看活动窗口——后台运行时活动窗口可能被抢走。"""
    for window in wx.GetTopLevelWindows():
        if isinstance(window, wx.Dialog) and window.IsModal():
            return window
    return None


def _close_active() -> None:
    dialog = _modal_dialog()
    if dialog is not None:
        dialog.EndModal(wx.ID_OK)


def main(argv: list[str]) -> int:
    out_dir = argv[1] if len(argv) > 1 else os.path.join(tempfile.gettempdir(), "handeck-ui-preview")
    os.makedirs(out_dir, exist_ok=True)

    theme.enable_dpi_awareness()
    app = wx.App(False)
    # wx 的主循环在没有顶层窗口时会立即返回；关掉计时器退出，再拿隐藏窗口撑住循环。
    app.SetExitOnFrameDelete(False)
    keeper = wx.Frame(None)
    keeper.Hide()

    from auth import pairing
    from gui.about_window import AboutDialog
    from gui.qr_window import PairingWindow
    from gui.update_window import UpdateWindow
    from version_check import STORE_URL

    keep_alive: list[wx.CallLater] = []
    results: list[bool] = []

    def schedule(ms: int, func) -> None:
        keep_alive.append(wx.CallLater(ms, func))

    def shot_active(name: str) -> None:
        window = _modal_dialog() or wx.GetActiveWindow()
        if window is None:
            print(f"[miss ] {name}: no active window", flush=True)
            results.append(False)
            return
        results.append(_capture(window, os.path.join(out_dir, f"{name}.png")))

    def shot_frame(name: str, window: wx.Window) -> None:
        results.append(_capture(window, os.path.join(out_dir, f"{name}.png")))

    def make_pairing_pin() -> PairingWindow:
        session = pairing.start(
            "pin",
            ip="192.168.1.20",
            port=5202,
            name="书房的电脑",
            mac="AA:BB:CC:DD:EE:FF",
        )
        return PairingWindow(None, session)

    def make_pairing_qr() -> PairingWindow:
        session = pairing.start(
            "qr",
            ip="192.168.1.20",
            port=5202,
            name="书房的电脑",
            mac="AA:BB:CC:DD:EE:FF",
        )
        return PairingWindow(None, session)

    def make_update() -> UpdateWindow:
        release = {
            "version": "0.2.0",
            "notes": "· 统一了弹窗与窗口的配色、字体和留白\n· 调整了长文本的换行与按钮层级\n· 修复了几处高分屏下的文字发虚",
            "url": "https://github.com/lanzeweie/HanDesk/releases/latest",
        }
        return UpdateWindow(None, "0.1.0", release)

    def show_about() -> int:
        dialog = AboutDialog(None, "2.2.3", store_url=STORE_URL)
        try:
            return dialog.ShowModal()
        finally:
            dialog.Destroy()

    actions: list[tuple[str, str, Callable[[], object]]] = [
        ("modal", "dialog-info", lambda: dialogs.show_info("当前已是最新版本 v0.1.0。")),
        ("modal", "dialog-warning", lambda: dialogs.show_warning("检查更新失败，请检查网络后再试。")),
        ("modal", "dialog-error", lambda: dialogs.show_error("无法生成配对信息，请查看日志。")),
        ("frame", "window-pairing-pin", make_pairing_pin),
        ("frame", "window-pairing-qr", make_pairing_qr),
        ("frame", "window-update", make_update),
        ("modal", "dialog-about", show_about),
    ]

    index = 0

    def advance() -> None:
        """链式推进：每一步自己安排截图与关闭，完成后才走下一步。

        绝对时间轴会被模态窗口的启动开销累积拖偏，最后一两项容易落到退出之后。
        """
        nonlocal index
        if index >= len(actions):
            wx.SafeYield()  # Destroy 是延迟的，先让队列跑完再检查残留
            for leftover in wx.GetTopLevelWindows():
                if leftover is not keeper:
                    print(f"[leak ] 未关闭的窗口：{leftover.GetTitle()!r}", flush=True)
            app.ExitMainLoop()
            return
        kind, name, factory = actions[index]
        index += 1
        if kind == "modal":
            schedule(320, lambda: shot_active(name))
            schedule(820, _close_active)
            print(f"[modal ] {name} -> {factory()}", flush=True)
            advance()
            return
        window = cast(wx.Window, factory())
        window.Show()
        window.Raise()
        window.SetFocus()
        schedule(450, lambda: shot_frame(name, window))
        schedule(820, lambda: window.Close(True))
        schedule(1150, advance)

    schedule(50, advance)
    app.MainLoop()
    keeper.Destroy()

    print(f"\nscreenshots: {out_dir}")
    failed = results.count(False)
    print(f"captured {len(results)}, failed {failed}")
    return 0 if results and not failed else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
