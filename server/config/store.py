"""用户数据目录的持久化层。

Windows 数据放在 `%LOCALAPPDATA%\\HanDeck`，Linux 按 XDG 放在
`$XDG_DATA_HOME/HanDeck`（默认 `~/.local/share/HanDeck`），与安装目录分开，
避免程序安装目录不可写时配置存不下来。管理三份 JSON：`id.json`（本机标识与端口）、
`devices.json`（已配对设备白名单）、`orderlist.json`（指令白名单）。所有写操作走
「同目录临时文件 + os.replace」原子替换，避免 watchdog 与编辑器并发读到半截 JSON。
另有一份只读的 `community.json`（可选）：想换指令社区地址时手写 `{"url": "..."}` 放进去。
"""

from __future__ import annotations

import asyncio
import copy
import datetime
import json
import logging
import os
import re
import shutil
import socket
import sys
import tempfile
import threading
import uuid
from typing import Any
from urllib.parse import urlsplit

import psutil

logger = logging.getLogger(__name__)

# 打包后运行：PyInstaller 会置 sys.frozen；Nuitka 不置这个属性，只在编译后的模块里
# 留下 __compiled__ 标记。两种都要认，否则打包版会把 data/ 算到 dist 内部去。
FROZEN = bool(getattr(sys, "frozen", False) or "__compiled__" in globals())

if FROZEN:
    # PyInstaller onefile 会把 __file__ 指到临时解包目录，exe 所在目录才是安装目录。
    BASE_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_IS_WINDOWS = sys.platform == "win32"
_IS_LINUX = sys.platform.startswith("linux")


def _user_data_dir() -> str:
    """数据目录落在用户目录，不跟着安装目录走。"""
    if _IS_LINUX:
        root = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
        return os.path.join(os.path.expanduser(root), "HanDeck")
    root = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
    if not root:
        # 读不到 shell 文件夹变量时退回用户主目录，仍然不碰安装目录。
        return os.path.join(os.path.expanduser("~"), ".handeck")
    return os.path.join(root, "HanDeck")


DATA_DIR = _user_data_dir()
# 老版本把数据放在程序目录下的 data/：升级后搬一次，别丢已配对的手机和自定指令。
LEGACY_DATA_DIR = os.path.join(BASE_DIR, "data")
ID_PATH = os.path.join(DATA_DIR, "id.json")
DEVICES_PATH = os.path.join(DATA_DIR, "devices.json")
ORDERLIST_PATH = os.path.join(DATA_DIR, "orderlist.json")
COMMUNITY_PATH = os.path.join(DATA_DIR, "community.json")

SERVER_VERSION = "3.0.7"
DEFAULT_PORT = 5202

# 指令社区是公开的静态站点：自己配好的卡片导出成一段 JSON 贴上去，
# 别人复制下来导入就有一条一样的。程序不抓数据、不联网同步，只负责打开链接。
DEFAULT_COMMUNITY_URL = "https://zephyr8568.github.io/handeck-commands-hub/"

_AUTOSTART_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_AUTOSTART_NAME = "HanDeck"


def _linux_config_home() -> str:
    return os.path.expanduser(os.environ.get("XDG_CONFIG_HOME") or "~/.config")


def _linux_autostart_path() -> str:
    return os.path.join(_linux_config_home(), "autostart", "handeck.desktop")

# MSIX 版的 TaskId，与 打包资源/MSIX/AppxManifest.xml 的 StartupTask 一致。
_STARTUP_TASK_ID = "HanDeckStartup"
# StartupTaskState 里只有 ENABLED(2) 与 ENABLED_BY_POLICY(4) 算真的开着。
_STARTUP_ENABLED_STATES = (2, 4)

# 服务端专属字段：下发给客户端前必须剔除，保证底层执行源不外泄。
PRIVATE_FIELDS = ("_exec", "_exec_on", "_exec_off", "_handler")

# 虚拟网卡名关键字：取本机局域网 IP / MAC 时必须跳过，否则会把手机引到
# 不通的私有网段（VMware、Hyper-V、WSL、Tailscale 等）。
_VIRTUAL_ADAPTER_HINTS = (
    "vmware",
    "virtualbox",
    "vethernet",
    "hyper-v",
    "loopback",
    "wsl",
    "tailscale",
    "zerotier",
    "docker",
    "vpn",
    "tap-",
    "tun",
)

