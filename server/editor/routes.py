"""本机浏览器编辑器：动作卡片配置 + 实时预览。

安全边界：这个页面能写 `_exec`（等于任意命令执行能力），所以**只允许本机**
访问。任何来自局域网 IP 的请求一律 403。写入接口额外要求自定义请求头，
让浏览器跨站表单无法直接打到（跨域带自定义头会触发预检，被 CORS 挡掉）。
"""

from __future__ import annotations

import asyncio
import logging
import subprocess
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

from config import store

router = APIRouter(prefix="/editor")

logger = logging.getLogger(__name__)

_STATIC_DIR = Path(__file__).resolve().parent / "static"
_LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost", "::ffff:127.0.0.1"}
_EDITOR_HEADER = "x-handeck-editor"

# 测试跑的是用户刚写的命令，卡住就说明它自己不会退出，超时给个准话比一直转圈强。
TEST_TIMEOUT_SECONDS = 10
_OUTPUT_LIMIT = 8000


def _require_local(request: Request) -> None:
    host = getattr(getattr(request, "client", None), "host", "") or ""
    if host not in _LOCAL_HOSTS:
        raise HTTPException(status_code=403, detail="编辑器只允许在本机打开")


# --------------------------------------------------------------------------- #
# 页面与静态资源
# --------------------------------------------------------------------------- #


@router.get("")
@router.get("/")
async def editor_page(request: Request) -> FileResponse:
    _require_local(request)
    return FileResponse(_STATIC_DIR / "index.html", media_type="text/html")


@router.get("/assets/{name}")
async def editor_asset(name: str, request: Request) -> FileResponse:
    _require_local(request)
    if "/" in name or "\\" in name or name.startswith("."):
        raise HTTPException(status_code=404, detail="Not found")
    path = _STATIC_DIR / name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Not found")
    media = {
        ".js": "application/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".svg": "image/svg+xml",
    }.get(path.suffix, "application/octet-stream")
    return FileResponse(path, media_type=media)


# --------------------------------------------------------------------------- #
# 数据接口
# --------------------------------------------------------------------------- #


@router.get("/api/state")
async def get_state(request: Request) -> dict:
    _require_local(request)
    return {
        "server_name": store.get_server_name(),
        "port": store.get_port(),
        "version": store.SERVER_VERSION,
        "items": store.load_orderlist(),
    }


@router.put("/api/orderlist")
async def put_orderlist(request: Request) -> dict:
    _require_local(request)
    if request.headers.get(_EDITOR_HEADER) != "1":
        raise HTTPException(status_code=403, detail="缺少编辑器请求头")

    body = await request.json()
    items = body.get("items") if isinstance(body, dict) else None
    if not isinstance(items, list):
        raise HTTPException(status_code=400, detail="items 必须是数组")
    if len(items) > 200:
        raise HTTPException(status_code=400, detail="动作数量过多")

    if not store.save_orderlist(items):
        raise HTTPException(status_code=500, detail="写入 orderlist.json 失败")

    # 让手机立刻拿到新卡片（watchdog 也会触发一次，重复推送无害）。
    try:
        import ws_handler

        ws_handler.push_orderlist()
    except Exception:  # pragma: no cover - 推送失败不影响保存
        pass

    return {"ok": True, "items": store.load_orderlist()}


# --------------------------------------------------------------------------- #
# 设备名
# --------------------------------------------------------------------------- #


def _reannounce_mdns() -> None:
    """改名后重播一次 mDNS，手机扫描到的名字才是新的。

    mDNS 实例挂在 main 里，这里只能按模块名取；取不到就跳过，改名本身照样写成。
    """
    import sys

    runtime = getattr(sys.modules.get("__main__"), "_runtime", None)
    mdns = getattr(runtime, "mdns", None)
    if mdns is None:
        return
    # 用运行中的实际端口，--port 临时覆盖时才不会广播错端口。
    port = getattr(runtime, "effective_port", None) or store.get_port()
    try:
        mdns.restart(store.get_local_ipv4(), port)
    except Exception as exc:  # pragma: no cover - 广播失败不影响改名
        logger.warning("改名后重播 mDNS 失败: %s", exc)


