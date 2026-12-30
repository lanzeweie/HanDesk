"""WebSocket 连接管理与消息路由（唯一分发枢纽）。

连接生命周期：
    accept → AUTH_CHALLENGE → (PAIR_HELLO | AUTH_RESPONSE) → 就绪 → 消息路由

安全边界（ARCHITECTURE.md §1 / §7.4）：
* 网络上流动的只有 `action_id` 与结构化参数，从不出现 shell 字符串；
* 除高频 HID 帧外，所有帧都必须带合法 `sig` + 新鲜 `ts` + 未用过的 `nonce`，
  校验失败直接断开连接；
* `_exec` / `_handler` 只存在于服务端 orderlist.json，永不下发。

线程模型：本模块的收发都在 uvicorn 的 asyncio 循环里；GUI / watchdog /
hw_monitor 属于其他线程，只能通过 `push_event()` 这类同步包装函数调度回来。
"""

from __future__ import annotations

import asyncio
import importlib
import inspect
import json
import logging
import time
from dataclasses import dataclass, field

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

import receipts
import i18n
from auth import hmac_guard, pairing
from config import store
from control import brightness, clipboard, hid, media, process, volume

logger = logging.getLogger(__name__)

router = APIRouter()

# 错误码（ErrorCode RFC §8.4）
CODE_AUTH_SUCCESS = 1000
CODE_AUTH_CHALLENGE_TIMEOUT = 1001
CODE_AUTH_HMAC_MISMATCH = 1002
CODE_DEVICE_NOT_PAIRED = 1003
CODE_DEVICE_REVOKED = 1004
CODE_ACTION_NOT_IN_WHITELIST = 2001
CODE_ACTION_CONFIRM_REQUIRED = 2002
CODE_ACTION_EXEC_FAILED = 2003
CODE_TIMESTAMP_OUT_OF_WINDOW = 3001
CODE_NONCE_REPLAY_DETECTED = 3002
CODE_SERVER_CLOSING = 4002

AUTH_TIMEOUT_SECONDS = 10

# 卡片执行的两条线：连续多久没有输出算卡住，以及一条总时长兜底。
#
# 空闲判定优先：跑个脚本、装个包静默几十秒是正常的，按总时长一刀切会把正常执行
# 判成失败（用户看到的是「失败了」，而不是「还在跑」）；反过来，卡在等输入的
# 命令永远不会自己退出，所以总时长那条线也必须在。
#
# 卡片这里给 60 秒，比编辑器测试的 15 秒宽：编辑器是你在盯着屏幕看输出，15 秒
# 没动静就是真卡住；卡片是点一下就走，用户此刻可能正躺着等它跑完。
IDLE_TIMEOUT_SECONDS = 60
WAIT_TIMEOUT_SECONDS = 300
# 盯退出时每次等多久再看一眼输出时间，取 1 秒：判空闲最多晚 1 秒，代价可以忽略。
EXIT_POLL_SECONDS = 1.0

# 输出先攒一小会儿再推，避免 `ping -t` 这类命令把 WebSocket 刷满。
OUTPUT_FLUSH_SECONDS = 0.12
OUTPUT_FLUSH_BYTES = 4096

_HANDLER_MODULE_PREFIX = "control."

_loop: asyncio.AbstractEventLoop | None = None
_pairing_success_hook = None


class ActionExecutionError(RuntimeError):
    """orderlist 动作执行失败。"""


def set_event_loop(loop: asyncio.AbstractEventLoop) -> None:
    """由 main.py 在启动 uvicorn 前注入，供其他线程回推消息。"""
    global _loop
    _loop = loop


def set_pairing_success_hook(hook) -> None:
    """配对成功时通知 GUI（例如关闭二维码窗口 + 弹气泡）。"""
    global _pairing_success_hook
    _pairing_success_hook = hook


def _frame(event: str, payload: dict | None = None, *, status: str = "OK", code: int | None = None) -> dict:
    frame = {
        "event": event,
        "status": status,
        "payload": payload or {},
        "ts": int(time.time() * 1000),
    }
    if code is not None:
        frame["code"] = code
    return frame


@dataclass
class Connection:
    """一条已 accept 的 WebSocket 及其鉴权状态。"""

    websocket: WebSocket
    challenge: str
    device_id: str | None = None
    device_name: str | None = None
    session_key: str | None = None
    nonce_guard: hmac_guard.NonceGuard = field(default_factory=hmac_guard.NonceGuard)
    authenticated: bool = False
    connected_at: float = field(default_factory=time.time)
    _send_lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def send(self, frame: dict) -> None:
        async with self._send_lock:
            try:
                await self.websocket.send_text(json.dumps(frame, ensure_ascii=False))
            except (RuntimeError, WebSocketDisconnect):
                pass


class ConnectionManager:
    """device_id → Connection 的在线池。"""

    def __init__(self) -> None:
        self._active: dict[str, Connection] = {}

    @property
    def online_ids(self) -> list[str]:
        return list(self._active.keys())

    def is_online(self, device_id: str) -> bool:
        return device_id in self._active

    def get(self, device_id: str) -> Connection | None:
        return self._active.get(device_id)

    def _register(self, conn: Connection) -> None:
        if not conn.device_id:
            return
        previous = self._active.get(conn.device_id)
        if previous is not None and previous is not conn:
            # 同一设备重连：旧连接直接让位，避免两条连接抢同一份 state。
            logger.info("设备 %s 重新连接，关闭旧连接", conn.device_id)
            _spawn_background(self._close_quietly(previous))
        self._active[conn.device_id] = conn

    def _unregister(self, conn: Connection) -> None:
        if conn.device_id and self._active.get(conn.device_id) is conn:
            self._active.pop(conn.device_id, None)

    @staticmethod
    async def _close_quietly(conn: Connection) -> None:
        try:
            await conn.websocket.close(code=1000)
        except Exception:
            pass

    async def broadcast(self, frame: dict, *, exclude: str | None = None) -> None:
        targets = [c for c in self._active.values() if c.device_id != exclude]
        if not targets:
            return
        await asyncio.gather(*(c.send(frame) for c in targets), return_exceptions=True)

    async def disconnect_device(self, device_id: str, reason: str = "revoked") -> None:
        """编辑器撤销授权：踢掉连接并通知客户端清空本地密钥。"""
        conn = self._active.pop(device_id, None)
        if conn is None:
            return
        await conn.send(
            _frame("AUTH_FAIL", {"reason": reason}, status="ERROR", code=CODE_DEVICE_REVOKED)
        )
        await self._close_quietly(conn)

    async def close_all(self, reason: str = "user_exit") -> None:
        """服务端下线：先广播 SERVER_CLOSING，再关闭所有连接。"""
        if not self._active:
            return
        closing = _frame("SERVER_CLOSING", {"reason": reason}, code=CODE_SERVER_CLOSING)
        await self.broadcast(closing)
        connections = list(self._active.values())
        self._active.clear()
        await asyncio.gather(*(self._close_quietly(c) for c in connections), return_exceptions=True)