# 首次启动（或 orderlist.json 损坏）时写进手机的默认卡片：新装用户开箱就有锁屏、
# 睡眠、关机三张卡可用，不是一页空白。之后用户怎么删改都归编辑器管，这里不再插手。
_WINDOWS_DEFAULT_ORDERLIST: list[dict[str, Any]] = [
    {
        "action_id": "sys_lock_screen",
        "title": "一键锁屏",
        "subtitle": "离开座位快速锁定",
        "icon": "lock",
        "accent": "blue",
        "type": "button",
        "span": 1,
        "require_confirm": True,
        "confirm_msg": "确定要执行「一键锁屏」吗？",
        "_exec": "rundll32.exe user32.dll,LockWorkStation",
        "_shell": "cmd",
        "_wait": False,
        "_hidden": True,
        "_receipt": False,
    },
    {
        "action_id": "sys_sleep",
        "title": "电脑睡眠",
        "subtitle": "低功耗挂起快速唤醒",
        "icon": "moon",
        "accent": "red",
        "type": "button",
        "span": 1,
        "require_confirm": True,
        "confirm_msg": "确定要让电脑进入睡眠状态吗？",
        "_exec": "rundll32.exe powrprof.dll,SetSuspendState 0,1,0",
        "_shell": "cmd",
        "_wait": False,
        "_hidden": True,
        "_receipt": False,
    },
    {
        "action_id": "sys_shutdown",
        "title": "安全关机",
        "subtitle": "关闭远程主机电源",
        "icon": "power",
        "accent": "red",
        "type": "button",
        "span": 1,
        "require_confirm": True,
        "confirm_msg": "确定要关闭电脑吗？请确保重要文档已保存。",
        "_exec": "shutdown /s /t 10",
        "_shell": "cmd",
        "_wait": True,
        "_hidden": True,
        "_receipt": False,
    },
]

_LINUX_DEFAULT_ORDERLIST: list[dict[str, Any]] = [
    {
        "action_id": "sys_lock_screen",
        "title": "一键锁屏",
        "subtitle": "离开座位快速锁定",
        "icon": "lock",
        "accent": "blue",
        "type": "button",
        "span": 1,
        "require_confirm": True,
        "confirm_msg": "确定要执行「一键锁屏」吗？",
        "_exec": "loginctl lock-session",
        "_shell": "sh",
        "_wait": False,
        "_hidden": True,
        "_receipt": False,
    },
    {
        "action_id": "sys_sleep",
        "title": "电脑睡眠",
        "subtitle": "低功耗挂起快速唤醒",
        "icon": "moon",
        "accent": "red",
        "type": "button",
        "span": 1,
        "require_confirm": True,
        "confirm_msg": "确定要让电脑进入睡眠状态吗？",
        "_exec": "systemctl suspend",
        "_shell": "sh",
        "_wait": False,
        "_hidden": True,
        "_receipt": False,
    },
    {
        "action_id": "sys_shutdown",
        "title": "安全关机",
        "subtitle": "关闭远程主机电源",
        "icon": "power",
        "accent": "red",
        "type": "button",
        "span": 1,
        "require_confirm": True,
        "confirm_msg": "确定要关闭电脑吗？请确保重要文档已保存。",
        "_exec": "systemctl poweroff",
        "_shell": "sh",
        "_wait": True,
        "_hidden": True,
        "_receipt": False,
    },
]

DEFAULT_ORDERLIST: list[dict[str, Any]] = (
    _WINDOWS_DEFAULT_ORDERLIST if _IS_WINDOWS else _LINUX_DEFAULT_ORDERLIST
)

_locks: dict[str, threading.RLock] = {}
_locks_guard = threading.Lock()


def _lock_for(path: str) -> threading.RLock:
    """同一路径始终拿到同一把可重入锁。"""
    key = os.path.normcase(os.path.abspath(path))
    with _locks_guard:
        lock = _locks.get(key)
        if lock is None:
            lock = threading.RLock()
            _locks[key] = lock
        return lock


def read_json(path: str, default: Any = None) -> Any:
    """读取 JSON；文件缺失或内容损坏时返回 default 的深拷贝。

    用 `utf-8-sig` 读取以兼容 Windows 记事本等工具手改配置时带上的 UTF-8 BOM；
    写入仍保持无 BOM 的 `utf-8`。
    """
    with _lock_for(path):
        try:
            with open(path, "r", encoding="utf-8-sig") as fp:
                return json.load(fp)
        except FileNotFoundError:
            return copy.deepcopy(default)
        except (json.JSONDecodeError, OSError, ValueError) as exc:
            logger.warning("读取 %s 失败: %s", path, exc)
            return copy.deepcopy(default)


