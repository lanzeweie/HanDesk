"""远程图标的服务端缓存：电脑拉一次、校验、落盘，手机和编辑器都读这一份。

为什么放在服务端：手机常年只在局域网里，图床在公网；让每台手机各自去拉，
既要吃 CORS，断网时每次重绘还会破图。电脑是这条链上唯一能出网的一端，
所以由它代理拉取并缓存，局域网内只分发 `/icons/<key>`。

安全边界：

1. `/icons/<key>` 只认 `sha256(原始 URL)` 的前 24 位，且必须命中 orderlist 里
   登记过的外链；**不接受任何 `url=` 参数**——局域网里没人能让这台电脑去请求
   任意地址，SSRF 的面直接为零。
2. 拉取时拦回环与链路本地地址，防止有人把社区卡片里的 `icon` 指向本机服务
   做端口探测。
3. 拉回来的 SVG 先清洗再落盘（去 script / foreignObject / on* 事件 / 外部 href），
   响应头带 sandbox CSP：就算用本机浏览器直接打开这个 URL，脚本也执行不了。
"""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import logging
import os
import re
import socket
import threading
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from config import store

logger = logging.getLogger(__name__)

router = APIRouter()

ICON_DIR = os.path.join(store.DATA_DIR, "icons")
MAX_RASTER_BYTES = 1024 * 1024   # 位图上限 1 MB
MAX_SVG_BYTES = 256 * 1024       # SVG 上限 256 KB，图标用不到更大
MAX_REDIRECTS = 3
TIMEOUT_SECONDS = 8
USER_AGENT = "HanDeck/3.0"
MAX_FILES = 200
MAX_TOTAL_BYTES = 20 * 1024 * 1024
REFRESH_AFTER_SECONDS = 7 * 24 * 60 * 60

_KEY_RE = re.compile(r"[0-9a-f]{24}")
# 同一个 key 只可能有一个扩展名；找文件和清旧格式都按这个顺序来。
_EXTENSIONS = ("svg", "png", "jpg", "gif", "webp", "ico", "avif")
# href 只放行文档内引用与内联位图：data:image/svg+xml 等于再嵌一张 SVG，不收。
_DATA_IMAGE_RE = re.compile(r"^data:image/(png|jpe?g|gif|webp);base64,")
_RASTER_EXT = {
    "png": "png",
    "jpg": "jpg",
    "gif": "gif",
    "webp": "webp",
    "ico": "ico",
    "avif": "avif",
}
# SVG 里这些标签既能带脚本也能拉外部资源，图标用不上，整棵删掉。
_SVG_DROP_TAGS = {
    "script",
    "foreignobject",
    "iframe",
    "object",
    "embed",
    "audio",
    "video",
    "a",
    # 动画元素能改别的属性（<animate attributeName="href" to="javascript:...">），
    # 静态图标用不上，整类剔掉最省心。
    "animate",
    "animatemotion",
    "animatetransform",
    "set",
}
_SVG_CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; sandbox"

_KNOWN: dict[str, str] = {}
_KNOWN_LOCK = threading.Lock()
_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_LOCK = threading.Lock()
_REFRESHING: set[str] = set()
_REFRESHING_LOCK = threading.Lock()


class IconFetchError(Exception):
    """拉取或校验失败；调用方统一当成「这个图标不可用」。"""


# --------------------------------------------------------------------------- #
# key 与白名单
# --------------------------------------------------------------------------- #


def is_remote_icon(value: object) -> bool:
    """是不是要代理的外链图标（内置图标名不是）。"""
    icon = str(value or "").strip()
    if not icon or len(icon) > 512:
        return False
    parts = urlsplit(icon)
    return parts.scheme.lower() in ("http", "https") and bool(parts.netloc)


def key_for(url: str) -> str:
    return hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]