manager = ConnectionManager()


# --------------------------------------------------------------------------- #
# 硬件状态
# --------------------------------------------------------------------------- #


def _hw_state() -> dict:
    state: dict = {}
    try:
        state.update(volume.snapshot())
    except Exception as exc:
        logger.debug("读取音量失败: %s", exc)
    state.update(brightness.snapshot())
    return state


async def _hw_state_async() -> dict:
    return await asyncio.to_thread(_hw_state)


async def _telemetry_async() -> dict:
    """遥测快照：CPU / 内存 / GPU / 温度。"""
    import telemetry

    return await asyncio.to_thread(telemetry.snapshot)


# --------------------------------------------------------------------------- #
# orderlist 动作执行（白名单 + 内置 handler / 本地命令）
# --------------------------------------------------------------------------- #


def _import_handler(dotted: str):
    """只允许 `control.*` 下的内置驱动函数，杜绝配置里写出任意导入。"""
    if not dotted.startswith(_HANDLER_MODULE_PREFIX) or ".." in dotted:
        raise ActionExecutionError(i18n.t("非法 handler：{name}", name=dotted))
    module_name, _, func_name = dotted.rpartition(".")
    try:
        module = importlib.import_module(module_name)
    except ImportError as exc:
        raise ActionExecutionError(i18n.t("handler 模块不存在：{name}", name=module_name)) from exc
    func = getattr(module, func_name, None)
    if not callable(func):
        raise ActionExecutionError(i18n.t("handler 未实现：{name}", name=dotted))
    return func


def _render_command(command: str, value) -> str:
    """把滑块 / 开关的值插进命令模板。

    值只能是 JSON 标量，否则拒绝 —— 命令模板是本地受信配置，但插值内容是
    网络来的，必须挡住 `& calc` 这类拼接注入。
    """
    if "{value}" not in command:
        return command
    if isinstance(value, bool):
        rendered = "1" if value else "0"
    elif isinstance(value, (int, float)):
        rendered = str(value)
    else:
        raise ActionExecutionError(i18n.t("命令模板需要数值参数，但收到的值与类型不符"))
    return command.replace("{value}", rendered)


def _should_detach(item: dict, rendered: str) -> bool:
    """GUI 程序启动后不会自己退出，等它等于永远等不到回执。

    `_wait` 字段可以显式覆盖；Windows 没配时再按 PE 子系统判断。Linux 不读
    PE 头，只认 `_wait`，避免把普通命令误当成常驻 GUI 程序。
    """
    if "_wait" in item:
        return not bool(item["_wait"])
    if not process.is_windows_platform():
        return False
    exe = process.first_token_executable(rendered)
    return bool(exe and process.is_gui_subsystem(exe))


# --------------------------------------------------------------------------- #
# 回执：把命令的输出读出来、推给手机、留在内存
# --------------------------------------------------------------------------- #


async def _spawn_streaming(command: str, shell_kind: str, hidden: bool):
    """起进程并接住它的两个输出流；平台参数只在对应系统上传。"""
    kwargs: dict[str, object] = {
        "stdin": asyncio.subprocess.DEVNULL,
        "stdout": asyncio.subprocess.PIPE,
        "stderr": asyncio.subprocess.PIPE,
    }
    if process.is_windows_platform():
        kwargs["creationflags"] = process.hidden_flags(hidden)
    else:
        kwargs["start_new_session"] = True
    return await asyncio.create_subprocess_exec(
        *process.program_args(command, shell_kind),
        **kwargs,
    )


async def _kill_tree(proc) -> None:
    """薄包装：已经退了就没什么可收的，平台进程树收不掉才退回直接杀手上这个进程。"""
    if proc.returncode is not None:
        return
    if await process.kill_tree(proc.pid):
        return
    try:
        proc.kill()
    except ProcessLookupError:
        pass


async def _pump_stream(stream, run: receipts.Run, conn: Connection, live: bool, name: str) -> None:
    """边读边喂：进了内存记录；实时模式下再攒成小块推给手机。"""
    decoder = process.StreamDecoder()
    buffer: list[str] = []
    buffered = 0
    last_flush = time.monotonic()

    async def flush() -> None:
        nonlocal buffer, buffered, last_flush
        if not buffer:
            return
        text = "".join(buffer)
        buffer = []
        buffered = 0
        last_flush = time.monotonic()
        if live:
            await conn.send(
                _frame("ACTION_OUTPUT", {"run_id": run.run_id, "stream": name, "text": text})
            )

    while True:
        # 只在 read 返回之后才判断要不要 flush，会把「吐一行进度、不换行、然后
        # sleep」的那一小块永远扣在缓冲区里——命令明明活着，手机看到的却是卡住。
        # 给 read 本身加超时：到点先把攒着的推出去，再接着等下一块。
        try:
            chunk = await asyncio.wait_for(stream.read(OUTPUT_FLUSH_BYTES), OUTPUT_FLUSH_SECONDS)
        except asyncio.TimeoutError:
            await flush()
            continue
        if not chunk:
            break
        text = decoder.feed(chunk)
        if not text:
            continue
        receipts.feed(run, name, text)
        buffer.append(text)
        buffered += len(text)
        if buffered >= OUTPUT_FLUSH_BYTES or time.monotonic() - last_flush >= OUTPUT_FLUSH_SECONDS:
            await flush()
    await flush()