def write_json(path: str, data: Any) -> bool:
    """原子写入 JSON：写临时文件再替换，杜绝读到半截内容。"""
    with _lock_for(path):
        directory = os.path.dirname(path) or "."
        tmp_path = None
        try:
            os.makedirs(directory, exist_ok=True)
            fd, tmp_path = tempfile.mkstemp(dir=directory, prefix=".tmp_", suffix=".json")
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fp:
                json.dump(data, fp, indent=2, ensure_ascii=False)
                fp.flush()
                os.fsync(fp.fileno())
            os.replace(tmp_path, path)
            tmp_path = None
            return True
        except OSError as exc:
            logger.error("写入 %s 失败: %s", path, exc)
            return False
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass


def _now_iso() -> str:
    return datetime.datetime.now().replace(microsecond=0).isoformat()


def get_local_ipv4() -> str:
    """当前局域网 IPv4。

    优先用 UDP 连接探测系统实际出口（无需真的联网）；没有默认路由时退回
    遍历物理网卡，跳过回环与虚拟网卡。
    """
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(0.3)
            sock.connect(("8.8.8.8", 80))
            ip = sock.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
    except OSError:
        pass

    fallback = None
    try:
        for name, addrs in psutil.net_if_addrs().items():
            if any(hint in name.lower() for hint in _VIRTUAL_ADAPTER_HINTS):
                continue
            for addr in addrs:
                if addr.family != socket.AF_INET or not addr.address:
                    continue
                if addr.address.startswith("127.") or addr.address.startswith("169.254."):
                    continue
                if addr.address.startswith("192.168.") or addr.address.startswith("10."):
                    return addr.address
                if fallback is None:
                    fallback = addr.address
    except Exception as exc:  # psutil 在极端环境下也可能抛异常
        logger.warning("遍历网卡失败: %s", exc)

    return fallback or "127.0.0.1"


def get_mac_address() -> str:
    """当前活动网卡的 MAC（用作 PIN 派生的固定盐）。

    先按当前 IPv4 定位对应网卡，再退回第一个物理网卡，最后退回 uuid.getnode。
    """
    try:
        current_ip = get_local_ipv4()
        for name, addrs in psutil.net_if_addrs().items():
            if any(hint in name.lower() for hint in _VIRTUAL_ADAPTER_HINTS):
                continue
            mac = None
            has_current_ip = False
            for addr in addrs:
                if addr.family == socket.AF_INET and addr.address == current_ip:
                    has_current_ip = True
                elif addr.family == psutil.AF_LINK and addr.address:
                    mac = addr.address
            # 旧条件是 `mac and (has_current_ip or name not in ("", None))`，
            # 后半截恒为真，等于「随便一块有 MAC 的网卡就返回」，跟下面的兜底循环重复。
            if has_current_ip and mac:
                return mac.lower().replace("-", ":")
        # 没有匹配到当前 IP 的网卡：取第一个有 MAC 的物理网卡
        for name, addrs in psutil.net_if_addrs().items():
            if any(hint in name.lower() for hint in _VIRTUAL_ADAPTER_HINTS):
                continue
            for addr in addrs:
                if addr.family == psutil.AF_LINK and addr.address and len(addr.address) == 17:
                    return addr.address.lower().replace("-", ":")
    except Exception as exc:
        logger.warning("读取 MAC 失败: %s", exc)

    node = uuid.getnode()
    return ":".join(f"{(node >> shift) & 0xFF:02x}" for shift in range(40, -1, -8))


def _default_identity() -> dict[str, Any]:
    hostname = socket.gethostname() or "HanDeck"
    return {
        "name": hostname,
        "version": SERVER_VERSION,
        "created_at": _now_iso(),
        "port": DEFAULT_PORT,
        "lang": "system",
    }


def load_identity() -> dict[str, Any]:
    data = read_json(ID_PATH, None)
    if not isinstance(data, dict):
        return _default_identity()
    identity = _default_identity()
    identity.update(data)
    return identity


