"""本机 HTTP 入口的守门规则。

`/editor` 和 `/api/community/import` 都能写 `orderlist.json`——里面是 `_exec`，
等于任意命令执行能力。所以两处必须用同一套边界，不能各写一份：

1. 对端地址必须是回环；
2. Host 头必须是本机名字。DNS rebinding 让恶意域名解析到 127.0.0.1 时，
   第一层照样过关，只有 Host 头还露着那个域名，这一层就是拦它的。

调用方传入自己那句拒绝文案：用户看到的是「编辑器只允许在本机打开」还是
「指令社区只允许连本机」，由调用方的入口决定。
"""

from __future__ import annotations

import logging

from fastapi import HTTPException, Request

import i18n

logger = logging.getLogger(__name__)

LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost", "::ffff:127.0.0.1"}
# Host 头里允许出现的本机名字（已剥掉端口）。
LOCAL_HOST_NAMES = {"127.0.0.1", "localhost", "::1", "[::1]"}


def host_only(value: str) -> str:
    """剥掉 Host 头里的端口：`[::1]:5202` → `[::1]`，`127.0.0.1:5202` → `127.0.0.1`。

    IPv6 的冒号关在方括号里，不能按「最后一个冒号」硬切；没写端口就原样返回。
    """
    value = (value or "").strip()
    if value.startswith("["):
        end = value.find("]")
        return value[: end + 1] if end != -1 else value
    if value.count(":") == 1:
        return value.split(":", 1)[0]
    return value


def require_local(request: Request, message: str) -> None:
    """非本机请求一律 403。message 是给人看的中文原文，i18n 负责翻译。"""
    host = getattr(getattr(request, "client", None), "host", "") or ""
    if host not in LOCAL_HOSTS:
        raise HTTPException(status_code=403, detail=i18n.t(message))
    raw_host = request.headers.get("host") or ""
    if host_only(raw_host).lower() not in LOCAL_HOST_NAMES:
        logger.warning("拒绝本机入口请求：Host 头不是本机（%s）", raw_host or "缺失")
        raise HTTPException(status_code=403, detail=i18n.t(message))