# run_id → (run, proc, conn)：手机随时可以按「强制结束」把某一次执行连根掐掉。
# 只留正在跑的；进程退出、回执发完就摘掉。
_RUNNING: dict[str, tuple[receipts.Run, object, "Connection"]] = {}


async def _wait_for_exit(proc, run: receipts.Run, timeout: float) -> str:
    """盯到进程退出，返回结束原因：`ok` / `idle`（长时间没输出）/ `max`（总时长到顶）。

    分片等不是为了轮询进程状态，是为了在「它还活着」的期间反复看一眼最后一块输出
    是什么时候来的。`proc.wait()` 被取消是安全的，可以一路等下去。
    """
    started = time.monotonic()
    while True:
        left = timeout - (time.monotonic() - started)
        if left <= 0:
            return "max"
        try:
            await asyncio.wait_for(proc.wait(), min(left, EXIT_POLL_SECONDS))
            return "ok"
        except asyncio.TimeoutError:
            pass
        # 输出时间是 receipts.feed 在喂数据时刷的，这里只读，不碰锁。
        if time.monotonic() - run.last_output_at >= IDLE_TIMEOUT_SECONDS:
            return "idle"


async def _supervise_run(run: receipts.Run, proc, conn: Connection, *, live: bool,
                         timeout: float | None, emit: bool = True) -> receipts.Run:
    """盯到进程结束：收尾输出、算出退出码、把最终回执推给手机。

    `emit=False` 是没勾回执的卡片：不推任何帧，结果留在 run 里交给调用方判断。
    """
    pumps = [
        asyncio.create_task(_pump_stream(proc.stdout, run, conn, live, "stdout")),
        asyncio.create_task(_pump_stream(proc.stderr, run, conn, live, "stderr")),
    ]
    reason: str | None = None
    try:
        reason = await _wait_for_exit(
            proc, run, timeout if timeout is not None else WAIT_TIMEOUT_SECONDS
        )
        if reason != "ok":
            run.stopped = reason
            await _kill_tree(proc)
            try:
                await asyncio.wait_for(proc.wait(), 5)
            except asyncio.TimeoutError:
                pass
        # 进程没了，管道可能还有孙进程写的尾巴；给一小段时间收干净再说结束。
        try:
            await asyncio.wait_for(asyncio.gather(*pumps, return_exceptions=True), 2)
        except asyncio.TimeoutError:
            pass
    finally:
        pending_pumps = [pump for pump in pumps if not pump.done()]
        for pump in pending_pumps:
            pump.cancel()
        try:
            if proc.returncode is None:
                await _kill_tree(proc)
            if pending_pumps:
                await asyncio.gather(*pending_pumps, return_exceptions=True)
        finally:
            if run.cancelled or reason is None:
                status = "cancelled"
            elif reason == "ok":
                status = "ok"
            else:
                status = "timeout"
            receipts.finish(run, status, proc.returncode)
            _RUNNING.pop(run.run_id, None)

    logger.info(
        "动作 %s 执行结束：%s%s（退出码 %s，%s 毫秒）",
        run.action_id,
        run.status,
        f"/{reason}" if reason != "ok" else "",
        run.exit_code,
        run.duration_ms,
    )
    if emit:
        await conn.send(_frame("ACTION_RECEIPT", run.to_payload()))
    return run


async def _start_run(item: dict, command: str, shell_kind: str, hidden: bool, conn: Connection, *,
                     wait: bool, timeout: float | None, emit: bool = True) -> receipts.Run:
    """建一次执行记录并开跑。wait=False 时立刻返回，进程在后台跑完自己推回执。"""
    run = receipts.begin(
        str(item.get("action_id") or ""),
        str(item.get("title") or ""),
        conn.device_name or "",
    )
    if emit:
        await conn.send(
            _frame(
                "ACTION_START",
                {
                    "action_id": run.action_id,
                    "run_id": run.run_id,
                    "title": run.title,
                    "started_at": run.started_at,
                    "live": wait,
                    # 这一帧只是「已开跑」，结论还在后面那帧 ACTION_RECEIPT 上。
                    "receipt_pending": True,
                },
            )
        )
    try:
        proc = await _spawn_streaming(command, shell_kind, hidden)
    except OSError as exc:
        # 程序找不到也是回执的一种：手机要能看见「它没能启动」，而不是一片空白。
        run.stderr = str(exc)
        receipts.finish(run, "failed", None)
        if emit:
            await conn.send(_frame("ACTION_RECEIPT", run.to_payload()))
        raise _ActionFailure(
            "exec_failed", i18n.t("命令无法启动：{error}", error=exc), code=CODE_ACTION_EXEC_FAILED
        ) from exc

    # 先登记再等：这期间手机按下「强制结束」要能按 run_id 找到它。
    _RUNNING[run.run_id] = (run, proc, conn)
    task = asyncio.create_task(
        _supervise_run(run, proc, conn, live=wait if emit else False, timeout=timeout, emit=emit)
    )
    if wait:
        return await task

    def _swallow(done: asyncio.Task) -> None:
        if done.cancelled():
            return
        error = done.exception()
        if error is not None:
            logger.warning("后台执行的收尾任务出错: %s", error)

    task.add_done_callback(_swallow)
    return run


def _last_line(text: str) -> str:
    """把满载的 stderr 压成一行——错误消息要能塞进手机的一条提示里。"""
    for line in reversed(text.strip().splitlines()):
        stripped = line.strip()
        if stripped:
            return stripped[:200]
    return ""


