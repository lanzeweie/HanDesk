"""HanDeck 服务端唯一启动入口。

主线程跑 wx 事件循环（托盘 + 配对窗口 + 编辑器），后台线程跑 uvicorn
（FastAPI WebSocket）、mDNS 与 watchdog。任何跨线程向 GUI 的通知都走
`wx.CallAfter`，任何跨线程向网络推送都走 `ws_handler.push_event`。

GUI 下的启动顺序：托盘第一个就绪（它是用户唯一有感知的入口），uvicorn / mDNS /
watchdog 随后在 `handeck-startup` 线程里依次拉起，端口起不来时再回 GUI 线程提示。

`--headless` 只用于无桌面环境的联调与 CI：跳过 wx，其余子系统照常启动，
这样能用 WebSocket 客户端把协议跑通，而不需要真的弹出托盘图标。
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import stat
import sys
import threading
import time
from contextlib import asynccontextmanager
from logging.handlers import RotatingFileHandler

import uvicorn
from fastapi import FastAPI

from config import store
from community import routes as community_routes
from discovery.mdns import MDNSService
from editor.routes import router as editor_router
from monitor import hw_monitor
import icon_cache
import ws_handler
from auth import pairing

logger = logging.getLogger("handeck")

_IS_WINDOWS = sys.platform == "win32"
_IS_LINUX = sys.platform.startswith("linux")

MUTEX_NAME = "Global\\HanDeck_Server_SingleInstance_Mutex"
MUTEX_NAME_HEADLESS = "Global\\HanDeck_Server_SingleInstance_Mutex_Headless"
LOG_FILE_NAME = "handeck.log"
LOG_MAX_BYTES = 5 * 1024 * 1024
LOG_BACKUP_COUNT = 3
SERVER_START_TIMEOUT = 8.0


# --------------------------------------------------------------------------- #
# 单实例互斥
# --------------------------------------------------------------------------- #


class SingleInstanceLock:
    """单实例锁：Windows 用命名互斥体，Linux 用 XDG runtime 下的 flock。"""

    def __init__(self, name: str):
        self.name = name
        self.handle = None
        self.fd: int | None = None
        self.already_running = False
        self.error: str | None = None

    def _report_lock_warning(self, message: str) -> None:
        self.error = message
        if logging.getLogger().hasHandlers():
            logger.warning("%s", message)

    def acquire(self) -> bool:
        if not _IS_WINDOWS:
            return self._acquire_flock()
        return self._acquire_windows_mutex()

    def _acquire_windows_mutex(self) -> bool:
        import ctypes

        # 用独立 WinDLL(use_last_error=True) + ctypes.get_last_error()，避免共享
        # windll 与 GetLastError() 之间被其他调用改写错误码导致漏判。
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        ctypes.set_last_error(0)
        handle = kernel32.CreateMutexW(None, False, self.name)
        err = ctypes.get_last_error()
        if not handle:
            self.handle = None
            self.already_running = False
            self._report_lock_warning(f"创建单实例互斥体失败（错误码 {err}）")
            return False
        self.handle = handle
        self.already_running = err == 183  # ERROR_ALREADY_EXISTS
        return not self.already_running

    def _lock_path(self) -> str:
        lock_file = os.path.basename(self.name)
        runtime_dir = os.environ.get("XDG_RUNTIME_DIR")
        if runtime_dir and os.path.isdir(runtime_dir):
            return os.path.join(runtime_dir, lock_file)
        try:
            os.makedirs(store.DATA_DIR, exist_ok=True)
            return os.path.join(store.DATA_DIR, lock_file)
        except OSError:
            import tempfile

            uid = os.getuid() if hasattr(os, "getuid") else 0
            tmp_root = tempfile.gettempdir()
            user_dir = os.path.join(tmp_root, f"handeck-{uid}")
            try:
                os.makedirs(user_dir, mode=0o700, exist_ok=True)
                st = os.lstat(user_dir)
                if stat.S_ISDIR(st.st_mode) and st.st_uid == uid:
                    return os.path.join(user_dir, lock_file)
            except OSError:
                pass
            stem, ext = os.path.splitext(lock_file)
            return os.path.join(tmp_root, f"{stem}-{uid}{ext}")

    def _acquire_flock(self) -> bool:
        import fcntl

        path = self._lock_path()
        flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(path, flags, 0o600)
        except OSError as exc:
            self._report_lock_warning(f"创建单实例锁文件失败（{path}）：{exc}")
            return False
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or (
                hasattr(os, "getuid") and st.st_uid != os.getuid()
            ):
                os.close(fd)
                self._report_lock_warning(f"单实例锁文件类型或归属异常（{path}）")
                return False
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(fd)
            self.already_running = True
            return False
        except OSError as exc:
            os.close(fd)
            self._report_lock_warning(f"读取单实例锁失败（{path}）：{exc}")
            return False
        self.fd = fd
        return True

    def release(self) -> None:
        if self.fd is not None:
            try:
                import fcntl

                fcntl.flock(self.fd, fcntl.LOCK_UN)
            except OSError:
                pass
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = None
        if self.handle:
            import ctypes

            try:
                ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(self.handle))
            except Exception:
                pass
            self.handle = None


def _notify_already_running(silent: bool) -> None:
    message = "HanDeck 服务端已在运行中，请查看系统托盘。"
    if not _IS_WINDOWS:
        if logging.getLogger().hasHandlers():
            logger.warning(message)
        print(message, file=sys.stderr)
        return
    if silent:
        print(message)
        return
    import ctypes

    try:
        ctypes.windll.user32.MessageBoxW(0, message, "HanDeck", 0x40)
    except Exception:
        print(message)


def _has_package_identity() -> bool:
    """当前进程是否跑在 MSIX 包内（商店安装版）。

    包身份下点 HanDeck 发出的系统通知，Windows 会把它当成「激活应用」再拉起
    一个实例，即使应用已经处理过 NIN_BALLOONUSERCLICK（WindowsAppSDK #6031，
    系统侧行为，应用拦不住）。这种重复启动必须静默退出，否则用户点一下通知
    就等于又启动了一次程序。
    """
    if not _IS_WINDOWS:
        return False
    import msix_store

    return msix_store.has_package_identity()


# --------------------------------------------------------------------------- #
# 日志
# --------------------------------------------------------------------------- #


def setup_logging(*, with_console: bool, level: int = logging.INFO) -> None:
    os.makedirs(store.DATA_DIR, exist_ok=True)
    log_path = os.path.join(store.DATA_DIR, LOG_FILE_NAME)

    root = logging.getLogger()
    root.setLevel(level)
    for handler in list(root.handlers):
        root.removeHandler(handler)

    formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
    )
    file_handler = RotatingFileHandler(
        log_path, maxBytes=LOG_MAX_BYTES, backupCount=LOG_BACKUP_COUNT, encoding="utf-8"
    )
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)

    if with_console:
        stream = logging.StreamHandler()
        stream.setFormatter(formatter)
        root.addHandler(stream)

    # uvicorn 自己也会挂 logger，避免重复输出
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logging.getLogger(name).handlers = []
        logging.getLogger(name).propagate = True

    # 这两个库在 5 秒轮询下会刷大量无害噪音（WMI 探测失败、COM 释放细节）
    logging.getLogger("screen_brightness_control").setLevel(logging.ERROR)
    logging.getLogger("comtypes").setLevel(logging.WARNING)
    if not _IS_WINDOWS:
        # --verbose 下 watchdog 会为数据目录里的 handeck.log 自身写事件，
        # 再把调试日志写回同一个文件，形成日志自激。
        logging.getLogger("watchdog.observers").setLevel(logging.WARNING)


# --------------------------------------------------------------------------- #
# orderlist.json 热加载
# --------------------------------------------------------------------------- #


def _build_orderlist_watcher():
    from watchdog.events import (
        EVENT_TYPE_CLOSED,
        EVENT_TYPE_CREATED,
        EVENT_TYPE_DELETED,
        EVENT_TYPE_MODIFIED,
        EVENT_TYPE_MOVED,
        FileSystemEventHandler,
    )
    from watchdog.observers import Observer

    target = os.path.normcase(os.path.abspath(store.ORDERLIST_PATH))
    # Linux inotify 读文件也会发 opened / closed_no_write / attrib；
    # 必须只认真实变更事件，否则广播时重读 orderlist.json 会触发 closed_no_write 形成死循环。
    mutation_events = {
        EVENT_TYPE_CREATED,
        EVENT_TYPE_MODIFIED,
        EVENT_TYPE_MOVED,
        EVENT_TYPE_DELETED,
        EVENT_TYPE_CLOSED,
    }

    class OrderlistWatch(FileSystemEventHandler):
        """编辑器保存 / 手工编辑都会触发；原子替换产生的是 moved/created。"""

        def __init__(self) -> None:
            super().__init__()
            self._debounce: threading.Timer | None = None
            self._stopped = False
            self._lock = threading.Lock()

        def on_any_event(self, event) -> None:  # noqa: ANN001 - watchdog 事件
            if getattr(event, "is_directory", False):
                return
            if getattr(event, "event_type", "") not in mutation_events:
                return
            candidates = [
                getattr(event, "src_path", "") or "",
                getattr(event, "dest_path", "") or "",
            ]
            if not any(
                os.path.normcase(os.path.abspath(path)) == target
                for path in candidates
                if path
            ):
                return
            with self._lock:
                if self._stopped or _runtime.shutting_down.is_set():
                    return
                if self._debounce is not None:
                    self._debounce.cancel()
                self._debounce = threading.Timer(0.35, self._on_timer)
                self._debounce.daemon = True
                self._debounce.start()

        def stop(self) -> None:
            with self._lock:
                self._stopped = True
                if self._debounce is not None:
                    self._debounce.cancel()
                    self._debounce = None

        @classmethod
        def _on_timer(cls) -> None:
            if _runtime.shutting_down.is_set():
                return
            cls._broadcast()

        @staticmethod
        def _broadcast() -> None:
            logger.info("检测到 orderlist.json 变更，广播最新指令列表")
            ws_handler.push_orderlist()

    watcher = OrderlistWatch()
    observer = Observer()
    observer.daemon = True
    observer.schedule(watcher, store.DATA_DIR, recursive=False)
    orig_stop = observer.stop

    def _stop_observer() -> None:
        watcher.stop()
        orig_stop()

    observer.stop = _stop_observer
    return observer


# --------------------------------------------------------------------------- #
# 运行时上下文
# --------------------------------------------------------------------------- #


class AppRuntime:
    """GUI 与后台子系统之间共享的引用集合。"""

    def __init__(self) -> None:
        self.mdns = MDNSService()
        self.server: uvicorn.Server | None = None
        self.server_thread: threading.Thread | None = None
        self.loop: asyncio.AbstractEventLoop | None = None
        self.observer = None
        self.shutting_down = threading.Event()
        self.port: int | None = None

    @property
    def effective_port(self) -> int:
        return int(self.port or store.get_port())

    def refresh_network(self) -> None:
        """IP 或设备名变化后重播 mDNS（在被调用线程里同步执行）。"""
        if self.shutting_down.is_set():
            return
        ip = store.get_local_ipv4()
        # 用实际监听端口：--port 临时覆盖时，若按 id.json 里的端口广播，
        # 手机会连到一个没人监听的端口。
        port = self.effective_port
        try:
            self.mdns.ensure_ip(ip, port)
        except Exception:
            logger.exception("重播 mDNS 失败")


_runtime = AppRuntime()


# --------------------------------------------------------------------------- #
# FastAPI 应用
# --------------------------------------------------------------------------- #


@asynccontextmanager
async def _lifespan(app: FastAPI):
    loop = asyncio.get_running_loop()
    _runtime.loop = loop
    ws_handler.set_event_loop(loop)
    hw_monitor.start(loop)
    # 图标缓存在启动时就预热：手机第一次连上时直接命中磁盘，不用等第一次重绘。
    await asyncio.to_thread(icon_cache.warm, store.load_orderlist())
    logger.info("WebSocket 服务已就绪（端口 %s）", _runtime.effective_port)
    try:
        yield
    finally:
        hw_monitor.stop()


app = FastAPI(title="HanDeck", version=store.SERVER_VERSION, lifespan=_lifespan)
app.include_router(ws_handler.router)
app.include_router(icon_cache.router)
app.include_router(editor_router)
app.include_router(community_routes.router)


# --------------------------------------------------------------------------- #
# 后台服务
# --------------------------------------------------------------------------- #


def _run_uvicorn(port: int) -> None:
    config = uvicorn.Config(
        app,
        host="0.0.0.0",
        port=port,
        log_config=None,
        access_log=False,
        loop="asyncio",
        ws_ping_interval=180,
        ws_ping_timeout=30,
    )
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    _runtime.loop = loop
    _runtime.port = port
    ws_handler.set_event_loop(loop)

    server = uvicorn.Server(config)
    _runtime.server = server

    try:
        loop.run_until_complete(server.serve())
    except Exception:
        logger.exception("uvicorn 异常退出")
    finally:
        try:
            loop.close()
        except Exception:
            pass


def _start_server(port: int | None = None) -> bool:
    """启动 uvicorn 并等到真正开始监听。

    uvicorn 是先跑 lifespan 再 bind socket，所以必须看 `server.started`；
    只看 lifespan 完成会把「端口被占用」误判成启动成功。
    """
    target_port = int(port if port is not None else store.get_port())
    thread = threading.Thread(
        target=_run_uvicorn, args=(target_port,), name="handeck-uvicorn", daemon=True
    )
    _runtime.server_thread = thread
    thread.start()

    deadline = time.monotonic() + SERVER_START_TIMEOUT
    while time.monotonic() < deadline:
        server = _runtime.server
        if server is not None:
            if getattr(server, "started", False):
                return True
            if getattr(server, "should_exit", False):
                return False
        if not thread.is_alive():
            return False
        time.sleep(0.1)
    return False


def _start_services(target_port: int) -> bool:
    """启动网络与监听子系统：uvicorn → 配对回调 → mDNS → orderlist 监听。

    GUI 下这段在后台线程里跑，托盘已经先就绪；返回 False 表示 WebSocket 端口没起来。
    """
    if not _start_server(target_port):
        return False
    # 用户可能在启动途中就点了退出：别再把 mDNS / watchdog 拉起来。
    if _runtime.shutting_down.is_set():
        return True

    ws_handler.set_pairing_success_hook(
        lambda device_id, device_name: wx_call_safely(_notify_pairing_success, device_id, device_name)
    )

    # mDNS 注册（失败不致命：仍可用 IP + PIN 手动配对）
    ip = store.get_local_ipv4()
    port = _runtime.effective_port
    if _runtime.shutting_down.is_set():
        return True
    if not _runtime.mdns.start(ip, port):
        logger.warning("mDNS 注册失败，手机将无法自动发现本机（可手动输入 IP）")

    if _runtime.shutting_down.is_set():
        _runtime.mdns.stop()
        return True

    try:
        observer = _build_orderlist_watcher()
        if _runtime.shutting_down.is_set():
            _runtime.mdns.stop()
            return True
        observer.start()
        _runtime.observer = observer
        if _runtime.shutting_down.is_set():
            _runtime.observer = None
            observer.stop()
            observer.join(timeout=2)
            _runtime.mdns.stop()
            return True
    except Exception:
        logger.exception("启动 orderlist.json 监听失败，热更新将不可用")

    logger.info("服务已就绪：ws://%s:%s/ws", ip, port)
    return True


def _start_services_async(lock: SingleInstanceLock, target_port: int) -> None:
    """托盘线程之外的启动线程：成功就静默，失败回 GUI 线程提示并退出。"""
    if _start_services(target_port):
        return
    if _runtime.shutting_down.is_set():
        return
    logger.error("启动失败：WebSocket 端口 %s 被占用或被拦截", target_port)
    wx_call_safely(_startup_failed, lock, target_port)


def _startup_failed(lock: SingleInstanceLock, port: int) -> None:
    """GUI 线程：端口起不来时弹一句，然后按正常退出流程收尾。"""
    message = f"WebSocket 端口 {port} 启动失败，可能被其他程序占用。"
    if _IS_WINDOWS:
        import ctypes

        try:
            ctypes.windll.user32.MessageBoxW(0, message, "HanDeck", 0x10)
        except Exception:
            logger.exception("提示启动失败时出错")
    else:
        logger.error(message)
        shown = False
        try:
            import wx

            if _gui_bridge.app is not None:
                wx.MessageBox(message, "HanDeck", wx.OK | wx.ICON_ERROR)
                shown = True
        except Exception:
            logger.debug("显示启动失败对话框失败", exc_info=True)
        if not shown:
            print(message, file=sys.stderr)
    _perform_shutdown(lock, _gui_bridge.tray, _gui_bridge.app)


# --------------------------------------------------------------------------- #
# 退出
# --------------------------------------------------------------------------- #


def _kill_running_subprocesses() -> None:
    """退出时收掉仍在跑的自定指令与编辑器测试子进程树。"""
    from control import process
    from editor import routes as editor_routes

    async def _kill_all() -> None:
        pids = list(
            dict.fromkeys(ws_handler.running_pids() + editor_routes.running_test_pids())
        )
        if not pids:
            return
        logger.info("退出清理：结束 %s 个运行中的命令子进程", len(pids))
        await asyncio.gather(
            *(process.kill_tree(pid) for pid in pids), return_exceptions=True
        )

    loop = _runtime.loop
    if loop is not None and loop.is_running():
        future = asyncio.run_coroutine_threadsafe(_kill_all(), loop)
        try:
            future.result(timeout=6)
        except Exception:
            logger.warning("退出时结束子进程超时或失败", exc_info=True)
    elif ws_handler.running_pids() or editor_routes.running_test_pids():
        try:
            asyncio.run(_kill_all())
        except Exception:
            logger.warning("退出时结束子进程失败", exc_info=True)


def _perform_shutdown(lock: SingleInstanceLock, tray=None, wx_app=None) -> None:
    if _runtime.shutting_down.is_set():
        return
    _runtime.shutting_down.set()
    logger.info("开始优雅退出")

    try:
        ws_handler.schedule_close_all("user_exit")
    except Exception:
        logger.exception("广播下线通知失败")

    try:
        _kill_running_subprocesses()
    except Exception:
        logger.exception("清理运行中子进程失败")

    try:
        _runtime.mdns.stop()
    except Exception:
        logger.exception("停止 mDNS 失败")

    observer = _runtime.observer
    if observer is not None:
        try:
            observer.stop()
            observer.join(timeout=2)
        except Exception:
            logger.exception("停止 watchdog 失败")

    server = _runtime.server
    if server is not None:
        server.should_exit = True

    server_thread = _runtime.server_thread
    if (
        server_thread is not None
        and server_thread.is_alive()
        and server_thread is not threading.current_thread()
    ):
        server_thread.join(timeout=5.0)
        if server_thread.is_alive():
            logger.warning("uvicorn 线程在 5 秒内未退出，继续清理")

    if tray is not None:
        if not _IS_WINDOWS:
            try:
                from control import _linux_dbus

                _linux_dbus.set_osd_fallback_hook(None)
            except Exception:
                pass
        tray.shutdown()

    lock.release()

    if wx_app is not None:
        try:
            wx_app.ExitMainLoop()
        except Exception:
            pass

    logger.info("HanDeck 已退出")


# --------------------------------------------------------------------------- #
# 入口
# --------------------------------------------------------------------------- #


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="HanDeck", description="HanDeck 服务端")
    parser.add_argument(
        "--headless",
        action="store_true",
        help="不创建托盘与配对窗口（仅用于开发联调），其余服务照常启动",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help="临时覆盖监听端口（只对本次运行生效，不会写回 id.json）",
    )
    parser.add_argument(
        "--verbose", action="store_true", help="输出 DEBUG 级别日志到控制台"
    )
    parser.add_argument(
        "--pair",
        choices=["qr", "pin"],
        default=None,
        help="启动后立刻开启一次配对会话，把二维码内容或 6 位口令打到控制台（联调用）",
    )
    return parser.parse_args(argv)


def _configure_stdio() -> None:
    """让重定向后的控制台输出与日志文件同为 UTF-8，避免中文乱码。"""
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name, None)
        if stream is None:
            continue
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    _configure_stdio()

    # wxGTK 的 TaskBarIcon 依赖 XEmbed；GNOME/KDE 的 Wayland 会话只有
    # XWayland 存在时才提供 legacy tray。必须在 import wx 之前切后端。
    if (
        not args.headless
        and not _IS_WINDOWS
        and not os.environ.get("GDK_BACKEND")
        and os.environ.get("WAYLAND_DISPLAY")
        and os.environ.get("DISPLAY")
    ):
        os.environ["GDK_BACKEND"] = "x11"

    # 重复启动的提示是 Win32 MessageBox，在 wx 初始化之前就弹出并返回了。
    # DPI 感知必须比任何窗口更早生效，否则 125% / 150% 缩放下整窗被位图拉伸，字发虚。
    if not args.headless and _IS_WINDOWS:
        try:
            from gui import theme

            theme.enable_dpi_awareness()
        except Exception:
            logger.debug("提前启用 DPI 感知失败", exc_info=True)

    if _IS_WINDOWS:
        lock_name = MUTEX_NAME_HEADLESS if args.headless else MUTEX_NAME
    else:
        lock_name = "handeck-headless.lock" if args.headless else "handeck-gui.lock"
    lock = SingleInstanceLock(lock_name)
    if not lock.acquire():
        # 包内重复启动基本都是点系统通知时被 Windows 当成「激活应用」拉起来的，
        # 用户要的是点了没反应，所以不弹提示直接退出。
        if not args.headless and _has_package_identity():
            return 0
        if not lock.already_running:
            if not _IS_WINDOWS:
                detail = f"：{lock.error}" if lock.error else ""
                print(f"无法获取单实例锁，HanDeck 启动失败{detail}", file=sys.stderr)
                return 1
            if lock.error and not logging.getLogger().hasHandlers():
                print(f"HanDeck: {lock.error}", file=sys.stderr)
        _notify_already_running(args.headless)
        return 0

    first_run = store.init()
    setup_logging(
        with_console=args.headless or not store.FROZEN,
        level=logging.DEBUG if args.verbose else logging.INFO,
    )
    logger.info("HanDeck %s 启动（%s）", store.SERVER_VERSION, "headless" if args.headless else "GUI")

    _runtime.observer = None
    target_port = int(args.port or store.get_port())

    if args.headless:
        try:
            services_started = _start_services(target_port)
        except KeyboardInterrupt:
            # uvicorn 已经监听、mDNS 还没注册完时也会被 Ctrl-C 打断；Linux 先收尾，
            # 不让启动阶段绕过主循环的优雅退出。Windows 保持原有中断行为。
            if not _IS_LINUX:
                raise
            logger.info("收到中断信号")
            _perform_shutdown(lock)
            return 0
        if not services_started:
            message = f"启动失败：WebSocket 端口 {target_port} 被占用或被拦截"
            logger.error(message)
            if not _IS_WINDOWS:
                print(message, file=sys.stderr)
            lock.release()
            return 1
        ip = store.get_local_ipv4()
        port = _runtime.effective_port
        logger.info("headless 模式：WebSocket 监听 ws://0.0.0.0:%s/ws", port)
        if args.pair:
            session = pairing.start(
                args.pair,
                ip=ip,
                port=port,
                name=store.get_server_name(),
                mac=store.get_mac_address(),
            )
            print(f"HANDECK_PAIR_METHOD={session.method}", flush=True)
            print(f"HANDECK_PAIR_KEY={session.session_key}", flush=True)
            if session.method == "pin":
                print(f"HANDECK_PAIR_PIN={session.pin}", flush=True)
            else:
                print(f"HANDECK_PAIR_URL={session.qr_url}", flush=True)
        try:
            while not _runtime.shutting_down.is_set():
                time.sleep(0.5)
                if _runtime.server is not None and getattr(_runtime.server, "should_exit", False):
                    break
        except KeyboardInterrupt:
            logger.info("收到中断信号")
        _perform_shutdown(lock)
        return 0

    # GUI：托盘是用户唯一有感知的入口，先把它拉起来，其余服务丢后台线程。
    try:
        import wx

        from gui.tray import HanDeckTray
    except Exception:
        logger.exception("wxPython 初始化失败，无法创建托盘")
        lock.release()
        return 1

    # 托盘在 uvicorn 就绪前就要显示正确的端口与地址。
    _runtime.port = target_port
    ip = store.get_local_ipv4()

    # DPI 感知已在 main() 开头启用，这里直接建 App。
    wx_app = wx.App(False)
    wx_app.SetAppName("HanDeck")
    if not _IS_WINDOWS and hasattr(wx_app, "SetExitOnFrameDelete"):
        # Linux 托盘没有顶层窗口；即使 keepalive Frame 被系统销毁，也不要把
        # MainLoop 的退出权交给最后一个 Frame，只由托盘退出流程显式结束。
        wx_app.SetExitOnFrameDelete(False)
    tray = HanDeckTray(_runtime, on_exit=lambda: _perform_shutdown(lock, tray, wx_app))
    _gui_bridge.tray = tray
    _gui_bridge.app = wx_app
    # 第一次跑起来时提一嘴开机自启；等主循环跑起来再弹，气泡才有地方落。
    if first_run and not store.is_autostart_enabled():
        wx.CallLater(2000, tray.suggest_autostart)
    # 社区一键导入要问过用户才落盘；headless 不注册，按同意处理。
    community_routes.set_confirm_hook(_confirm_import)
    if not _IS_WINDOWS:
        from control import _linux_dbus

        _linux_dbus.set_osd_fallback_hook(
            lambda kind, value, muted: wx_call_safely(_show_linux_osd, kind, value, muted)
        )

    logger.info("托盘已就绪：%s（ws://%s:%s/ws）", store.get_server_name(), ip, target_port)
    threading.Thread(
        target=_start_services_async,
        args=(lock, target_port),
        name="handeck-startup",
        daemon=True,
    ).start()
    wx_app.MainLoop()

    # MainLoop 退出后补齐可能的残留清理
    _perform_shutdown(lock, tray, wx_app)
    return 0


class _GuiBridge:
    """从后台线程投递到 GUI 线程的最小桥。"""

    def __init__(self) -> None:
        self.tray = None
        self.app = None


_gui_bridge = _GuiBridge()


def wx_call_safely(func, *args) -> None:
    """后台线程 → GUI 线程（headless 下静默丢弃）。"""
    app = _gui_bridge.app
    if app is None:
        return
    try:
        import wx

        wx.CallAfter(func, *args)
    except Exception:
        logger.debug("投递 GUI 消息失败", exc_info=True)


def _notify_pairing_success(device_id: str, device_name: str) -> None:
    tray = _gui_bridge.tray
    if tray is not None:
        tray.notify_pairing(device_id, device_name)


def _show_linux_osd(kind: str, value: int, muted: bool) -> None:
    tray = _gui_bridge.tray
    if tray is not None:
        tray.show_osd(kind, value, muted=muted)


def _confirm_import(payload: dict) -> str:
    """社区导入的确认窗：asyncio 线程 → GUI 线程，阻塞到用户点完按钮。

    headless 不注册这个钩子，社区那边会按同意处理（不然 `--headless` 联调时
    这个接口没法用）。
    """
    from gui.import_dialog import ask

    return ask(payload)


if __name__ == "__main__":
    sys.exit(main())