def save_identity(patch: dict[str, Any]) -> dict[str, Any]:
    """合并写入 id.json，返回合并后的完整内容。"""
    # 整段读改写放进同一把可重入文件锁，防止 wx 线程改语言与 uvicorn 线程改设备名互相覆盖。
    with _lock_for(ID_PATH):
        identity = load_identity()
        identity.update({k: v for k, v in patch.items() if v is not None})
        write_json(ID_PATH, identity)
        return identity


def get_server_name() -> str:
    name = str(load_identity().get("name") or "").strip()
    return name or socket.gethostname() or "HanDeck"


_server_id_cache: str | None = None


def get_server_id() -> str:
    """本机持久标识：换 IP、换网卡、改设备名都不变。

    手机端靠它在 mDNS 里认出「还是那台已配对的电脑」，把旧地址换成新地址。
    随机 UUID 不携带任何密钥信息，写进明文 mDNS 不增加暴露面。
    """
    global _server_id_cache
    if _server_id_cache:
        return _server_id_cache
    with _lock_for(ID_PATH):
        # 等锁期间可能已被另一个线程填好，进锁后再判一次。
        if _server_id_cache:
            return _server_id_cache
        identity = load_identity()
        server_id = str(identity.get("server_id") or "").strip()
        if not server_id:
            server_id = uuid.uuid4().hex
            identity["server_id"] = server_id
            # 写失败也留着本次运行的值：一次会话内身份必须稳定，下次启动再补。
            if write_json(ID_PATH, identity):
                logger.info("已生成本机标识（server_id）")
        _server_id_cache = server_id
        return server_id


def get_language() -> str:
    """界面语言偏好：system / zh / en。校验在 i18n 里做，这里只负责读写。"""
    return str(load_identity().get("lang") or "system").strip().lower()


def get_port() -> int:
    try:
        port = int(load_identity().get("port") or DEFAULT_PORT)
    except (TypeError, ValueError):
        return DEFAULT_PORT
    return port if 1 <= port <= 65535 else DEFAULT_PORT


def get_community_url() -> str:
    """指令社区地址：数据目录里的 `community.json` 写 `{"url": "..."}` 就能换。"""
    raw = read_json(COMMUNITY_PATH, None)
    if isinstance(raw, dict):
        url = str(raw.get("url") or "").strip()
        if url.startswith(("http://", "https://")):
            return url
    return DEFAULT_COMMUNITY_URL


def load_devices() -> list[dict[str, Any]]:
    raw = read_json(DEVICES_PATH, {"devices": []})
    if isinstance(raw, dict):
        devices = raw.get("devices")
    elif isinstance(raw, list):
        devices = raw
    else:
        devices = None
    if not isinstance(devices, list):
        return []
    return [item for item in devices if isinstance(item, dict) and item.get("device_id")]


def save_devices(devices: list[dict[str, Any]]) -> bool:
    return write_json(DEVICES_PATH, {"devices": devices})


def find_device(device_id: str) -> dict[str, Any] | None:
    for device in load_devices():
        if device.get("device_id") == device_id:
            return device
    return None


def unique_device_name(name: str, device_id: str) -> str:
    """给设备一个能分辨的显示名。

    身份永远是 device_id（UUID），重名不会互相顶替或顶掉授权；但设备列表是给人看的，
    两台都叫「我的手机」就没人分得清谁是谁，所以重名时补一段 device_id 短码。
    """
    base = (name or "").strip() or "未命名设备"
    taken = {d.get("name") for d in load_devices() if d.get("device_id") != device_id}
    if base not in taken:
        return base
    return f"{base} · {device_id[:4]}"


def upsert_device(device: dict[str, Any]) -> None:
    device_id = device.get("device_id")
    if not device_id:
        return
    with _lock_for(DEVICES_PATH):
        devices = load_devices()
        for index, existing in enumerate(devices):
            if existing.get("device_id") == device_id:
                merged = {**existing, **device}
                devices[index] = merged
                save_devices(devices)
                return
        devices.append(device)
        save_devices(devices)


def remove_device(device_id: str) -> bool:
    with _lock_for(DEVICES_PATH):
        devices = load_devices()
        remaining = [d for d in devices if d.get("device_id") != device_id]
        if len(remaining) == len(devices):
            return False
        save_devices(remaining)
        return True