def _timeout_message(run: receipts.Run) -> str:
    """超时也分两种：没动静被停掉，和跑满总时长被停掉。

    这两种在用户那里的含义完全不同——前者多半是命令在等一个不会来的输入，
    后者是真的慢。只说「超时」，用户没法判断该改命令还是该等久一点。
    """
    if run.stopped == "idle":
        return i18n.t("{seconds} 秒没有任何输出，已经停掉", seconds=IDLE_TIMEOUT_SECONDS)
    return i18n.t("跑满 {seconds} 秒还没结束，已经停掉", seconds=WAIT_TIMEOUT_SECONDS)


def _exit_code_message(run: receipts.Run, detail: str) -> str:
    """非零退出的回执：退出码 + stderr 最后一行（有才带）。"""
    message = i18n.t("命令返回码 {code}", code=run.exit_code)
    return f"{message} — {detail}" if detail else message


def _coerce_value(item: dict, raw_value):
    """按卡片类型校验客户端传回的值。"""
    item_type = item.get("type")
    if item_type == "slider":
        if isinstance(raw_value, bool) or not isinstance(raw_value, (int, float)):
            raise ActionExecutionError(i18n.t("滑块动作需要数值"))
        minimum = item.get("min")
        maximum = item.get("max")
        value = float(raw_value)
        if isinstance(minimum, (int, float)):
            value = max(float(minimum), value)
        if isinstance(maximum, (int, float)):
            value = min(float(maximum), value)
        return int(value) if float(value).is_integer() else value
    if item_type == "toggle":
        if not isinstance(raw_value, bool):
            raise ActionExecutionError(i18n.t("开关动作需要布尔值"))
        return raw_value
    return None


async def _send_ack(conn: Connection | None, item: dict) -> None:
    """真正执行前先回一帧「已受理」。

    这类动作（内置 handler、不带回执的命令）不会自己推回执，手机端只能死等
    ACTION_DONE；先给一帧让它立刻解掉等待态。`receipt_pending=False` 就是
    「后面没有回执了，别等」，客户端据此决定弹不弹「已启动」。
    """
    if conn is None:
        return
    await conn.send(
        _frame(
            "ACTION_START",
            {
                "action_id": str(item.get("action_id") or ""),
                "title": str(item.get("title") or ""),
                "run_id": None,
                "live": False,
                "receipt_pending": False,
            },
        )
    )


async def _execute_action(payload: dict, conn: Connection | None = None) -> dict:
    action_id = str(payload.get("action_id") or "")
    extra: dict = {}
    item = store.find_action(action_id)
    if item is None:
        raise _ActionFailure(
            "not_in_whitelist",
            i18n.t("动作不在白名单内"),
            code=CODE_ACTION_NOT_IN_WHITELIST,
        )

    # 手机端只在按钮卡上弹确认；开关和滑块不会补 confirmed，校验放它们过去。
    if (
        item.get("type", "button") == "button"
        and item.get("require_confirm")
        and payload.get("confirmed") is not True
    ):
        raise _ActionFailure(
            "confirm_required",
            i18n.t("该动作需要二次确认"),
            code=CODE_ACTION_CONFIRM_REQUIRED,
        )

    value = _coerce_value(item, payload.get("value"))

    handler_path = item.get("_handler")
    command = item.get("_exec")

    # 开关的开 / 关各有一条命令，按目标状态选一条跑。
    if not handler_path and item.get("type") == "toggle":
        on_command = str(item.get("_exec_on") or "").strip()
        off_command = str(item.get("_exec_off") or "").strip()
        if on_command or off_command:
            command = on_command if value is True else off_command
            if not command:
                raise _ActionFailure(
                    "no_backend",
                    i18n.t("这个开关没写打开时执行的命令")
                    if value
                    else i18n.t("这个开关没写关闭时执行的命令"),
                    code=CODE_ACTION_EXEC_FAILED,
                )

    if handler_path:
        await _send_ack(conn, item)
        func = _import_handler(str(handler_path))
        try:
            result = func(value)
            if inspect.isawaitable(result):
                result = await result
        except ActionExecutionError:
            raise
        except Exception as exc:
            raise _ActionFailure(
                "handler_failed", i18n.t("动作执行失败：{error}", error=exc), code=CODE_ACTION_EXEC_FAILED
            ) from exc
        if isinstance(result, bool) and item.get("type") == "toggle":
            value = result
        elif isinstance(result, (int, float)) and not isinstance(result, bool) and item.get("type") == "slider":
            value = result
    elif command:
        rendered = _render_command(str(command), value)
        shell_kind = process.normalize_shell(item.get("_shell"))
        hidden = item.get("_hidden", True) is not False
        detached = _should_detach(item, rendered)
        if item.get("_receipt") and not detached and conn is not None:
            # 开了「显示回执」：输出要留下来给手机看，走流式执行这条新路。
            # 只有「等待完成」会走到这里：启动即走的进程在后台自己跑，手机端不消费
            # 它的输出，而 _supervise_run 的 60 秒空闲判定会把记事本这类永远不吐
            # 东西的 GUI 程序当成卡住杀掉。
            run = await _start_run(
                item,
                rendered,
                shell_kind,
                hidden,
                conn,
                wait=True,
                timeout=WAIT_TIMEOUT_SECONDS,
            )
            extra["run_id"] = run.run_id
            extra["receipt"] = run.to_payload()
            if run.status == "cancelled":
                # 用户在手机上按了强制结束：这是他要的结果，不算失败。
                extra["cancelled"] = True
            elif run.status == "timeout":
                raise _ActionFailure(
                    "exec_timeout", _timeout_message(run), code=CODE_ACTION_EXEC_FAILED
                )
            elif run.exit_code not in (0, None):
                detail = _last_line(run.stderr)
                raise _ActionFailure(
                    "exec_failed",
                    _exit_code_message(run, detail),
                    code=CODE_ACTION_EXEC_FAILED,
                )
        else:
            await _send_ack(conn, item)
            if detached:
                try:
                    await asyncio.to_thread(process.launch_detached, rendered, shell_kind, hidden)
                except OSError as exc:
                    raise _ActionFailure(
                        "exec_failed", i18n.t("命令无法启动：{error}", error=exc), code=CODE_ACTION_EXEC_FAILED
                    ) from exc
            else:
                # 没勾回执的卡片也走流式执行：只有看得见输出，才谈得上「多久没动静」。
                # 走 subprocess.run 那条路只能按总时长一刀切，和勾了回执的判定对不上。
                run = await _start_run(
                    item,
                    rendered,
                    shell_kind,
                    hidden,
                    conn,
                    wait=True,
                    timeout=WAIT_TIMEOUT_SECONDS,
                    emit=False,
                )
                if run.status == "timeout":
                    raise _ActionFailure(
                        "exec_timeout", _timeout_message(run), code=CODE_ACTION_EXEC_FAILED
                    )
                if run.exit_code not in (0, None):
                    detail = _last_line(run.stderr)
                    raise _ActionFailure(
                        "exec_failed",
                        _exit_code_message(run, detail),
                        code=CODE_ACTION_EXEC_FAILED,
                    )
    else:
        raise _ActionFailure(
            "no_backend", i18n.t("该动作没有配置执行源"), code=CODE_ACTION_EXEC_FAILED
        )

    # toggle / slider 的真实值写回 orderlist，重连后状态不漂移。
    # 写盘会触发 watchdog → 广播 ORDERLIST_PUSH，因此这里不再重复推送。
    if value is not None and item.get("type") in ("toggle", "slider"):
        if item.get("value") != value:
            store.update_action_value(action_id, value)

    return {"action_id": action_id, "value": value, **extra}