@router.put("/api/identity")
async def put_identity(request: Request) -> dict:
    _require_local(request)
    if request.headers.get(_EDITOR_HEADER) != "1":
        raise HTTPException(status_code=403, detail="缺少编辑器请求头")

    body = await request.json()
    body = body if isinstance(body, dict) else {}
    name = " ".join(str(body.get("name") or "").split())
    if not name:
        raise HTTPException(status_code=400, detail="名字不能空着")
    if len(name) > 24:
        raise HTTPException(status_code=400, detail="名字最多 24 个字")

    store.save_identity({"name": name})
    logger.info("设备名改为「%s」", name)
    await asyncio.to_thread(_reannounce_mdns)
    return {"name": store.get_server_name()}


# --------------------------------------------------------------------------- #
# 命令测试
# --------------------------------------------------------------------------- #


def _decode(raw: bytes) -> str:
    """控制台输出的编码靠猜：中文 Windows 的 cmd 吐 GBK，有些工具吐 UTF-8。

    两种都试，谁解出来的汉字多就用谁；一样多时用 UTF-8（严格解码能过的那份）。
    """
    candidates = []
    for charset in ("utf-8", "gbk"):
        try:
            candidates.append(raw.decode(charset))
        except UnicodeDecodeError:
            continue
    if not candidates:
        return raw.decode("utf-8", errors="replace")
    if len(candidates) == 1:
        return candidates[0]

    def han_count(text: str) -> int:
        return sum(1 for ch in text if '\u3400' <= ch <= '\u9fff' or '\u3000' <= ch <= '\u303f')

    utf8_text, gbk_text = candidates[0], candidates[1]
    return gbk_text if han_count(gbk_text) > han_count(utf8_text) else utf8_text


def _wrap(command: str, shell: str) -> list[str]:
    """和真正执行时用同一套包装，测出来的结果才有意义。"""
    try:
        import ws_handler

        return ws_handler._wrap_command(command, shell)
    except Exception:  # pragma: no cover - ws_handler 不可用时退回等价写法
        if shell == "powershell":
            return ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command]
        return ["cmd.exe", "/c", command]


def _kill_tree(proc: subprocess.Popen) -> None:
    """cmd.exe 被结束不代表它启动的子进程结束，得连子孙一起收掉。"""
    try:
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            capture_output=True,
            timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        proc.kill()


def _run(command: str, shell: str) -> dict:
    started = time.perf_counter()
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.Popen(
            _wrap(command, shell),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=flags,
        )
    except OSError as exc:
        raise HTTPException(status_code=400, detail=f"命令启动不了：{exc}") from exc

    def elapsed() -> int:
        return int((time.perf_counter() - started) * 1000)

    try:
        stdout, stderr = proc.communicate(timeout=TEST_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        _kill_tree(proc)
        try:
            stdout, stderr = proc.communicate(timeout=3)
        except subprocess.TimeoutExpired:
            stdout, stderr = b"", b""
        return {
            "timed_out": True,
            "timeout": TEST_TIMEOUT_SECONDS,
            "duration_ms": elapsed(),
            "stdout": _decode(stdout or b"")[-_OUTPUT_LIMIT:],
            "stderr": _decode(stderr or b"")[-_OUTPUT_LIMIT:],
        }

    return {
        "timed_out": False,
        "returncode": proc.returncode,
        "duration_ms": elapsed(),
        "stdout": _decode(stdout or b"")[-_OUTPUT_LIMIT:],
        "stderr": _decode(stderr or b"")[-_OUTPUT_LIMIT:],
    }


@router.post("/api/test")
async def test_command(request: Request) -> dict:
    _require_local(request)
    if request.headers.get(_EDITOR_HEADER) != "1":
        raise HTTPException(status_code=403, detail="缺少编辑器请求头")

    body = await request.json()
    body = body if isinstance(body, dict) else {}
    command = str(body.get("command") or "").strip()
    shell = "powershell" if body.get("shell") == "powershell" else "cmd"
    if not command:
        raise HTTPException(status_code=400, detail="命令是空的")
    if len(command) > 4000:
        raise HTTPException(status_code=400, detail="命令太长，拆成一条脚本更稳")

    logger.info("编辑器测试命令（%s）：%s", shell, command)
    return await asyncio.to_thread(_run, command, shell)