def touch_device(device_id: str) -> None:
    """刷新 last_seen，用于设备页展示最近心跳时间。"""
    with _lock_for(DEVICES_PATH):
        devices = load_devices()
        changed = False
        for device in devices:
            if device.get("device_id") == device_id:
                device["last_seen"] = _now_iso()
                changed = True
                break
        if changed:
            save_devices(devices)


_ICON_NAME_RE = re.compile(r"^[a-z0-9-]{1,32}$")
_ICON_URL_MAX = 512
_ICON_URL_FORBIDDEN = re.compile(r'[\s"\'<>\x00-\x1f\x7f]')
# 编辑器已经不限制用户写多少字（卡上超了直接省略）。这两道只是数据层的兜底：
# 手改 orderlist.json 或社区导入塞进来一整篇文章时，别让广播和手机端被撑爆。
_TITLE_MAX = 200
_SUBTITLE_MAX = 400


def _normalize_icon(value: Any) -> str:
    """校验图标：允许内置图标名（[a-z0-9-]）或 http(s) 图片链接，其余一律落 circle。"""
    icon = str(value or "").strip()
    if not icon:
        return "circle"
    if _ICON_NAME_RE.fullmatch(icon):
        return icon
    if len(icon) <= _ICON_URL_MAX and not _ICON_URL_FORBIDDEN.search(icon):
        parts = urlsplit(icon)
        if parts.scheme.lower() in ("http", "https") and parts.netloc:
            return icon
    return "circle"


def _normalize_order_item(item: Any) -> dict[str, Any] | None:
    if not isinstance(item, dict):
        return None
    action_id = str(item.get("action_id") or "").strip()
    if not action_id:
        return None
    normalized = dict(item)
    normalized["action_id"] = action_id
    if _IS_LINUX:
        shell_kind = str(item.get("_shell") or "").strip().lower()
        normalized["_shell"] = shell_kind if shell_kind in ("sh", "bash") else "sh"
    normalized["title"] = str(item.get("title") or action_id)[:_TITLE_MAX]
    normalized["subtitle"] = str(item.get("subtitle") or "")[:_SUBTITLE_MAX]
    # icon 会进手机端的 HTML 属性或 img src，只放行内置图标名和安全的 http(s) 链接。
    normalized["icon"] = _normalize_icon(item.get("icon"))
    # accent 会拼进手机端的 style 变量（--tone-rgb），只放行四个预设名和 #rrggbb，
    # 否则存进去什么就原样下发什么，等于把 CSS / HTML 注入的口子开在数据层。
    accent = str(item.get("accent") or "").strip().lower()
    normalized["accent"] = accent if (
        accent in ("blue", "orange", "green", "red")
        or re.fullmatch(r"#[0-9a-f]{6}", accent)
    ) else "blue"
    item_type = str(item.get("type") or "button").lower()
    normalized["type"] = item_type if item_type in ("button", "toggle", "slider") else "button"
    # 开了回执的动作，执行完会把输出留在内存里给手机端看；这个标记要下发，
    # 客户端靠它决定这张卡要不要给出「历史」入口。
    # 回执只对「等待完成」有意义：启动即走的进程在后台自己跑，手机端不消费它的输出，
    # 服务端那条监管分支还会把无输出的 GUI 程序当成卡住杀掉。这里在数据层先对齐，
    # 历史配置读出来就自动归零，不用等编辑器再保存一次。
    normalized["_receipt"] = bool(item.get("_receipt", False)) and bool(item.get("_wait", False))
    # 宽度只认 1 / 2：手机端拿 `span === 2` 判整行，字符串 "2" 会被当成半宽。
    try:
        span = int(item.get("span"))
    except (TypeError, ValueError):
        span = 1
    normalized["span"] = 2 if span == 2 else 1
    if normalized["type"] == "button":
        normalized["require_confirm"] = bool(item.get("require_confirm", False))
        if normalized["require_confirm"] and not normalized.get("confirm_msg"):
            normalized["confirm_msg"] = f"确定要执行「{normalized['title']}」吗？"
    else:
        # 手机端只在按钮卡上弹确认；开关和滑块带着这个标记会让服务端拒绝执行，
        # 客户端却永远不会补上 confirmed。
        normalized.pop("require_confirm", None)
        normalized.pop("confirm_msg", None)
    return normalized