def sync(items) -> None:
    """用当前 orderlist 重建白名单（启动与每次下发时调用）。

    必须是「替换」而不是「追加」：追加会让用户删掉的图标一直留在白名单里，
    既继续能被 `/icons/<旧 key>` 取到，也永远不会被 _prune 驱逐。
    """
    fresh: dict[str, str] = {}
    for item in items or ():
        icon = item.get("icon") if isinstance(item, dict) else None
        if is_remote_icon(icon):
            url = str(icon).strip()
            fresh[key_for(url)] = url
    with _KNOWN_LOCK:
        _KNOWN.clear()
        _KNOWN.update(fresh)


def public_icon(icon: object) -> str:
    """下发视图用：外链换成 `/icons/<key>`，其余原样。"""
    value = str(icon or "")
    if not is_remote_icon(value):
        return value
    return f"/icons/{key_for(value.strip())}"


def _lookup(key: str) -> str | None:
    with _KNOWN_LOCK:
        url = _KNOWN.get(key)
    if url:
        return url
    # 服务刚重启时内存白名单是空的，客户端却已经拿着旧 key 来了：用当前
    # orderlist 自愈一次，不用等下一次 ORDERLIST_PUSH。
    try:
        sync(store.load_orderlist())
    except Exception:  # noqa: BLE001 - 读盘失败就当没这个 key
        logger.warning("图标白名单自愈失败", exc_info=True)
        return None
    with _KNOWN_LOCK:
        return _KNOWN.get(key)


# --------------------------------------------------------------------------- #
# 拉取
# --------------------------------------------------------------------------- #


def _guard_host(host: str) -> None:
    """拦回环 / 链路本地 / 未指定 / 多播：社区卡片不能拿 icon 当端口探针。"""
    if not host:
        raise IconFetchError("地址缺少主机名")
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError as exc:
        raise IconFetchError(f"域名解析失败：{host}") from exc
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0])
        except ValueError:
            continue
        if ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast:
            raise IconFetchError(f"不允许的地址：{ip}")


class _GuardedRedirect(urllib.request.HTTPRedirectHandler):
    """每一跳都要过同样的地址校验，别让重定向把回环地址绕进来。"""

    def __init__(self) -> None:
        super().__init__()
        self.max_redirections = MAX_REDIRECTS

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        parts = urlsplit(newurl)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            raise IconFetchError("不允许的重定向")
        _guard_host(parts.hostname or "")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _fetch(url: str) -> tuple[str, bytes]:
    """返回 (扩展名, 字节)。任何异常都收成 IconFetchError。"""
    parts = urlsplit(url)
    _guard_host(parts.hostname or "")
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "image/svg+xml,image/*,*/*;q=0.8",
        },
    )
    opener = urllib.request.build_opener(_GuardedRedirect)
    try:
        with opener.open(request, timeout=TIMEOUT_SECONDS) as resp:
            ctype = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            data = resp.read(MAX_RASTER_BYTES + 1)
    except IconFetchError:
        raise
    except (urllib.error.URLError, urllib.error.HTTPError, OSError, ValueError) as exc:
        raise IconFetchError(f"下载失败：{exc}") from exc

    if not data:
        raise IconFetchError("空响应")
    ext = _sniff(data, ctype)
    if ext == "svg":
        if len(data) > MAX_SVG_BYTES:
            raise IconFetchError("SVG 太大")
        return "svg", _clean_svg(data)
    if len(data) > MAX_RASTER_BYTES:
        raise IconFetchError("图片太大")
    return ext, data


def _sniff(data: bytes, ctype: str) -> str:
    """靠魔数认位图，认不出来再看是不是 SVG 文本。

    图床经常把 SVG 当 `text/plain` 或 `application/octet-stream` 吐出来，
    所以 Content-Type 只能当提示，不能当判据。
    """
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"GIF8"):
        return "gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data.startswith(b"\x00\x00\x01\x00"):
        return "ico"
    if data[4:8] == b"ftyp":
        brand = data[8:12]
        if brand in (b"avif", b"avis"):
            return "avif"

    head = data[:512].lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    if head.startswith(b"<svg") or head.startswith(b"<?xml") or ctype == "image/svg+xml":
        return "svg"
    raise IconFetchError(f"不是图片（Content-Type: {ctype or '未知'}）")


