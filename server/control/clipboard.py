"""剪贴板：手机文字快传到受控电脑。

Windows 保留 COM + `pyperclip` + `plyer` 气泡；Linux 按
`wl-copy` → `xclip` → `xsel` → `pyperclip` 写入，通知优先 `notify-send`。
通知失败不影响写入结果；所有外部工具缺失或拒绝时明确失败，不伪造成功。
"""

from __future__ import annotations

import contextlib
import logging
import os
import shutil
import signal
import subprocess
import sys
import threading
from typing import Iterator

logger = logging.getLogger(__name__)

_IS_WINDOWS = sys.platform == "win32"
_CLIPBOARD_TIMEOUT = 2.0
_NOTIFY_TIMEOUT = 1.5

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


def _linux_run_clipboard(args: list[str], content: str) -> bool:
    """把文本喂给会驻留等待的剪贴板进程；超时收掉整个进程组。"""
    env = os.environ.copy()
    env["LC_ALL"] = "C"
    try:
        proc = subprocess.Popen(
            args,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            env=env,
        )
    except OSError as exc:
        logger.debug("启动 %s 失败: %s", args[0], exc)
        return False
    try:
        proc.communicate(input=content.encode("utf-8"), timeout=_CLIPBOARD_TIMEOUT)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            try:
                proc.kill()
            except OSError:
                pass
        try:
            proc.communicate(timeout=0.5)
        except (subprocess.SubprocessError, OSError):
            pass
        logger.debug("%s 写入剪贴板超时", args[0])
        return False
    except OSError as exc:
        logger.debug("%s 写入剪贴板失败: %s", args[0], exc)
        return False
    return proc.returncode == 0


def _linux_clipboard_write(content: str) -> bool:
    for executable, args in (
        ("wl-copy", ["wl-copy"]),
        ("xclip", ["xclip", "-selection", "clipboard"]),
        ("xsel", ["xsel", "--clipboard", "--input"]),
    ):
        if shutil.which(executable) is None:
            continue
        if _linux_run_clipboard(args, content):
            return True

    try:
        import pyperclip

        pyperclip.copy(content)
        return True
    except Exception as exc:
        logger.debug("pyperclip 写入剪贴板失败: %s", exc)
        return False


def _notify_windows(content: str) -> None:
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


def _notify_linux(content: str) -> None:
    if shutil.which("notify-send") is None:
        logger.debug("notify-send 不存在，跳过剪贴板通知")
        return
    preview = content.strip().replace("\r", " ").replace("\n", " ").replace("\x00", "")
    if len(preview) > 40:
        preview = preview[:40] + "…"
    message = preview or "（空内容）"
    env = os.environ.copy()
    env["LC_ALL"] = "C"

    def _run() -> None:
        try:
            result = subprocess.run(
                ["notify-send", "--app-name=HanDeck", "--", "HanDeck 剪贴板", message],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=_NOTIFY_TIMEOUT,
                start_new_session=True,
                env=env,
                check=False,
            )
            if result.returncode != 0:
                logger.debug("notify-send 返回 %s", result.returncode)
        except (OSError, subprocess.SubprocessError) as exc:
            logger.debug("剪贴板通知失败: %s", exc)

    threading.Thread(target=_run, name="handeck-clipboard-notify", daemon=True).start()


def _notify_clipboard(content: str) -> None:
    if _IS_WINDOWS:
        _notify_windows(content)
    else:
        _notify_linux(content)


def clipboard_write(text: str, value=None) -> int:
    """把文本写入剪贴板，返回写入的字符数。"""
    payload = text if value is None else value
    content = "" if payload is None else str(payload)
    if _IS_WINDOWS:
        import pyperclip

        with _lock, _com_apartment():
            pyperclip.copy(content)
    else:
        with _lock:
            if not _linux_clipboard_write(content):
                raise RuntimeError("写入剪贴板失败：没有可用的剪贴板工具")

    _notify_clipboard(content)
    return len(content)