class _ActionFailure(Exception):
    def __init__(self, reason: str, message: str, *, code: int = CODE_ACTION_EXEC_FAILED):
        super().__init__(message)
        self.reason = reason
        self.message = message
        self.code = code


# --------------------------------------------------------------------------- #
# 单帧路由
# --------------------------------------------------------------------------- #


# 待执行的硬件目标：connection id -> {volume/muted/brightness}
_pending_hw: dict[int, dict] = {}
_hw_drain: dict[int, asyncio.Task] = {}


async def _handle_hw_set(conn: Connection, payload: dict) -> None:
    """合并高频硬件目标，只保证「最后一次拖动落点」生效。

    亮度走 DDC/CI，一次写入实测约 130ms；拖动时前端每 65ms 发一帧，
    逐帧串行执行会让队列越堆越长——松手后系统还在追逐几秒前的中间值
    （实测停在 87，而手指早就放开在 77）。这里改成覆盖式合并：新目标
    直接顶掉未执行的旧目标，由单个后台任务顺序执行。
    """
    wanted = {
        key: payload[key]
        for key in ("volume", "muted", "brightness")
        if payload.get(key) is not None
    }
    if not wanted:
        return

    key = id(conn)
    _pending_hw.setdefault(key, {}).update(wanted)
    task = _hw_drain.get(key)
    if task is None or task.done():
        _hw_drain[key] = asyncio.create_task(_drain_hw_set(conn, key))


async def _drain_hw_set(conn: Connection, key: int) -> None:
    try:
        while True:
            target = _pending_hw.pop(key, None)
            if not target:
                return

            def apply() -> None:
                if "volume" in target:
                    volume.set_volume(target["volume"])
                if "muted" in target:
                    volume.set_mute(target["muted"])
                if "brightness" in target:
                    brightness.set_brightness(target["brightness"])

            try:
                await asyncio.to_thread(apply)
            except Exception as exc:
                logger.warning("HW_SET 执行失败: %s", exc)
                # 失败的这一轮后面不会再有消费方，把积压值一起丢掉，别让 id(conn) 占着键。
                _pending_hw.pop(key, None)
                return
            # 回推真实生效值：系统可能把 72 映射成 71，不能让滑块停在乐观值上。
            await conn.send(_frame("HW_STATE_SYNC", await _hw_state_async()))
    finally:
        _hw_drain.pop(key, None)


async def _handle_action_exec(conn: Connection, payload: dict) -> None:
    action_id = str(payload.get("action_id") or "")
    try:
        result = await _execute_action(payload, conn)
    except _ActionFailure as failure:
        logger.info("动作 %s 被拒绝/失败：%s", action_id, failure.message)
        await conn.send(
            _frame(
                "ACTION_FAIL",
                {"action_id": action_id, "reason": failure.reason, "message": failure.message},
                status="ERROR",
                code=failure.code,
            )
        )
        return
    except ActionExecutionError as exc:
        # 参数类型不对、handler 路径非法、命令模板要不到数值，都从这里出去。
        logger.warning("动作 %s 参数或绑定非法：%s", action_id, exc)
        await conn.send(
            _frame(
                "ACTION_FAIL",
                {"action_id": action_id, "reason": "invalid_action", "message": str(exc)},
                status="ERROR",
                code=CODE_ACTION_EXEC_FAILED,
            )
        )
        return
    await conn.send(_frame("ACTION_DONE", result))


async def _handle_media_ctrl(conn: Connection, payload: dict) -> None:
    try:
        await media.media_cmd(str(payload.get("cmd") or ""))
    except ValueError as exc:
        logger.warning("非法媒体指令: %s", exc)
        return
    except Exception as exc:
        logger.warning("媒体指令执行失败: %s", exc)
        return
    await conn.send(_frame("MEDIA_UPDATED", await media.get_media_info()))


async def _handle_clipboard_push(conn: Connection, payload: dict) -> None:
    try:
        length = await asyncio.to_thread(clipboard.clipboard_write, payload.get("text", ""))
    except Exception as exc:
        logger.warning("写入剪贴板失败: %s", exc)
        await conn.send(
            _frame(
                "CLIPBOARD_OK",
                {"length": 0, "error": str(exc)},
                status="ERROR",
                code=CODE_ACTION_EXEC_FAILED,
            )
        )
        return
    await conn.send(_frame("CLIPBOARD_OK", {"length": length}))


