"""版本检查：按分发渠道分派更新检测（GitHub / 微软商店）。

- 绿色包 / 安装包 / 侧载测试包：读 GitHub 最新 release，比对版本号并展示更新说明。
- 微软商店正式版：只走 WinRT StoreContext 检查商店可用更新，避免商店审核延迟期间
  提前弹出无法更新的假提示；连续多次商店 API 异常时才有限度借道 GitHub 探测一次，
  防止用户被永久锁死在旧版本上。

Linux 固定走 GitHub release；Windows 保留 GitHub / Microsoft Store 分派。
程序自身不下载、不安装：更新窗口只负责跳转 GitHub 页面或拉起微软商店客户端。
"""

from __future__ import annotations

import json
import logging
import re
import sys
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable

from config import store

logger = logging.getLogger(__name__)

_IS_WINDOWS = sys.platform == "win32"

CHANNEL_GITHUB = "github"
CHANNEL_STORE = "store"
CHANNEL_OFF = "off"

if _IS_WINDOWS:
    import msix_store

    STORE_PROTOCOL_URL = msix_store.STORE_PROTOCOL_URL
else:
    msix_store = None
    STORE_PROTOCOL_URL = ""

GITHUB_REPO = "lanzeweie/HanDesk"
RELEASE_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
DOWNLOAD_URL = f"https://github.com/{GITHUB_REPO}/releases/latest"
STORE_URL = "https://apps.microsoft.com/detail/9pc5zqbjrt5w?hl=zh-CN"

STATUS_UP_TO_DATE = "up_to_date"
STATUS_UPDATE_AVAILABLE = "update_available"
STATUS_ERROR = "error"

# 商店版启动检查连续失败达到阈值后，允许借道 GitHub 探测一次（同一版本最多提醒一次）。
STORE_FALLBACK_FAIL_THRESHOLD = 5

# 3 秒硬上限：GitHub 在国内经常连不上，宁可当作没有更新也不让托盘等。
REQUEST_TIMEOUT = 3.0

_VERSION_RE = re.compile(r"\d+(?:\.\d+)*")


@dataclass(frozen=True)
class UpdateCheckResult:
    """一次按渠道分派后的统一检查结果。"""

    channel: str
    status: str
    version: str | None = None
    notes: str = ""
    url: str = DOWNLOAD_URL
    mandatory: bool = False
    fallback_probe: bool = False
    error: str = ""

    @property
    def is_store(self) -> bool:
        return self.channel == CHANNEL_STORE

    @property
    def has_update(self) -> bool:
        return self.status == STATUS_UPDATE_AVAILABLE


def parse_version(text: str) -> tuple[int, ...]:
    """把 `v2.2.3` / `2.2.3-beta` 之类的标签拆成可比较的数字元组。"""
    match = _VERSION_RE.search(text or "")
    if not match:
        return ()
    parts = [int(piece) for piece in match.group(0).split(".")]
    # 末尾的 0 不影响大小关系，砍掉才能让 (2, 2) 与 (2, 2, 0) 相等。
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def is_newer(latest: str, current: str) -> bool:
    """latest 比 current 新？任一侧解析不出数字就当作不更新。"""
    newer = parse_version(latest)
    mine = parse_version(current)
    if not newer or not mine:
        return False
    return newer > mine