def _clean_svg(data: bytes) -> bytes:
    """解析、剔除危险标签与属性、补回 xmlns，再序列化。

    这不是洁癖：`/icons/` 与本机编辑器同源，原样吐出带 `<script>` 的 SVG，
    脚本就能带着编辑器的自定义请求头去写 orderlist（里面有 `_exec`）。
    """
    text = data.decode("utf-8", "replace")
    lowered = text.lower()
    # DOCTYPE 里能挂实体，XXE 与实体膨胀都从这儿进；正常图标不需要。
    if "<!doctype" in lowered or "<!entity" in lowered:
        raise IconFetchError("SVG 含不支持的声明")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise IconFetchError(f"SVG 解析失败：{exc}") from exc
    if root.tag.split("}")[-1].lower() != "svg":
        raise IconFetchError("根节点不是 svg")

    _strip_svg(root)
    if not root.tag.startswith("{"):
        # 多数图标自带 xmlns；缺失时补上，否则浏览器按 XML 命名空间解析不到。
        root.set("xmlns", "http://www.w3.org/2000/svg")
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _strip_svg(node: ET.Element) -> None:
    for child in list(node):
        tag = child.tag.split("}")[-1].lower()
        if tag in _SVG_DROP_TAGS:
            node.remove(child)
            continue
        _strip_svg(child)
    for name in list(node.attrib):
        local = name.split("}")[-1].lower()
        value = node.attrib[name]
        if local.startswith("on"):
            del node.attrib[name]
        elif local == "href":
            target = value.strip().lower()
            # 只放行文档内引用与内联位图：data:image/svg+xml 等于再嵌一张 SVG，不收。
            if not (target.startswith("#") or _DATA_IMAGE_RE.match(target)):
                del node.attrib[name]


# --------------------------------------------------------------------------- #
# 磁盘缓存
# --------------------------------------------------------------------------- #


def _lock_for(key: str) -> threading.Lock:
    with _LOCKS_LOCK:
        lock = _LOCKS.get(key)
        if lock is None:
            lock = _LOCKS[key] = threading.Lock()
        return lock


def _existing(key: str) -> str | None:
    for ext in _EXTENSIONS:
        path = os.path.join(ICON_DIR, f"{key}.{ext}")
        if os.path.isfile(path):
            return path
    return None


def _write(key: str, ext: str, data: bytes) -> str:
    os.makedirs(ICON_DIR, exist_ok=True)
    path = os.path.join(ICON_DIR, f"{key}.{ext}")
    tmp = f"{path}.tmp-{os.getpid()}"
    replaced = False
    try:
        with open(tmp, "wb") as handle:
            handle.write(data)
        os.replace(tmp, path)
        replaced = True
    finally:
        if not replaced:
            try:
                os.remove(tmp)
            except OSError:
                pass
    # 同一 key 换了格式（远端把 svg 改成了 png）：旧扩展名必须让位，
    # 否则 _existing() 会永远先命中那个旧文件，新格式等于没落盘。
    for other in _EXTENSIONS:
        if other == ext:
            continue
        try:
            os.remove(os.path.join(ICON_DIR, f"{key}.{other}"))
        except OSError:
            continue
    _prune()
    return path


def _prune() -> None:
    """只清「orderlist 现在没引用」的旧文件，正在用的永不驱逐。"""
    try:
        # 排队写入中的 `<key>.<ext>.tmp-<pid>` 不是缓存条目：既不计数也不能被删。
        names = [n for n in os.listdir(ICON_DIR) if ".tmp" not in n]
    except OSError:
        return
    with _KNOWN_LOCK:
        live = set(_KNOWN)
    rows = []
    total = 0
    for name in names:
        path = os.path.join(ICON_DIR, name)
        try:
            info = os.stat(path)
        except OSError:
            continue
        is_live = name.split(".", 1)[0] in live
        rows.append((is_live, info.st_mtime, info.st_size, path))
        total += info.st_size
    count = len(rows)
    if count <= MAX_FILES and total <= MAX_TOTAL_BYTES:
        return
    # 先清孤儿，再按最旧清；orderlist 正引用的那几张永不驱逐。
    for is_live, _mtime, size, path in sorted(rows, key=lambda row: (row[0], row[1])):
        if count <= MAX_FILES and total <= MAX_TOTAL_BYTES:
            break
        if is_live:
            continue
        try:
            os.remove(path)
        except OSError:
            continue
        count -= 1
        total -= size


