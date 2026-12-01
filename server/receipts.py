"""动作执行回执：命令跑成什么样，留在内存里给手机端回看。

只存内存，不落盘——这是「刚才那下到底发生了啥」的现场，不是长期日志
（长期归档看 handeck.log）。单条最多留 8KB，执行结束就把整个现场随
ACTION_RECEIPT 发给手机，服务端不再保留副本。

并发：命令的输出在 asyncio 任务里喂进来，同一个窗口里可能有好几个在执行，
用一个锁串行化，锁里只做字符串拼接，不会卡住事件循环。
"""

from __future__ import annotations

import itertools
import threading
import time
from dataclasses import dataclass, field

TEXT_LIMIT = 8000  # stdout / stderr 各自最多留多少字符，超出只留前面并标记

_lock = threading.Lock()
_seq = itertools.count(1)


@dataclass
class Run:
    """一次执行的全部现场。"""

    run_id: str
    action_id: str
    title: str
    device_name: str
    started_at: int  # epoch 毫秒
    status: str = "running"  # running | ok | failed | timeout | cancelled
    exit_code: int | None = None
    ended_at: int | None = None
    duration_ms: int | None = None
    stdout: str = ""
    stderr: str = ""
    dropped: int = 0  # 超出 TEXT_LIMIT 被丢掉的字符数
    cancelled: bool = False  # 手机按了「强制结束」，收尾时状态写成 cancelled
    # 被停掉的原因：idle（长时间没输出）/ max（总时长到顶）。手机据此说清是
    # 「它卡在等输入」还是「它真的慢」，这才是用户判断下一步的依据。
    stopped: str | None = None
    # 最后一次收到输出的时刻（monotonic）：空闲判定只读它，不进回执。
    last_output_at: float = field(default_factory=time.monotonic)

    def to_payload(self) -> dict[str, object]:
        return {
            "run_id": self.run_id,
            "action_id": self.action_id,
            "title": self.title,
            "device_name": self.device_name,
            "status": self.status,
            "exit_code": self.exit_code,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "duration_ms": self.duration_ms,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "truncated": self.dropped > 0,
            "stopped": self.stopped,
        }


def begin(action_id: str, title: str, device_name: str) -> Run:
    now = int(time.time() * 1000)
    run = Run(
        run_id=f"{now}-{next(_seq)}",
        action_id=action_id,
        title=title,
        device_name=device_name,
        started_at=now,
    )
    return run


def feed(run: Run, stream: str, text: str) -> None:
    """把一块输出并进记录。超出上限的部分丢掉，但要记住丢过。

    顺手记下「最后一块输出是什么时候来的」——空闲判定问的就是这个数，
    跟这条命令吐了多久、吐了多少都无关。
    """
    if not text:
        return
    with _lock:
        run.last_output_at = time.monotonic()
        current = run.stdout if stream == "stdout" else run.stderr
        room = TEXT_LIMIT - len(current)
        if room <= 0:
            run.dropped += len(text)
            return
        chunk = text[:room]
        if len(text) > room:
            run.dropped += len(text) - room
        if stream == "stdout":
            run.stdout = current + chunk
        else:
            run.stderr = current + chunk


def finish(run: Run, status: str, exit_code: int | None) -> None:
    with _lock:
        run.status = "failed" if status == "ok" and exit_code not in (0, None) else status
        run.exit_code = exit_code
        run.ended_at = int(time.time() * 1000)
        run.duration_ms = max(0, run.ended_at - run.started_at)