def load_orderlist() -> list[dict[str, Any]]:
    raw = read_json(ORDERLIST_PATH, None)
    if not isinstance(raw, list):
        return []
    items = []
    for entry in raw:
        normalized = _normalize_order_item(entry)
        if normalized:
            items.append(normalized)
    return items


def save_orderlist(items: list[dict[str, Any]]) -> bool:
    cleaned = [n for n in (_normalize_order_item(i) for i in items) if n]
    return write_json(ORDERLIST_PATH, cleaned)


def public_orderlist() -> list[dict[str, Any]]:
    """下发给客户端的净化视图：剔除 `_exec` / `_handler`，外链图标换成本机缓存地址。"""
    import icon_cache  # 延迟导入：icon_cache 反过来要读这个模块的 DATA_DIR

    items = load_orderlist()
    # 每次下发都重置白名单：用户删掉或换掉的图标不该继续对外服务。
    icon_cache.sync(items)
    view = []
    for item in items:
        row = {k: v for k, v in item.items() if k not in PRIVATE_FIELDS}
        if icon_cache.is_remote_icon(row.get("icon")):
            row["icon"] = icon_cache.public_icon(row["icon"])
        view.append(row)
    return view


def find_action(action_id: str) -> dict[str, Any] | None:
    for item in load_orderlist():
        if item.get("action_id") == action_id:
            return item
    return None


def update_action_value(action_id: str, value: Any) -> None:
    """回写 toggle / slider 的当前值（供服务端推送真实状态）。

    值回写是「读整个 orderlist、改一条、写回去」，而 ACTION_EXEC 已经是后台任务并发
    执行的，两个回写各自读到同一份旧数据就会互相覆盖对方刚写的那条。所以整段读改写
    放进同一把文件锁里串行；锁是可重入的，read_json / write_json 内部再取一次也没事。
    """
    with _lock_for(ORDERLIST_PATH):
        items = load_orderlist()
        for item in items:
            if item.get("action_id") == action_id:
                if item.get("value") == value:
                    return
                item["value"] = value
                save_orderlist(items)
                return


def upsert_import_item(item: dict[str, Any]) -> str | None:
    """社区一键导入：同一 action_id 已在就整条替换，重复导入等于刷新内容。

    读改写必须在同一把文件锁里：编辑器的整体保存和这里的分条写入可能同时发生，
    各自读到旧列表会把对方刚写的那条吞掉。返回 "created" / "updated"，
    写盘失败返回 None。
    """
    action_id = str(item.get("action_id") or "").strip()
    if not action_id:
        return None
    with _lock_for(ORDERLIST_PATH):
        items = load_orderlist()
        for index, existing in enumerate(items):
            if existing.get("action_id") == action_id:
                items[index] = item
                return "updated" if save_orderlist(items) else None
        items.append(item)
        return "created" if save_orderlist(items) else None


def _launch_command() -> str:
    """开机自启动要执行的命令行：打包后指向 exe 自身，开发时指向 main.py。"""
    if FROZEN:
        return f'"{sys.executable}"'
    entry = os.path.join(BASE_DIR, "main.py")
    return f'"{sys.executable}" "{entry}"'


def _linux_autostart_argv() -> list[str]:
    if FROZEN:
        return [sys.executable]
    return [sys.executable, os.path.join(BASE_DIR, "main.py")]


def _desktop_exec_arg(value: str) -> str:
    """按 freedesktop Desktop Entry 规范对 Exec 引号参数做双层转义。"""
    # 第一层（Exec 字段码与双引号转义）：% -> %%，再转义引号内特殊字符 \ " ` $
    exec_quoted = (
        value.replace("%", "%%")
        .replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("`", "\\`")
        .replace("$", "\\$")
    )
    # 第二层（Desktop Entry 字符串值转义）：反斜杠与控制字符再转义一次
    entry_escaped = (
        exec_quoted.replace("\\", "\\\\")
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )
    return f'"{entry_escaped}"'


def _linux_autostart_content() -> str:
    exec_line = " ".join(_desktop_exec_arg(part) for part in _linux_autostart_argv())
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=HanDeck\n"
        f"Exec={exec_line}\n"
        "Icon=HanDeck\n"
        "Terminal=false\n"
        "X-GNOME-Autostart-enabled=true\n"
    )


def in_package() -> bool:
    """当前进程是否跑在 MSIX 包身份里（商店版 / 侧载版）。"""
    if not _IS_WINDOWS:
        return False
    import msix_store

    return msix_store.has_package_identity()


