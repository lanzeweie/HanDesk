"""跨平台子进程的统一入口。

命令包装、找首 token 的真实程序、判 PE 子系统、起脱钩进程、收进程树、
按块解控制台编码——这些事在「手机执行自定指令」和「编辑器测试命令」两条
链路上是完全一样的。Windows 保留 cmd / PowerShell、PE 与 taskkill 逻辑；
Linux 使用 sh / bash、POSIX 参数解析与 psutil 进程树。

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
import signal
import subprocess
import sys
import time

logger = logging.getLogger(__name__)

_IS_WINDOWS = sys.platform == "win32"

# 平台复合命令构造符：出现任何一个就说明这不是一个「首 token=程序」的简单命令，
# 不能绕过 shell 直接起，否则参数里的重定向/管道会被当成普通字符串。
_SHELL_META = set("|&<>%^") if _IS_WINDOWS else set(";()|&<>$\n`")


def is_windows_platform() -> bool:
    return _IS_WINDOWS


def supported_shells() -> tuple[str, ...]:
    """返回当前平台可执行的 Shell 名称。"""
    return ("cmd", "powershell") if _IS_WINDOWS else ("sh", "bash")


def default_shell() -> str:
    """返回当前平台编辑器的默认 Shell。"""
    return "cmd" if _IS_WINDOWS else "sh"


def is_supported_shell(shell_kind: str | None) -> bool:
    value = str(shell_kind or "").strip().lower()
    return value in supported_shells()


def normalize_shell(shell_kind: str | None) -> str:
    """把卡片里的 Shell 归一到当前平台支持项；不认识时回默认值。"""
    value = str(shell_kind or "").strip().lower()
    return value if value in supported_shells() else default_shell()


def wrap_command(command: str, shell_kind: str) -> list[str]:
    """按当前平台与用户选择的 Shell 包装命令。"""
    if _IS_WINDOWS:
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
    if shell_kind == "sh":
        return ["/bin/sh", "-c", command]
    if shell_kind == "bash":
        return ["/bin/bash", "-c", command]
    raise ValueError(f"当前平台不支持该 Shell：{shell_kind}")


def first_token_executable(command: str) -> str | None:
    """命令首 token 若指向真实存在的程序，返回其路径；复合命令一律返回 None。"""
    if any(ch in command for ch in _SHELL_META):
        return None
    try:
        tokens = shlex.split(command, posix=not _IS_WINDOWS)
    except ValueError:
        return None
    if not tokens:
        return None
    first = tokens[0] if not _IS_WINDOWS else tokens[0].strip('"')
    if not first:
        return None
    if os.path.isabs(first) or os.sep in first or (os.altsep and os.altsep in first):
        return first if os.path.isfile(first) else None
    return shutil.which(first)


def is_gui_subsystem(exe_path: str) -> bool:
    """读 PE 头 Subsystem：2 = GUI 程序，3 = 控制台程序。"""
    if not _IS_WINDOWS:
        return False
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
    if not _IS_WINDOWS:
        return None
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


def launch_detached(command: str, shell_kind: str | None = None, hidden: bool = True) -> None:
    """启动即返回。程序找不到时抛 FileNotFoundError，仍然能报给手机。"""
    shell_kind = shell_kind or default_shell()
    popen_kwargs = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if _IS_WINDOWS:
        popen_kwargs["creationflags"] = hidden_flags(hidden)
    else:
        popen_kwargs["start_new_session"] = True
    subprocess.Popen(
        program_args(command, shell_kind),
        **popen_kwargs,
    )


class StreamDecoder:
    """控制台输出的编码靠猜：中文 Windows 的 cmd 吐 GBK，有的工具吐 UTF-8。

    第一块定调子，之后一直按同一套解；被判成 UTF-8 而实际上块尾切断了一个
    汉字时用 `errors="replace"` 兜住，丢一个字符也不让整次执行炸掉。
    """

    def __init__(self) -> None:
        if _IS_WINDOWS:
            self._decoder = None
        else:
            self._decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")

    def feed(self, chunk: bytes) -> str:
        if _IS_WINDOWS and self._decoder is None:
            try:
                chunk.decode("utf-8")
                charset = "utf-8"
            except UnicodeDecodeError:
                charset = "gbk"
            self._decoder = codecs.getincrementaldecoder(charset)(errors="replace")
        return self._decoder.decode(chunk)


def _live_pgid_procs(pgid: int) -> list:
    import psutil

    members = []
    for proc in psutil.process_iter():
        try:
            if os.getpgid(proc.pid) != pgid:
                continue
            if proc.status() == psutil.STATUS_ZOMBIE:
                continue
            members.append(proc)
        except (
            psutil.NoSuchProcess,
            psutil.ZombieProcess,
            psutil.AccessDenied,
            ProcessLookupError,
            PermissionError,
            OSError,
        ):
            continue
    return members


def _kill_tree_linux(pid: int) -> bool:
    """POSIX 下结合进程树与进程组收尾，避免中间进程退出后漏杀孤儿孙进程。"""
    import psutil

    my_pgid = os.getpgrp()
    root = None
    try:
        candidate = psutil.Process(pid)
        if candidate.status() != psutil.STATUS_ZOMBIE:
            root = candidate
    except (psutil.NoSuchProcess, psutil.ZombieProcess):
        root = None
    except psutil.AccessDenied as exc:
        logger.warning("无法访问 Linux 进程 %s：%s", pid, exc)
        return False

    target_pgid: int | None = None
    if root is not None:
        try:
            pgid = os.getpgid(pid)
            if pgid == pid and pgid > 1 and pgid != my_pgid:
                target_pgid = pgid
        except (ProcessLookupError, PermissionError, OSError):
            pass
    elif pid > 1 and pid != my_pgid:
        try:
            os.killpg(pid, 0)
            target_pgid = pid
        except (ProcessLookupError, PermissionError, OSError):
            target_pgid = None

    children = []
    if root is not None:
        try:
            children = root.children(recursive=True)
        except (psutil.NoSuchProcess, psutil.ZombieProcess):
            children = []
        except psutil.Error as exc:
            logger.debug("读取 Linux 子进程树失败（%s）：%s", pid, exc)
            children = []

    target_map: dict[int, object] = {}
    for proc in list(reversed(children)) + ([root] if root is not None else []):
        target_map[proc.pid] = proc
    if target_pgid is not None:
        for proc in _live_pgid_procs(target_pgid):
            target_map.setdefault(proc.pid, proc)
    targets = list(target_map.values())

    if not targets:
        return True

    for proc in targets:
        try:
            proc.terminate()
        except (psutil.NoSuchProcess, psutil.ZombieProcess):
            continue
        except psutil.AccessDenied as exc:
            logger.warning("终止 Linux 进程 %s 被拒绝：%s", proc.pid, exc)

    if target_pgid is not None:
        try:
            os.killpg(target_pgid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        except PermissionError as exc:
            logger.warning("终止 Linux 进程组 %s 被拒绝：%s", target_pgid, exc)
        except OSError as exc:
            logger.debug("发送 SIGTERM 到进程组 %s 失败：%s", target_pgid, exc)

    _, alive = psutil.wait_procs(targets, timeout=1.0)
    if target_pgid is not None:
        alive_by_pid = {proc.pid: proc for proc in alive}
        for proc in _live_pgid_procs(target_pgid):
            alive_by_pid.setdefault(proc.pid, proc)
        alive = list(alive_by_pid.values())

    if not alive:
        return True

    killpg_denied = False
    for proc in alive:
        try:
            proc.kill()
        except (psutil.NoSuchProcess, psutil.ZombieProcess):
            continue
        except psutil.AccessDenied as exc:
            logger.warning("强杀 Linux 进程 %s 被拒绝：%s", proc.pid, exc)

    if target_pgid is not None:
        try:
            os.killpg(target_pgid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except PermissionError as exc:
            logger.warning("强杀 Linux 进程组 %s 被拒绝：%s", target_pgid, exc)
            killpg_denied = True
        except OSError as exc:
            logger.debug("发送 SIGKILL 到进程组 %s 失败：%s", target_pgid, exc)

    _, alive = psutil.wait_procs(alive, timeout=0.5)
    if target_pgid is not None:
        alive_by_pid = {proc.pid: proc for proc in alive}
        for proc in _live_pgid_procs(target_pgid):
            alive_by_pid.setdefault(proc.pid, proc)
        alive = list(alive_by_pid.values())

    if killpg_denied:
        return False

    for proc in alive:
        try:
            if proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE:
                return False
        except (psutil.NoSuchProcess, psutil.ZombieProcess):
            continue
        except psutil.AccessDenied as exc:
            logger.warning("检查 Linux 进程 %s 状态被拒绝：%s", proc.pid, exc)
            return False
    return True


def kill_tree_sync(pid: int) -> bool:
    """同步终止整棵进程树，供 GUI 后台线程等无法 await 的调用方使用。"""
    if _IS_WINDOWS:
        detail = ""
        for attempt in range(2):
            if attempt:
                time.sleep(0.3)
            try:
                done = subprocess.run(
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
    return _kill_tree_linux(pid)


async def kill_tree(pid: int) -> bool:
    """收掉整棵进程树，返回是否真的收掉了。

    cmd.exe 被结束不代表它启动的子进程结束，所以必须带 /T。父进程先死、
    子进程还在退出中间态时第一次 taskkill 常报「拒绝访问」，隔一下再收一次
    就干净了；两次都失败才算真没权限，那次必须把 stderr 留下来——一声不吭的
    「按了结束没反应」是最难查的一种 bug。
    """
    if not _IS_WINDOWS:
        return await asyncio.to_thread(kill_tree_sync, pid)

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
