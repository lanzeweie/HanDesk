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

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, Response, StreamingResponse

from config import store
from control import process

import icon_cache
import i18n
import netguard

router = APIRouter(prefix="/editor")

logger = logging.getLogger(__name__)

_STATIC_DIR = Path(__file__).resolve().parent / "static"
_EDITOR_HEADER = "x-handeck-editor"
_LOCAL_ONLY = "编辑器只允许在本机打开"

# 测试是给人边跑边看的，判断「卡住」的标准不是总时长，而是「多久没有新的输出」。
# 编译、打包、拉取这类大命令可以跑几分钟，只要它一直在吐东西就一直让它跑。
TEST_IDLE_SECONDS = 15   # 连续这么久没有任何输出 → 判定它在等一个不会来的输入
TEST_MAX_SECONDS = 300   # 总时长上限，和手机端「等待完成」的 300 秒对齐
# run_id → 进程：页面上点「停止」时要连整棵进程树一起收掉。
_TEST_RUNS: dict[str, object] = {}
# 收进程树是 fire-and-forget，但任务得留强引用：没人持有的任务在 3.12 里可能被 GC 提前回收。
_TEST_TASKS: set[asyncio.Task] = set()


def running_test_pids() -> list[int]:
    """返回仍在运行中的编辑器测试子进程 PID，供退出时回收进程树。"""
    return [
        proc.pid
        for proc in list(_TEST_RUNS.values())
        if getattr(proc, "returncode", None) is None and getattr(proc, "pid", None)
    ]


def _spawn_kill(pid: int) -> None:
    """后台收一棵进程树，并把任务登记住直到它跑完。"""
    task = asyncio.get_running_loop().create_task(process.kill_tree(pid))
    _TEST_TASKS.add(task)

    def _done(done: asyncio.Task) -> None:
        _TEST_TASKS.discard(done)
        if not done.cancelled():
            done.exception()

    task.add_done_callback(_done)


# 本机校验（回环 + Host 头）放在 netguard 里，指令社区导入用的是同一套边界。


# --------------------------------------------------------------------------- #
# 页面与静态资源
# --------------------------------------------------------------------------- #


@router.get("")
@router.get("/")
async def editor_page(request: Request) -> HTMLResponse:
    netguard.require_local(request, _LOCAL_ONLY)
    html = (_STATIC_DIR / "index.html").read_text(encoding="utf-8")
    # 语言在服务端定好再吐出去：编辑器的 i18n.js 读 <html data-lang> 做首帧上色，
    # 不会先闪一屏中文。编辑器是纯静态文件，这里只替换一次根标签。
    tag = f'<html lang="{"en" if i18n.is_english() else "zh-CN"}" data-lang="{i18n.current()}">'
    html = html.replace('<html lang="zh-CN">', tag, 1)
    if not process.is_windows_platform():
        html = html.replace(
            'rundll32.exe user32.dll,LockWorkStation',
            'loginctl lock-session',
        )
    # 资源 URL 带文件修改时间：改了 app.css / app.js 刷新即生效，
    # 不用让浏览器去赌缓存有没有过期，也不用用户记得硬刷新。
    for name in ("app.css", "app.js", "i18n.js", "icons.js"):
        html = html.replace(
            f"/editor/assets/{name}",
            f"/editor/assets/{name}?v={_asset_version(name)}",
        )
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})


def _asset_version(name: str) -> str:
    """文件修改时间当版本号；读不到就退成 0，不影响页面打开。"""
    try:
        return str(int((_STATIC_DIR / name).stat().st_mtime))
    except OSError:
        return "0"


@router.get("/assets/{name}")
async def editor_asset(name: str, request: Request) -> FileResponse:
    netguard.require_local(request, _LOCAL_ONLY)
    # Windows 上含冒号的名称（如 C:xxx）会把 Path 拼接跳出静态目录，必须一并拦掉。
    if "/" in name or "\\" in name or ":" in name or name.startswith("."):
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
        ".txt": "text/plain; charset=utf-8",
    }.get(path.suffix, "application/octet-stream")
    return FileResponse(path, media_type=media, headers={"Cache-Control": "no-cache"})


# --------------------------------------------------------------------------- #
# 数据接口
# --------------------------------------------------------------------------- #


@router.get("/api/state")
async def get_state(request: Request) -> dict:
    netguard.require_local(request, _LOCAL_ONLY)
    return {
        "server_name": store.get_server_name(),
        "port": store.get_port(),
        "version": store.SERVER_VERSION,
        "community_url": store.get_community_url(),
        "lang": i18n.current(),
        "platform": "windows" if process.is_windows_platform() else "linux",
        "shells": list(process.supported_shells()),
        "default_shell": process.default_shell(),
        "items": store.load_orderlist(),
    }


@router.get("/api/icon-preview")
async def icon_preview(url: str, request: Request) -> Response:
    """图片链接的即时预览：复用服务端同一套拉取、校验与 SVG 清洗。

    走本机守门：这个接口能让这台电脑去请求任意外链，不能给局域网留口子。
    编辑器里显示「图片可用」就等于服务端已经能拉到、也认得这个格式。
    """
    netguard.require_local(request, _LOCAL_ONLY)
    # <img> 不受同源策略约束：外部网页也能让这台机器去拉内网地址。
    # 这里只认本机页面自己发的引用，跨站引用一律拒绝；不带这个头的旧浏览器保持原行为。
    if request.headers.get("sec-fetch-site", "").lower() == "cross-site":
        raise HTTPException(status_code=403, detail="Forbidden")
    if not icon_cache.is_remote_icon(url):
        raise HTTPException(status_code=400, detail="Not an image URL")
    try:
        ext, data = await asyncio.to_thread(icon_cache.preview_bytes, url)
    except icon_cache.IconFetchError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    headers = icon_cache.response_headers(ext)
    # 预览只给本机编辑器用，不需要跨源读取；`/icons/` 保持原样，手机端还要跨源。
    headers.pop("Access-Control-Allow-Origin", None)
    headers["Cache-Control"] = "no-store"  # 换了链接要立刻看到结果，别吃缓存
    return Response(content=data, media_type=icon_cache.media_type(ext), headers=headers)