def _refresh(key: str) -> str | None:
    """按白名单里的原始 URL 拉一次并落盘；失败保留旧文件。"""
    url = _lookup(key)
    if not url:
        return None
    try:
        ext, data = _fetch(url)
    except IconFetchError as exc:
        logger.info("图标拉取失败 %s: %s", url, exc)
        return None
    logger.info("图标已缓存 %s → %s.%s", url, key, ext)
    return _write(key, ext, data)


def ensure(key: str) -> str | None:
    """拿到磁盘路径；没有就现拉。同一 key 并发只拉一次。"""
    with _lock_for(key):
        path = _existing(key)
        if path:
            try:
                stale = time.time() - os.path.getmtime(path) > REFRESH_AFTER_SECONDS
            except OSError:
                stale = False
            if stale:
                # 过期的先照旧给出去，刷新放后台：断网时绝不能把图弄没。
                _schedule_refresh(key)
            return path
        return _refresh(key)


def _schedule_refresh(key: str) -> None:
    """同一 key 同时只允许一个后台刷新线程，避免并发命中过期缓存时重复拉取。"""
    with _REFRESHING_LOCK:
        if key in _REFRESHING:
            return
        _REFRESHING.add(key)
    try:
        threading.Thread(target=_refresh_locked, args=(key,), daemon=True).start()
    except Exception:
        with _REFRESHING_LOCK:
            _REFRESHING.discard(key)
        raise


def _refresh_locked(key: str) -> None:
    try:
        with _lock_for(key):
            _refresh(key)
    finally:
        with _REFRESHING_LOCK:
            _REFRESHING.discard(key)


def warm(items) -> None:
    """启动 / 保存后预热：把还没落盘的外链图标在单个后台线程里按顺序拉一遍。"""
    sync(items)
    pending: list[str] = []
    seen: set[str] = set()
    for item in items or ():
        icon = item.get("icon") if isinstance(item, dict) else None
        if not is_remote_icon(icon):
            continue
        key = key_for(str(icon).strip())
        if key in seen or _existing(key):
            continue
        seen.add(key)
        pending.append(key)
    if not pending:
        return

    def _run() -> None:
        for key in pending:
            with _lock_for(key):
                if not _existing(key):
                    _refresh(key)

    threading.Thread(target=_run, name="handeck-icon-warm", daemon=True).start()


def preview_bytes(url: str) -> tuple[str, bytes]:
    """编辑器预览用：同一套拉取与清洗，直接回字节，不占缓存目录。"""
    return _fetch(url)


# --------------------------------------------------------------------------- #
# 路由
# --------------------------------------------------------------------------- #


def response_headers(ext: str) -> dict[str, str]:
    return {
        "Access-Control-Allow-Origin": "*",
        "Cache-Control": "public, max-age=604800, immutable",
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": _SVG_CSP if ext == "svg" else "default-src 'none'",
    }


_MEDIA = {
    "svg": "image/svg+xml",  # 不带 charset：WKWebView 下带参数会让 <img> 拒绝解码
    "png": "image/png",
    "jpg": "image/jpeg",
    "gif": "image/gif",
    "webp": "image/webp",
    "ico": "image/x-icon",
    "avif": "image/avif",
}


def media_type(ext: str) -> str:
    return _MEDIA.get(ext, "application/octet-stream")


@router.get("/icons/{key}")
async def get_icon(key: str) -> FileResponse:
    if not _KEY_RE.fullmatch(key):
        raise HTTPException(status_code=404, detail="Not found")
    path = await asyncio.to_thread(ensure, key)
    if not path:
        raise HTTPException(status_code=404, detail="Not found")
    ext = path.rsplit(".", 1)[-1]
    return FileResponse(path, media_type=media_type(ext), headers=response_headers(ext))