async def _handle_cancel_run(conn: Connection, payload: dict) -> None:
    """手机按「强制结束」：把这次执行的整棵进程树掐掉。

    收尾仍走 `_supervise_run`：它发现进程没了就把状态写成 cancelled 并推回执，
    手机端不需要自己维护「已结束」的状态。
    """
    run_id = str(payload.get("run_id") or "").strip()
    entry = _RUNNING.get(run_id)
    if entry is None:
        logger.info("收到强制结束但这次执行已经不在跑：%s", run_id)
        await conn.send(
            _frame("CANCEL_ACK", {"run_id": run_id, "accepted": False, "reason": "not_running"})
        )
        return

    run, proc, owner = entry
    if owner is not conn:
        # 只有发起这次执行的那台设备能结束它。
        await conn.send(
            _frame("CANCEL_ACK", {"run_id": run_id, "accepted": False, "reason": "not_owner"})
        )
        return

    if not run.cancelled:
        run.cancelled = True
        logger.info("手机强制结束：%s（%s）", run.action_id, run_id)
        await _kill_tree(proc)
    await conn.send(_frame("CANCEL_ACK", {"run_id": run_id, "accepted": True}))


async def _route_frame(conn: Connection, frame: dict) -> None:
    frame_type = str(frame.get("type") or "")
    payload = frame.get("payload") or {}
    if not isinstance(payload, dict):
        payload = {}

    if frame_type == "PING":
        await conn.send(
            _frame("PONG", {"client_ts": payload.get("client_ts"), "server_ts": int(time.time() * 1000)})
        )
        return

    if frame_type == "GET_HW_STATE":
        await conn.send(_frame("HW_STATE_SYNC", await _hw_state_async()))
        return

    if frame_type == "GET_ORDERLIST":
        await conn.send(_frame("ORDERLIST_PUSH", {"items": store.public_orderlist()}))
        return

    if frame_type == "HW_SET":
        await _handle_hw_set(conn, payload)
        return

    if frame_type == "HID_MOUSE_MOVE":
        hid.mouse_move(payload.get("dx", 0), payload.get("dy", 0))
        return

    if frame_type == "HID_MOUSE_SCROLL":
        hid.mouse_scroll(payload.get("dy", 0))
        return

    if frame_type == "HID_MOUSE_CLICK":
        try:
            hid.mouse_click(str(payload.get("button") or "left"))
        except ValueError as exc:
            logger.warning("非法鼠标按键: %s", exc)
        return

    if frame_type == "HID_KEY_PRESS":
        try:
            hid.key_press(str(payload.get("key") or ""))
        except ValueError as exc:
            logger.warning("非法按键: %s", exc)
        return

    if frame_type == "MEDIA_CTRL":
        await _handle_media_ctrl(conn, payload)
        return

    if frame_type == "CLIPBOARD_PUSH":
        await _handle_clipboard_push(conn, payload)
        return

    if frame_type == "ACTION_EXEC":
        await _handle_action_exec(conn, payload)
        return

    if frame_type == "CANCEL_RUN":
        await _handle_cancel_run(conn, payload)
        return

    logger.debug("未知帧类型: %s", frame_type)


# --------------------------------------------------------------------------- #
# 配对与鉴权
# --------------------------------------------------------------------------- #


async def _handle_pair_hello(conn: Connection, frame: dict) -> bool:
    """返回 True 表示连接已可继续使用。"""
    payload = frame.get("payload") or {}
    device_id = str(payload.get("device_id") or "").strip()
    device_name = str(payload.get("device_name") or "").strip() or i18n.t("未命名设备")

    if not device_id:
        await conn.send(
            _frame("PAIR_FAIL", {"reason": "hmac_fail"}, status="ERROR", code=CODE_AUTH_HMAC_MISMATCH)
        )
        return False

    expected_key = pairing.current_key()
    if expected_key is None:
        logger.info("配对被拒（会话不存在或已过期）: %s", device_id)
        await conn.send(
            _frame("PAIR_FAIL", {"reason": "pair_expired"}, status="ERROR", code=CODE_AUTH_CHALLENGE_TIMEOUT)
        )
        return False

    ok, code = hmac_guard.verify_pair_signature(expected_key, frame)
    if not ok:
        logger.warning("配对帧签名不合法: %s", device_id)
        # 口令方式才计数：扫码的密钥是 32 字节随机值，猜不出来，也不必作废会话。
        pairing.register_failure()
        await conn.send(
            _frame("PAIR_FAIL", {"reason": "hmac_fail"}, status="ERROR", code=code or CODE_AUTH_HMAC_MISMATCH)
        )
        return False

    if store.find_device(device_id) is not None:
        logger.info("设备已配对过，拒绝重复配对: %s", device_id)
        await conn.send(
            _frame("PAIR_FAIL", {"reason": "already_paired"}, status="ERROR", code=CODE_DEVICE_NOT_PAIRED)
        )
        return False

    now = time.strftime("%Y-%m-%dT%H:%M:%S")
    # 名字只是显示标签，重复不冲突（身份是 device_id）；但列表里得能分清谁是谁。
    device_name = store.unique_device_name(device_name, device_id)
    store.upsert_device(
        {
            "device_id": device_id,
            "name": device_name,
            "session_key": expected_key,
            "paired_at": now,
            "last_seen": now,
        }
    )
    pairing.mark_paired(device_id)

    conn.device_id = device_id
    conn.device_name = device_name
    conn.session_key = expected_key

    logger.info("配对成功: %s（%s）", device_name, device_id)
    await conn.send(
        _frame(
            "PAIR_OK",
            {
                "device_name": store.get_server_name(),
                "server_version": store.SERVER_VERSION,
                # 配对时就记下这台电脑的稳定标识，之后换 IP 才能认回来。
                "server_id": store.get_server_id(),
            },
        )
    )
    hook = _pairing_success_hook
    if hook is not None:
        try:
            hook(device_id, device_name)
        except Exception:
            logger.exception("配对成功回调失败")
    return True