@router.put("/api/orderlist")
async def put_orderlist(request: Request) -> dict:
    netguard.require_local(request, _LOCAL_ONLY)
    if request.headers.get(_EDITOR_HEADER) != "1":
        raise HTTPException(status_code=403, detail=i18n.t("缺少编辑器请求头"))

    try:
        body = await request.json()
    except (json.JSONDecodeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=i18n.t("请求内容不是 JSON")) from exc
    items = body.get("items") if isinstance(body, dict) else None
    if not isinstance(items, list):
        raise HTTPException(status_code=400, detail=i18n.t("items 必须是数组"))
    if len(items) > 200:
        raise HTTPException(status_code=400, detail=i18n.t("动作数量过多"))

    if not store.save_orderlist(items):
        raise HTTPException(status_code=500, detail=i18n.t("写入 orderlist.json 失败"))

    saved = store.load_orderlist()
    # 刚配好的外链图标先拉一遍：手机下一次重绘直接命中磁盘，不会先闪一下破图。
    icon_cache.warm(saved)

    # 让手机立刻拿到新卡片（watchdog 也会触发一次，重复推送无害）。
    try:
        import ws_handler

        ws_handler.push_orderlist()
    except Exception:  # pragma: no cover - 推送失败不影响保存
        pass

    return {"ok": True, "items": saved}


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
    netguard.require_local(request, _LOCAL_ONLY)
    return {"devices": _device_rows()}


@router.delete("/api/devices/{device_id}")
async def delete_device(device_id: str, request: Request) -> dict:
    netguard.require_local(request, _LOCAL_ONLY)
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
    shutting_down = getattr(runtime, "shutting_down", None)
    if shutting_down is not None and shutting_down.is_set():
        return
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
async def put_identity(request: Request, background: BackgroundTasks) -> dict:
    netguard.require_local(request, _LOCAL_ONLY)
    if request.headers.get(_EDITOR_HEADER) != "1":
        raise HTTPException(status_code=403, detail=i18n.t("缺少编辑器请求头"))

    try:
        body = await request.json()
    except (json.JSONDecodeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=i18n.t("请求内容不是 JSON")) from exc
    body = body if isinstance(body, dict) else {}
    name = " ".join(str(body.get("name") or "").split())
    if not name:
        raise HTTPException(status_code=400, detail=i18n.t("名字不能空着"))
    if len(name) > 24:
        raise HTTPException(status_code=400, detail=i18n.t("名字最多 24 个字"))

    store.save_identity({"name": name})
    logger.info("设备名改为「%s」", name)

    # 已经连着的手机不会重连，也就收不到新的 AUTH_OK：主动推一帧，顶栏立刻跟着改。
    try:
        import ws_handler

        ws_handler.push_server_info()
    except Exception:  # pragma: no cover - 推送失败不影响改名
        pass

    # 重播 mDNS 要几百毫秒，放到回执之后：输入框失焦到名字上屏不该等广播。
    # 局域网里别人还没听到新名字是几秒内自愈的事，网页卡住是当场就恼人的事。
    background.add_task(_reannounce_mdns)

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
    kwargs: dict[str, object] = {
        "stdin": asyncio.subprocess.DEVNULL,
        "stdout": asyncio.subprocess.PIPE,
        "stderr": asyncio.subprocess.PIPE,
    }
    if process.is_windows_platform():
        kwargs["creationflags"] = process.hidden_flags(True)
    else:
        kwargs["start_new_session"] = True
    try:
        proc = await asyncio.create_subprocess_exec(
            *process.wrap_command(command, shell),
            **kwargs,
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
            _spawn_kill(proc.pid)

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
    netguard.require_local(request, _LOCAL_ONLY)
    if request.headers.get(_EDITOR_HEADER) != "1":
        raise HTTPException(status_code=403, detail=i18n.t("缺少编辑器请求头"))

    try:
        body = await request.json()
    except (json.JSONDecodeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=i18n.t("请求内容不是 JSON")) from exc
    body = body if isinstance(body, dict) else {}
    command = str(body.get("command") or "").strip()
    raw_shell = str(body.get("shell") or "").strip().lower()
    shell = process.normalize_shell(raw_shell)
    if not process.is_windows_platform() and raw_shell and raw_shell != shell:
        raise HTTPException(
            status_code=400,
            detail=i18n.t("本平台不支持该 Shell：{shell}", shell=raw_shell),
        )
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
    netguard.require_local(request, _LOCAL_ONLY)
    if request.headers.get(_EDITOR_HEADER) != "1":
        raise HTTPException(status_code=403, detail=i18n.t("缺少编辑器请求头"))

    try:
        body = await request.json()
    except (json.JSONDecodeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=i18n.t("请求内容不是 JSON")) from exc
    body = body if isinstance(body, dict) else {}
    run_id = str(body.get("run_id") or "")
    proc = _TEST_RUNS.get(run_id)
    if proc is None:
        return {"stopped": False}
    await process.kill_tree(proc.pid)
    return {"stopped": True}