def fetch_latest() -> dict[str, Any] | None:
    """取最新 release；失败返回 None。

    urllib 会读取当前系统的代理环境；用户开着代理时这条路比自带 HTTP
    客户端更省事。
    """
    request = urllib.request.Request(
        RELEASE_API,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"HanDeck/{store.SERVER_VERSION}",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception as exc:  # 超时、DNS 失败、代理拒绝、JSON 坏掉都算「查不到」
        logger.info("检查更新失败，按无更新处理：%s", exc)
        return None

    if not isinstance(payload, dict):
        logger.warning("GitHub release 返回的不是对象，忽略")
        return None

    tag = str(payload.get("tag_name") or "").strip()
    version = tag.lstrip("vV")
    if not parse_version(version):
        logger.warning("GitHub release 的 tag 里没有版本号：%s", tag)
        return None

    return {
        "version": version,
        "notes": str(payload.get("body") or "").strip(),
        "url": str(payload.get("html_url") or DOWNLOAD_URL),
    }


def _reset_store_fail_count() -> None:
    identity = store.load_identity()
    if int(identity.get("store_fail_count") or 0) != 0:
        store.save_identity({"store_fail_count": 0})


def _bump_store_fail_count() -> tuple[int, str]:
    identity = store.load_identity()
    count = int(identity.get("store_fail_count") or 0) + 1
    notified_ver = str(identity.get("store_fallback_ver") or "")
    store.save_identity({"store_fail_count": count})
    return count, notified_ver


def _check_github_channel(current_version: str) -> UpdateCheckResult:
    latest = fetch_latest()
    if latest is None:
        return UpdateCheckResult(channel=CHANNEL_GITHUB, status=STATUS_ERROR)

    remote_ver = str(latest.get("version") or "")
    status = STATUS_UPDATE_AVAILABLE if is_newer(remote_ver, current_version) else STATUS_UP_TO_DATE
    return UpdateCheckResult(
        channel=CHANNEL_GITHUB,
        status=status,
        version=remote_ver,
        notes=str(latest.get("notes") or ""),
        url=str(latest.get("url") or DOWNLOAD_URL),
    )


def _check_store_channel(
    current_version: str,
    *,
    allow_fallback_probe: bool,
    ui_call: Callable[[Callable[[], None]], None] | None,
    hwnd: int,
) -> UpdateCheckResult:
    outcome = msix_store.query_store_updates(ui_call=ui_call, hwnd=hwnd)
    if outcome.ok:
        _reset_store_fail_count()
        if outcome.has_update:
            return UpdateCheckResult(
                channel=msix_store.CHANNEL_STORE,
                status=STATUS_UPDATE_AVAILABLE,
                url=STORE_PROTOCOL_URL,
                mandatory=outcome.mandatory,
            )
        return UpdateCheckResult(
            channel=msix_store.CHANNEL_STORE,
            status=STATUS_UP_TO_DATE,
            url=STORE_PROTOCOL_URL,
        )

    logger.warning("微软商店检查更新失败（%s）", outcome.error)

    if allow_fallback_probe:
        fail_count, notified_ver = _bump_store_fail_count()
        if fail_count >= STORE_FALLBACK_FAIL_THRESHOLD:
            latest = fetch_latest()
            if latest:
                remote_ver = str(latest.get("version") or "")
                if is_newer(remote_ver, current_version) and remote_ver != notified_ver:
                    store.save_identity({"store_fallback_ver": remote_ver})
                    logger.info(
                        "商店 API 连续失败 %d 次，借道 GitHub 探测到新版本 v%s，提醒一次去商店确认",
                        fail_count,
                        remote_ver,
                    )
                    return UpdateCheckResult(
                        channel=msix_store.CHANNEL_STORE,
                        status=STATUS_UPDATE_AVAILABLE,
                        url=STORE_PROTOCOL_URL,
                        fallback_probe=True,
                    )

    return UpdateCheckResult(
        channel=msix_store.CHANNEL_STORE,
        status=STATUS_ERROR,
        url=STORE_PROTOCOL_URL,
        error=outcome.error,
    )


def check_update(
    current_version: str | None = None,
    *,
    allow_fallback_probe: bool = False,
    ui_call: Callable[[Callable[[], None]], None] | None = None,
    hwnd: int = 0,
) -> UpdateCheckResult:
    """按当前进程分发渠道执行一次更新检查。"""
    current = current_version or store.SERVER_VERSION
    if not _IS_WINDOWS:
        return _check_github_channel(current)

    channel = msix_store.detect_channel()
    if channel == CHANNEL_OFF:
        return UpdateCheckResult(channel=CHANNEL_OFF, status=STATUS_UP_TO_DATE)

    if channel == CHANNEL_STORE:
        return _check_store_channel(
            current,
            allow_fallback_probe=allow_fallback_probe,
            ui_call=ui_call,
            hwnd=hwnd,
        )

    return _check_github_channel(current)


def open_store_page() -> bool:
    """打开微软商店详情页；Linux 没有商店协议，返回 False。"""
    if not _IS_WINDOWS or msix_store is None:
        return False
    return msix_store.open_store_page(STORE_URL)