async def _await_operation(operation):
    return await operation


def _wait_operation(operation):
    """同步等一个 WinRT 异步操作的结果。

    调用方都在 GUI 线程（托盘菜单、气泡回调），那里没有现成事件循环，
    而这些操作都是本机注册表级别的小调用，直接就地等完最省事。
    """
    return asyncio.run(_await_operation(operation))


def _package_startup_task():
    """当前包的 StartupTask 对象，读状态和改状态都从它入手。"""
    from winsdk.windows.applicationmodel import StartupTask

    return _wait_operation(StartupTask.get_async(_STARTUP_TASK_ID))


def is_autostart_enabled() -> bool:
    """开机自启现在是否真的生效。

    MSIX 包内写 `HKCU\\...\\Run` 会被注册表虚拟化吞进应用私有容器：SetValueEx
    照样返回成功，但开机时系统读不到那份副本，所以包身份下只认清单声明的
    StartupTask，其余形态（源码 / 绿色包 / 安装包）才读 Run 键。
    """
    if _IS_LINUX:
        path = _linux_autostart_path()
        try:
            with open(path, "r", encoding="utf-8-sig") as fp:
                lines = [line.strip() for line in fp]
        except FileNotFoundError:
            return False
        except OSError as exc:
            logger.warning("读取 Linux 自启动文件失败: %s", exc)
            return False
        disabled = any(
            line in ("Hidden=true", "X-GNOME-Autostart-enabled=false") for line in lines
        )
        return not disabled

    if in_package():
        try:
            return int(_package_startup_task().state) in _STARTUP_ENABLED_STATES
        except Exception as exc:
            logger.warning("读取开机自启动状态失败: %s", exc)
            return False

    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _AUTOSTART_KEY, 0, winreg.KEY_READ) as key:
            value, _ = winreg.QueryValueEx(key, _AUTOSTART_NAME)
            return bool(value)
    except FileNotFoundError:
        return False
    except OSError as exc:
        logger.warning("读取自启动项失败: %s", exc)
        return False


def set_autostart(enable: bool) -> bool:
    """开关开机自启。返回 False 表示系统没有真正接受这次改动。"""
    if _IS_LINUX:
        path = _linux_autostart_path()
        if not enable:
            try:
                os.remove(path)
            except FileNotFoundError:
                pass
            except OSError as exc:
                logger.error("删除 Linux 自启动文件失败: %s", exc)
                return False
            return not os.path.exists(path)

        tmp_path = None
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            fd, tmp_path = tempfile.mkstemp(
                dir=os.path.dirname(path), prefix=".handeck-autostart-", suffix=".tmp"
            )
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fp:
                fp.write(_linux_autostart_content())
                fp.flush()
                os.fsync(fp.fileno())
            os.replace(tmp_path, path)
            tmp_path = None
            return True
        except OSError as exc:
            logger.error("写入 Linux 自启动文件失败: %s", exc)
            return False
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

    if in_package():
        try:
            task = _package_startup_task()
            if not enable:
                task.disable()
                # 重取一次而不是复用同一个实例：状态要的是系统里的现值。
                return int(_package_startup_task().state) not in _STARTUP_ENABLED_STATES
            if int(task.state) in _STARTUP_ENABLED_STATES:
                return True
            # 用户在「设置 → 应用 → 启动」里手动关掉过时，这里会原样返回
            # DISABLED_BY_USER，应用自己改不回去，如实把失败报上去。
            state = _wait_operation(task.request_enable_async())
            return int(state) in _STARTUP_ENABLED_STATES
        except Exception as exc:
            logger.error("切换 MSIX 开机自启动失败: %s", exc)
            return False

    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, _AUTOSTART_KEY, 0, winreg.KEY_SET_VALUE
        ) as key:
            if enable:
                winreg.SetValueEx(key, _AUTOSTART_NAME, 0, winreg.REG_SZ, _launch_command())
            else:
                try:
                    winreg.DeleteValue(key, _AUTOSTART_NAME)
                except FileNotFoundError:
                    pass
        return True
    except OSError as exc:
        logger.error("写入自启动项失败: %s", exc)
        return False


_MIGRATABLE_FILES = ("id.json", "devices.json", "orderlist.json", "community.json")


