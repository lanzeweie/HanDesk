"""版本检查：读 GitHub 最新 release，判断本机是不是落后了。

只回答两个问题——最新版本是多少、更新内容是什么。下载与安装交给浏览器：
窗口里只跳转 GitHub 最新 release 页面和微软商店页面，不在程序里下载任何东西。

网络不可达（国内直连 GitHub 很常见）一律当作「没有更新」：只写一条 INFO 日志，
不重试、不弹窗、不阻塞托盘。
"""

from __future__ import annotations

import json
import logging
import re
import urllib.request
from typing import Any

from config import store

logger = logging.getLogger(__name__)

GITHUB_REPO = "lanzeweie/HanDesk"
RELEASE_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
DOWNLOAD_URL = f"https://github.com/{GITHUB_REPO}/releases/latest"
STORE_URL = "https://apps.microsoft.com/detail/9pc5zqbjrt5w?hl=zh-CN"

# 3 秒硬上限：GitHub 在国内经常连不上，宁可当作没有更新也不让托盘等。
REQUEST_TIMEOUT = 3.0

_VERSION_RE = re.compile(r"\d+(?:\.\d+)*")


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

    urllib 在 Windows 上会读系统代理设置（IE/系统代理），用户开着代理时
    这条路比自带 HTTP 客户端更省事。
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
