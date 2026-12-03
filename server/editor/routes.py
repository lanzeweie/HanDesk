"""本机浏览器编辑器：动作卡片配置 + 实时预览。

安全边界：这个页面能写 `_exec`（等于任意命令执行能力），所以**只允许本机**
访问。任何来自局域网 IP 的请求一律 403。写入接口额外要求自定义请求头，
让浏览器跨站表单无法直接打到（跨域带自定义头会触发预检，被 CORS 挡掉）。
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse

from config import store
from control import process

import i18n

router = APIRouter(prefix="/editor")

logger = logging.getLogger(__name__)

_STATIC_DIR = Path(__file__).resolve().parent / "static"
_LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost", "::ffff:127.0.0.1"}
# Host 头里允许出现的本机名字（已剥掉端口）。
_LOCAL_HOST_NAMES = {"127.0.0.1", "localhost", "::1", "[::1]"}
_EDITOR_HEADER = "x-handeck-editor"

# 测试是给人边跑边看的，判断「卡住」的标准不是总时长，而是「多久没有新的输出」。
# 编译、打包、拉取这类大命令可以跑几分钟，只要它一直在吐东西就一直让它跑。
TEST_IDLE_SECONDS = 15   # 连续这么久没有任何输出 → 判定它在等一个不会来的输入
TEST_MAX_SECONDS = 300   # 总时长上限，和手机端「等待完成」的 300 秒对齐
# run_id → 进程：页面上点「停止」时要连整棵进程树一起收掉。
_TEST_RUNS: dict[str, object] = {}


def _host_only(value: str) -> str:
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


def _require_local(request: Request) -> None:
    # 第一层：对端地址必须是回环。
    host = getattr(getattr(request, "client", None), "host", "") or ""
    if host not in _LOCAL_HOSTS:
        raise HTTPException(status_code=403, detail=i18n.t("编辑器只允许在本机打开"))
    # 第二层：Host 头也必须是本机名字。DNS rebinding 让恶意域名解析到 127.0.0.1，
    # 对端地址那层照样过关，只有 Host 头还露着那个域名——这一层就是拦它的。
    raw_host = request.headers.get("host") or ""
    if _host_only(raw_host).lower() not in _LOCAL_HOST_NAMES:
        logger.warning("拒绝编辑器请求：Host 头不是本机（%s）", raw_host or "缺失")
        raise HTTPException(status_code=403, detail=i18n.t("编辑器只允许在本机打开"))


# --------------------------------------------------------------------------- #
# 页面与静态资源
# --------------------------------------------------------------------------- #


@router.get("")
@router.get("/")
async def editor_page(request: Request) -> HTMLResponse:
    _require_local(request)
    html = (_STATIC_DIR / "index.html").read_text(encoding="utf-8")
    # 语言在服务端定好再吐出去：编辑器的 i18n.js 读 <html data-lang> 做首帧上色，
    # 不会先闪一屏中文。编辑器是纯静态文件，这里只替换一次根标签。
    tag = f'<html lang="{"en" if i18n.is_english() else "zh-CN"}" data-lang="{i18n.current()}">'
    html = html.replace('<html lang="zh-CN">', tag, 1)
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})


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
        ".png": "image/png",
        ".ico": "image/x-icon",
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
        "community_url": store.get_community_url(),
        "lang": i18n.current(),
        "items": store.load_orderlist(),
    }


@router.put("/api/orderlist")
async def put_orderlist(request: Request) -> dict:
    _require_local(request)
    if request.headers.get(_EDITOR_HEADER) != "1":
        raise HTTPException(status_code=403, detail=i18n.t("缺少编辑器请求头"))

    body = await request.json()
    items = body.get("items") if isinstance(body, dict) else None
    if not isinstance(items, list):
        raise HTTPException(status_code=400, detail=i18n.t("items 必须是数组"))
    if len(items) > 200:
        raise HTTPException(status_code=400, detail=i18n.t("动作数量过多"))

    if not store.save_orderlist(items):
        raise HTTPException(status_code=500, detail=i18n.t("写入 orderlist.json 失败"))

    # 让手机立刻拿到新卡片（watchdog 也会触发一次，重复推送无害）。
    try:
        import ws_handler

        ws_handler.push_orderlist()
    except Exception:  # pragma: no cover - 推送失败不影响保存
        pass

    return {"ok": True, "items": store.load_orderlist()}


# --------------------------------------------------------------------------- #
# 已配对设备
# --------------------------------------------------------------------------- #


def _device_rows() -> list[dict]:
    """手机列表：白名单里的设备 + 此刻是否在线。"""
    try:
        import ws_handler

        online = set(ws_handler.online_device_ids())
    except Exception:  # pragma: no cover - 事件循环没起来时按全离线处理
        online = set()

    rows = []
    for device in store.load_devices():
        device_id = str(device.get("device_id") or "")
        rows.append(
            {
                "device_id": device_id,
                "name": str(device.get("name") or i18n.t("未命名设备")),
                "paired_at": str(device.get("paired_at") or ""),
                "last_seen": str(device.get("last_seen") or ""),
                "online": device_id in online,
            }
        )
    return rows


@router.get("/api/devices")
async def get_devices(request: Request) -> dict:
    _require_local(request)
    return {"devices": _device_rows()}


@router.delete("/api/devices/{device_id}")
async def delete_device(device_id: str, request: Request) -> dict:
    _require_local(request)
    if request.headers.get(_EDITOR_HEADER) != "1":
        raise HTTPException(status_code=403, detail=i18n.t("缺少编辑器请求头"))

    if not store.remove_device(device_id):
        raise HTTPException(status_code=404, detail=i18n.t("这台设备已经不在名单里"))

    logger.info("解除配对: %s", device_id)
    # 在线的连接要立刻断开，手机那边会收到 AUTH_FAIL 1004 并提示重新配对。
    try:
        import ws_handler

        ws_handler.schedule_disconnect_device(device_id)
    except Exception:  # pragma: no cover - 事件循环不在时白名单已经删掉了
        logger.warning("断开在线连接失败: %s", device_id, exc_info=True)

    return {"devices": _device_rows()}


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
        raise HTTPException(status_code=403, detail=i18n.t("缺少编辑器请求头"))

    body = await request.json()
    body = body if isinstance(body, dict) else {}
    name = " ".join(str(body.get("name") or "").split())
    if not name:
        raise HTTPException(status_code=400, detail=i18n.t("名字不能空着"))
    if len(name) > 24:
        raise HTTPException(status_code=400, detail=i18n.t("名字最多 24 个字"))

    store.save_identity({"name": name})
    logger.info("设备名改为「%s」", name)
    await asyncio.to_thread(_reannounce_mdns)
    return {"name": store.get_server_name()}


# --------------------------------------------------------------------------- #
# 命令测试
# --------------------------------------------------------------------------- #


def _line(payload: dict) -> bytes:
    """NDJSON：一行一个事件，前端边收边渲染。"""
    return (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")


async def _pump_lines(reader, name: str, queue: "asyncio.Queue") -> None:
    """按行读：控制台输出本来就是行的，行边界不会把中文切成两半。

    解码器和手机上那条执行链路共用一份：编码要按第一块定调子，逐行硬猜会把
    同一个流里的前后两行解成两种编码。
    """
    decoder = process.StreamDecoder()
    while True:
        line = await reader.readline()
        if not line:
            break
        await queue.put((name, decoder.feed(line)))
    await queue.put((name, None))


async def _stream_test(command: str, shell: str):
    """边跑边推。停止条件只看「多久没输出」，不看「总共跑了多久」。"""
    run_id = str(int(time.time() * 1000))
    started = time.perf_counter()
    try:
        proc = await asyncio.create_subprocess_exec(
            *process.wrap_command(command, shell),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            creationflags=process.hidden_flags(True),
        )
    except OSError as exc:
        yield _line(
            {"done": True, "started": False, "message": i18n.t("命令启动不了：{error}", error=exc)}
        )
        return

    _TEST_RUNS[run_id] = proc
    yield _line({"run_id": run_id})

    queue: "asyncio.Queue" = asyncio.Queue()
    pumps = [
        asyncio.create_task(_pump_lines(proc.stdout, "stdout", queue)),
        asyncio.create_task(_pump_lines(proc.stderr, "stderr", queue)),
    ]
    ended = None  # None = 自己跑完；idle / max = 被我们停掉
    try:
        closed = 0
        while closed < 2:
            elapsed = time.perf_counter() - started
            if elapsed >= TEST_MAX_SECONDS:
                ended = "max"
                break
            budget = min(TEST_IDLE_SECONDS, TEST_MAX_SECONDS - elapsed)
            try:
                name, text = await asyncio.wait_for(queue.get(), budget)
            except asyncio.TimeoutError:
                ended = "idle"
                break
            if text is None:
                closed += 1
                continue
            yield _line({"stream": name, "text": text})

        if ended:
            await process.kill_tree(proc.pid)
        try:
            await asyncio.wait_for(proc.wait(), 5)
        except asyncio.TimeoutError:
            pass
    finally:
        _TEST_RUNS.pop(run_id, None)
        for task in pumps:
            task.cancel()
        await asyncio.gather(*pumps, return_exceptions=True)
        # 前端断开（关页面 / 点停止）会把生成器直接掐掉，进程不能留在后台。
        if proc.returncode is None:
            asyncio.get_running_loop().create_task(process.kill_tree(proc.pid))

    payload = {
        "done": True,
        "returncode": proc.returncode,
        "duration_ms": int((time.perf_counter() - started) * 1000),
        "idle_seconds": TEST_IDLE_SECONDS,
        "max_seconds": TEST_MAX_SECONDS,
    }
    if ended:
        payload["stopped"] = ended
    yield _line(payload)


@router.post("/api/test")
async def test_command(request: Request) -> StreamingResponse:
    _require_local(request)
    if request.headers.get(_EDITOR_HEADER) != "1":
        raise HTTPException(status_code=403, detail=i18n.t("缺少编辑器请求头"))

    body = await request.json()
    body = body if isinstance(body, dict) else {}
    command = str(body.get("command") or "").strip()
    shell = "powershell" if body.get("shell") == "powershell" else "cmd"
    if not command:
        raise HTTPException(status_code=400, detail=i18n.t("命令是空的"))
    if len(command) > 4000:
        raise HTTPException(status_code=400, detail=i18n.t("命令太长，拆成一条脚本更稳"))

    logger.info("编辑器测试命令（%s）：%s", shell, command)
    return StreamingResponse(
        _stream_test(command, shell),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@router.post("/api/test/stop")
async def stop_test(request: Request) -> dict:
    _require_local(request)
    if request.headers.get(_EDITOR_HEADER) != "1":
        raise HTTPException(status_code=403, detail=i18n.t("缺少编辑器请求头"))

    body = await request.json()
    body = body if isinstance(body, dict) else {}
    run_id = str(body.get("run_id") or "")
    proc = _TEST_RUNS.get(run_id)
    if proc is None:
        return {"stopped": False}
    await process.kill_tree(proc.pid)
    return {"stopped": True}