async def _handle_auth_response(conn: Connection, frame: dict) -> bool:
    payload = frame.get("payload") or {}
    device_id = str(payload.get("device_id") or "").strip()
    hmac_hex = str(payload.get("hmac") or "").strip().lower()

    if not device_id:
        await conn.send(
            _frame("AUTH_FAIL", {"reason": "missing_device_id"}, status="ERROR", code=CODE_DEVICE_NOT_PAIRED)
        )
        return False

    device = store.find_device(device_id)
    if device is None:
        logger.info("未配对设备尝试连接: %s", device_id)
        await conn.send(
            _frame("AUTH_FAIL", {"reason": "not_paired"}, status="ERROR", code=CODE_DEVICE_NOT_PAIRED)
        )
        return False

    session_key = str(device.get("session_key") or "")
    if not hmac_guard.verify_auth_response(session_key, conn.challenge, hmac_hex):
        logger.warning("鉴权失败（HMAC 不符）: %s", device_id)
        await conn.send(
            _frame("AUTH_FAIL", {"reason": "hmac_mismatch"}, status="ERROR", code=CODE_AUTH_HMAC_MISMATCH)
        )
        return False

    conn.device_id = device_id
    conn.device_name = str(device.get("name") or i18n.t("未知设备"))
    conn.session_key = session_key
    conn.authenticated = True
    manager._register(conn)
    store.touch_device(device_id)

    logger.info("设备已就绪: %s", conn.device_name)
    # 双向鉴权：客户端靠这条 HMAC 确认对面确实握着同一把 session_key，
    # 换 IP 后自动改写地址才有依据（否则伪造 mDNS + 假 AUTH_OK 就能劫持）。
    # 消息绑住服务端 challenge 与客户端 nonce，旧帧无法重放。
    client_nonce = str(frame.get("nonce") or "").strip()
    server_hmac = (
        hmac_guard.compute_hmac(session_key, f"server:{conn.challenge}:{client_nonce}")
        if client_nonce
        else ""
    )
    await conn.send(
        _frame(
            "AUTH_OK",
            {
                "server_name": store.get_server_name(),
                "server_time": int(time.time() * 1000),
                # 手机标题栏要显示版本号，AUTH_OK 是它拿到这个数最省事的地方。
                "server_version": store.SERVER_VERSION,
                # 稳定标识：换了 IP 手机靠它认回同一台电脑。
                "server_id": store.get_server_id(),
                **({"server_hmac": server_hmac} if server_hmac else {}),
            },
            code=CODE_AUTH_SUCCESS,
        )
    )
    # 媒体状态按 §8.3 在鉴权完成后主动推一次，手机端不必先问。
    try:
        await conn.send(_frame("MEDIA_UPDATED", await media.get_media_info()))
    except Exception as exc:
        logger.debug("推送媒体状态失败: %s", exc)
    # 遥测同理：刚连上就先把当前值推过去，手机状态条不用空着等下一个变化。
    try:
        await conn.send(_frame("TELEMETRY_UPDATED", await _telemetry_async()))
    except Exception as exc:
        logger.debug("推送遥测状态失败: %s", exc)
    return True


# --------------------------------------------------------------------------- #
# 连接主循环
# --------------------------------------------------------------------------- #


async def _reject_auth_timeout(conn: Connection) -> None:
    """窗口用完了：先告诉客户端原因再断开，别让它对着黑屏重连。"""
    logger.info("鉴权超时，断开连接: %s", conn.device_id or "unknown")
    await conn.send(
        _frame(
            "AUTH_FAIL",
            {"reason": "challenge_timeout"},
            status="ERROR",
            code=CODE_AUTH_CHALLENGE_TIMEOUT,
        )
    )
    await manager._close_quietly(conn)


async def _receive_loop(conn: Connection) -> None:
    # 鉴权窗口从连接建立那一刻算死，不按帧重置。按帧重算的话，未鉴权的连接
    # 只要一直刷垃圾帧就能把 10 秒续成无限，一个 IP 也能长期占住连接池。
    deadline = conn.connected_at + AUTH_TIMEOUT_SECONDS
    while True:
        timeout = None
        if not conn.authenticated:
            timeout = deadline - time.time()
            if timeout <= 0:
                await _reject_auth_timeout(conn)
                return
        try:
            raw = await asyncio.wait_for(conn.websocket.receive_text(), timeout=timeout)
        except asyncio.TimeoutError:
            await _reject_auth_timeout(conn)
            return

        try:
            frame = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            logger.warning("收到非 JSON 帧，忽略")
            continue
        if not isinstance(frame, dict):
            continue

        frame_type = str(frame.get("type") or "")

        if not conn.authenticated:
            if frame_type == "PAIR_HELLO":
                if not await _handle_pair_hello(conn, frame):
                    # 配对失败不立刻断开：客户端可能还要用同一连接重试 PIN。
                    continue
                continue
            if frame_type == "AUTH_RESPONSE":
                if not await _handle_auth_response(conn, frame):
                    await manager._close_quietly(conn)
                    return
                continue
            await conn.send(
                _frame(
                    "AUTH_FAIL",
                    {"reason": "not_authenticated"},
                    status="ERROR",
                    code=CODE_DEVICE_NOT_PAIRED,
                )
            )
            continue

        if frame_type in ("PAIR_HELLO", "AUTH_RESPONSE"):
            # 已鉴权连接重复走握手，直接忽略，避免状态被覆盖。
            continue

        ok, code = hmac_guard.verify_frame(frame, conn.session_key or "", conn.nonce_guard)
        if not ok:
            logger.warning(
                "帧校验失败（type=%s code=%s），断开 %s", frame_type, code, conn.device_id
            )
            await conn.send(
                _frame(
                    "AUTH_FAIL",
                    {"reason": "frame_rejected", "type": frame_type},
                    status="ERROR",
                    code=code or CODE_AUTH_HMAC_MISMATCH,
                )
            )
            await manager._close_quietly(conn)
            return

        # 开了回执的动作会在处理里一直等到进程退出（空闲判定 + 总时长兜底）。
        # 收帧循环是单线程顺序的，就地 await 会把同一条连接上的「强制结束」和
        # 后续所有帧一起堵在进程后面——按了结束却什么也没发生就是这么来的。
        # 只有 ACTION_EXEC 放后台跑，其余帧仍然顺序处理。
        if frame_type == "ACTION_EXEC":
            _spawn_frame_task(conn, frame)
            continue

        await _dispatch_frame(conn, frame)


