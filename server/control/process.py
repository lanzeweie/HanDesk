"""Windows 子进程的统一入口。

命令包装、找首 token 的真实程序、判 PE 子系统、起脱钩进程、收进程树、
按块解控制台编码——这些事在「手机执行自定指令」和「编辑器测试命令」两条
链路上是完全一样的。以前各写一份（编辑器那份还得反过来 import ws_handler
借函数），调一个 bug 要改两处，改漏一处就变成「测试跑得通、手机上跑不通」。

这里只放和 asyncio 绑在一起的东西，`spawn_streaming` / `spawn_and_wait`
这类需要事件循环或调用方上下文的仍留在调用方。
"""

from __future__ import annotations

import asyncio
import codecs
import logging
import os
import shlex
import shutil
import subprocess

logger = logging.getLogger(__name__)

# cmd 的构造符：出现任何一个就说明这不是一个「首 token=程序」的简单命令，
# 不能绕过 shell 直接起，否则参数里的重定向会被当成普通字符串。
_SHELL_META = set("|&<>%^")


def wrap_command(command: str, shell_kind: str) -> list[str]:
    """按用户在编辑器里选的环境包装命令（cmd 或 PowerShell）。"""
    if shell_kind == "powershell":
        return [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            command,
        ]
    return ["cmd.exe", "/c", command]


def first_token_executable(command: str) -> str | None:
    """命令首 token 若指向真实存在的程序，返回其路径；复合命令一律返回 None。"""
    if any(ch in command for ch in _SHELL_META):
        return None
    try:
        tokens = shlex.split(command, posix=False)
    except ValueError:
        return None
    if not tokens:
        return None
    first = tokens[0].strip('"')
    if not first:
        return None
    if os.path.isabs(first) or os.sep in first or (os.altsep and os.altsep in first):
        return first if os.path.isfile(first) else None
    return shutil.which(first)


def is_gui_subsystem(exe_path: str) -> bool:
    """读 PE 头 Subsystem：2 = GUI 程序，3 = 控制台程序。"""
    try:
        with open(exe_path, "rb") as fh:
            if fh.read(2) != b"MZ":
                return False
            fh.seek(0x3C)
            pe_offset = int.from_bytes(fh.read(4), "little")
            fh.seek(pe_offset)
            if fh.read(4) != b"PE\0\0":
                return False
            # 跳过 PE 签名与 20 字节 COFF 头，直达 OptionalHeader.Subsystem
            fh.seek(pe_offset + 4 + 20 + 68)
            return int.from_bytes(fh.read(2), "little") == 2
    except (OSError, ValueError):
        return False


def hidden_flags(hidden: bool) -> int:
    """隐藏时不弹控制台窗口；`python -m compileall` 之类的黑框就是这么没的。"""
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) if hidden else 0


def _direct_args(command: str, shell_kind: str) -> list[str] | None:
    """能直起的程序就别套一层 cmd，返回 None 表示只能走 shell。"""
    exe = first_token_executable(command)
    if shell_kind == "powershell" or not exe:
        return None
    tokens = shlex.split(command, posix=False)
    # posix=False 会保留原始引号，交给 CreateProcess 前得自己剥掉。
    tokens = [t[1:-1] if len(t) > 1 and t[0] == t[-1] == '"' else t for t in tokens]
    return [exe] + tokens[1:]


def program_args(command: str, shell_kind: str) -> list[str]:
    """起进程用的 argv。

    套了 cmd，cmd 会一直挂着等 GUI 程序退出，回执永远等不到管道 EOF。
    """
    return _direct_args(command, shell_kind) or wrap_command(command, shell_kind)


def launch_detached(command: str, shell_kind: str = "cmd", hidden: bool = True) -> None:
    """启动即返回。程序找不到时抛 FileNotFoundError，仍然能报给手机。"""
    subprocess.Popen(
        program_args(command, shell_kind),
        creationflags=hidden_flags(hidden),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
    )


class StreamDecoder:
    """控制台输出的编码靠猜：中文 Windows 的 cmd 吐 GBK，有的工具吐 UTF-8。

    第一块定调子，之后一直按同一套解；被判成 UTF-8 而实际上块尾切断了一个
    汉字时用 `errors="replace"` 兜住，丢一个字符也不让整次执行炸掉。
    """

    def __init__(self) -> None:
        self._decoder = None

    def feed(self, chunk: bytes) -> str:
        if self._decoder is None:
            try:
                chunk.decode("utf-8")
                charset = "utf-8"
            except UnicodeDecodeError:
                charset = "gbk"
            self._decoder = codecs.getincrementaldecoder(charset)(errors="replace")
        return self._decoder.decode(chunk)


async def kill_tree(pid: int) -> bool:
    """taskkill /F /T 收掉整棵进程树，返回是否真的收掉了。

    cmd.exe 被结束不代表它启动的子进程结束，所以必须带 /T。父进程先死、
    子进程还在退出中间态时第一次 taskkill 常报「拒绝访问」，隔一下再收一次
    就干净了；两次都失败才算真没权限，那次必须把 stderr 留下来——一声不吭的
    「按了结束没反应」是最难查的一种 bug。
    """
    detail = ""
    for attempt in range(2):
        if attempt:
            await asyncio.sleep(0.3)
        try:
            done = await asyncio.to_thread(
                subprocess.run,
                ["taskkill", "/F", "/T", "/PID", str(pid)],
                capture_output=True,
                timeout=5,
                creationflags=hidden_flags(True),
            )
        except (OSError, subprocess.SubprocessError) as exc:
            detail = str(exc)
            continue
        if done.returncode == 0:
            return True
        detail = (done.stderr or b"").decode(errors="ignore").strip()
    logger.warning("taskkill 未能结束进程 %s：%s", pid, detail or "未知原因")
    return False
