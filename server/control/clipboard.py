"""剪贴板：手机文字快传到受控电脑。

写入后弹一个系统气泡（plyer → Shell_NotifyIcon），让在沙发上的人知道
「东西已经到了」。通知失败不影响写入结果。
"""

from __future__ import annotations

import contextlib
import logging
import threading
from typing import Iterator

logger = logging.getLogger(__name__)

_lock = threading.RLock()


@contextlib.contextmanager
def _com_apartment() -> Iterator[None]:
    """win32clipboard 走 OLE，线程里先初始化 COM 更稳。"""
    import pythoncom

    pythoncom.CoInitialize()
    try:
        yield
    finally:
        pythoncom.CoUninitialize()


def clipboard_write(text: str, value=None) -> int:
    """把文本写入剪贴板，返回写入的字符数。"""
    payload = text if value is None else value
    content = "" if payload is None else str(payload)
    import pyperclip

    with _lock, _com_apartment():
        pyperclip.copy(content)

    _notify_clipboard(content)
    return len(content)


def _notify_clipboard(content: str) -> None:
    preview = content.strip().replace("\r", " ").replace("\n", " ")
    if len(preview) > 40:
        preview = preview[:40] + "…"
    try:
        from plyer import notification

        notification.notify(
            title="HanDeck 剪贴板",
            message=preview or "（空内容）",
            app_name="HanDeck",
            timeout=4,
        )
    except Exception as exc:  # 通知是锦上添花，失败只记日志
        logger.debug("剪贴板气泡通知失败: %s", exc)