async def _dispatch_frame(conn: Connection, frame: dict) -> None:
    """处理一帧，并把异常翻成 ACTION_FAIL——不留一个静默死掉的收发口。"""
    frame_type = str(frame.get("type") or "")
    try:
        await _route_frame(conn, frame)
    except Exception:
        logger.exception("处理帧 %s 时异常", frame_type)
        try:
            await conn.send(
                _frame(
                    "ACTION_FAIL",
                    {"action_id": (frame.get("payload") or {}).get("action_id"), "reason": "internal_error"},
                    status="ERROR",
                    code=CODE_ACTION_EXEC_FAILED,
                )
            )
        except Exception:
            logger.debug("连接已关闭，丢弃内部错误回执")


# 后台帧任务：连接断了也照常跑到自己的超时，不留下没人回收的任务。
# 一次性后台任务（不含帧语义）也从这里走，统一留强引用。
_BG_TASKS: set[asyncio.Task] = set()


def _spawn_background(coro) -> None:
    """登记一个后台任务：没人持有的任务在 3.12 里可能跑完前就被 GC 回收。"""
    task = asyncio.create_task(coro)
    _BG_TASKS.add(task)

    def _done(done: asyncio.Task) -> None:
        _BG_TASKS.discard(done)
        if not done.cancelled():
            done.exception()

    task.add_done_callback(_done)


def _spawn_frame_task(conn: Connection, frame: dict) -> None:
    _spawn_background(_dispatch_frame(conn, frame))


async def handle_connection(websocket: WebSocket) -> None:
    await websocket.accept()
    conn = Connection(websocket=websocket, challenge=hmac_guard.new_challenge())
    logger.info("新连接来自 %s", getattr(websocket.client, "host", "unknown"))
    # 握手首帧给出挑战值；`device_mac` 是口令配对的派生盐（PBKDF2(pin, mac)），
    # 手机不可能自己知道电脑网卡地址，只能由服务端给出。MAC 在局域网本来就可探测，
    # 真正的门槛是 6 位一次性口令 + 10 万次迭代 + 60 秒有效 + 连错 3 次作废。
    await conn.send(
        _frame(
            "AUTH_CHALLENGE",
            {
                "challenge": conn.challenge,
                "device_mac": store.get_mac_address(),
                # 客户端在回 HMAC 之前能据此避开「旧 IP 被另一台 HanDeck 占了」的误重配。
                # 它挡不住复制这个公开标识的冒牌主机，真正的门槛是 AUTH_OK 的 server_hmac。
                "server_id": store.get_server_id(),
            },
        )
    )
    try:
        await _receive_loop(conn)
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        # 新版 starlette 在客户端已经断开时抛 WebSocketDisconnected，跟正常断开是一回事，
        # 不能当成异常刷一整页堆栈把真问题埋掉。
        if type(exc).__name__ != "WebSocketDisconnected":
            logger.exception("WebSocket 连接异常")
    finally:
        manager._unregister(conn)
        logger.info("连接已关闭: %s", conn.device_name or "unknown")


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    await handle_connection(websocket)


# --------------------------------------------------------------------------- #
# 跨线程推送入口（供 hw_monitor / watchdog / GUI 调用）
# --------------------------------------------------------------------------- #


def push_event(event: str, payload: dict, *, code: int | None = None) -> None:
    """从非 asyncio 线程广播一个事件。"""
    loop = _loop
    if loop is None or not loop.is_running():
        logger.debug("事件循环尚未就绪，丢弃推送: %s", event)
        return
    frame = _frame(event, payload, code=code)

    async def _broadcast() -> None:
        try:
            await manager.broadcast(frame)
        except Exception:
            logger.exception("广播 %s 失败", event)

    asyncio.run_coroutine_threadsafe(_broadcast(), loop)


def push_orderlist() -> None:
    """orderlist.json 变更时调用。"""
    push_event("ORDERLIST_PUSH", {"items": store.public_orderlist()})


def push_server_info() -> None:
    """电脑改名 / 版本变更时调用。

    已经连着的手机不会重连，也就收不到新的 AUTH_OK，名字得主动推过去。
    """
    push_event(
        "SERVER_INFO",
        {"server_name": store.get_server_name(), "server_version": store.SERVER_VERSION},
    )


def push_media_state(state: dict) -> None:
    push_event("MEDIA_UPDATED", state)


def schedule_disconnect_device(device_id: str, reason: str = "revoked") -> None:
    """编辑器撤销设备授权时调用（GUI 线程 → asyncio 循环）。"""
    loop = _loop
    if loop is None or not loop.is_running():
        return
    asyncio.run_coroutine_threadsafe(manager.disconnect_device(device_id, reason), loop)


def schedule_close_all(reason: str = "user_exit") -> None:
    """托盘退出时调用，等待广播完成再继续清理。"""
    loop = _loop
    if loop is None or not loop.is_running():
        return
    future = asyncio.run_coroutine_threadsafe(manager.close_all(reason), loop)
    try:
        future.result(timeout=3)
    except Exception:
        logger.debug("关闭所有连接时超时或失败", exc_info=True)


def online_device_ids() -> list[str]:
    return manager.online_ids


def running_pids() -> list[int]:
    """返回仍在运行中的命令子进程 PID，供退出时回收进程树。"""
    return [
        proc.pid
        for _run, proc, _conn in list(_RUNNING.values())
        if getattr(proc, "returncode", None) is None and getattr(proc, "pid", None)
    ]