def _migrate_legacy_data() -> None:
    """迁移老数据目录；仅首次初始化时执行一次，已有目标文件绝不覆盖。"""
    if _IS_WINDOWS:
        # Windows 继续沿用整目录迁移：目标目录已经存在时不碰里面的任何文件。
        if os.path.exists(DATA_DIR) or not os.path.isdir(LEGACY_DATA_DIR):
            return
        try:
            shutil.copytree(LEGACY_DATA_DIR, DATA_DIR)
            logger.info("已把数据目录从 %s 迁移到 %s", LEGACY_DATA_DIR, DATA_DIR)
        except OSError as exc:
            # 搬不动就当没有老数据：后续按首次启动生成默认配置，不阻塞启动。
            logger.warning("迁移旧数据目录失败: %s", exc)
        return

    # 目标数据目录已初始化过（任一核心配置已落盘）就不再迁移，避免重启复活已删文件。
    if any(os.path.exists(path) for path in (ID_PATH, DEVICES_PATH, ORDERLIST_PATH)):
        return

    # Linux 旧版可能把数据放在程序目录的 data/ 或 ~/.handeck；仅迁移白名单内的配置数据。
    target_real = os.path.realpath(DATA_DIR)
    candidates = [os.path.join(os.path.expanduser("~"), ".handeck"), LEGACY_DATA_DIR]
    seen_sources: set[str] = set()
    copied = 0
    for source in candidates:
        if not os.path.isdir(source):
            continue
        source_real = os.path.realpath(source)
        if source_real in seen_sources:
            continue
        try:
            common = os.path.commonpath([source_real, target_real])
        except ValueError:
            common = ""
        if common in (source_real, target_real):
            continue
        seen_sources.add(source_real)

        for name in _MIGRATABLE_FILES:
            src_path = os.path.join(source_real, name)
            if not os.path.isfile(src_path):
                continue
            dst_path = os.path.join(DATA_DIR, name)
            if os.path.exists(dst_path) or os.path.realpath(src_path) == os.path.realpath(dst_path):
                continue
            try:
                os.makedirs(DATA_DIR, exist_ok=True)
                shutil.copy2(src_path, dst_path)
                copied += 1
            except OSError as exc:
                logger.warning("迁移旧数据文件失败（%s）: %s", src_path, exc)
    if copied:
        logger.info("已迁移 %s 个旧数据文件到 %s", copied, DATA_DIR)


def _backup_broken_file(path: str) -> None:
    """用默认内容覆盖损坏文件前先改名留档，避免用户手改失误导致整份配置直接丢失。"""
    candidate = f"{path}.broken"
    seq = 1
    while os.path.exists(candidate):
        candidate = f"{path}.broken.{seq}"
        seq += 1
    try:
        os.rename(path, candidate)
        logger.warning("检测到 %s 损坏或格式异常，已备份到 %s", path, candidate)
    except OSError as exc:
        logger.warning("备份损坏的 %s 失败: %s", path, exc)


def init() -> bool:
    """首次启动补齐数据目录与三份默认 JSON，返回本次是否新建了 id.json。

    返回值就是「这台机器第一次跑 HanDeck」的判据：id.json 在不在本身就是
    持久化下来的事实，不用另加标记字段。已存在的文件绝不覆盖。
    """
    _migrate_legacy_data()
    os.makedirs(DATA_DIR, exist_ok=True)
    first_run = not os.path.exists(ID_PATH)
    if first_run:
        write_json(ID_PATH, _default_identity())
        logger.info("已创建默认 %s", ID_PATH)
    if not os.path.exists(DEVICES_PATH):
        write_json(DEVICES_PATH, {"devices": []})
        logger.info("已创建默认 %s", DEVICES_PATH)
    # 缺失、内容不是数组、或解析失败都补一份默认卡片——新装的第一眼就得有锁屏/
    # 睡眠/关机，不能是空页。合法但空的数组（用户自己把卡片删光了）保持原样。
    with _lock_for(ORDERLIST_PATH):
        if not isinstance(read_json(ORDERLIST_PATH, None), list):
            if os.path.exists(ORDERLIST_PATH):
                _backup_broken_file(ORDERLIST_PATH)
            write_json(ORDERLIST_PATH, DEFAULT_ORDERLIST)
            logger.info("已创建默认 %s", ORDERLIST_PATH)
    # 老版本的 id.json 没有标识，升级后补一次；手机靠它认出换过 IP 的同一台电脑。
    get_server_id()
    return first_run
