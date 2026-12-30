"""指令社区的一键导入入口。

社区站是 GitHub Pages 上的公开静态页，点「一键导入」时浏览器直接
`POST http://127.0.0.1:5202/api/community/import`。这个入口会往 `orderlist.json`
写一张带 `_exec` 的卡片，也就是「任意网页能不能往用户机器里塞一条可执行命令」的
那道闸门，所以三道校验一道都不能省：

- 对端回环 + Host 头本机：和 `/editor` 共用 `netguard`，防 DNS rebinding。
- Origin 白名单：只认社区站自己的源，外加本机页面。浏览器脚本改不了 Origin，
  所以这一层拦的就是「别的网页偷着往本机发 POST」。
- 字段白名单：只收社区站约定的字段，卡片里其它属性全由服务端定。

不挂 CORS 中间件：只有这一个接口对外，自己写头比给整个 /api 开一道口子窄。
请求体里的卡片形态（操作类型、宽度、运行方式、终端窗口、安全确认、回执、
开关两条命令、滑块参数）走 `card` 这一份白名单；危险命令的那一次确认仍然
由服务端按命令内容兜底，网页说了不算。

落盘之前一定会问一句：确认窗在 GUI 线程，由 `main.py` 通过 `set_confirm_hook`
注入，用户点「导入」才写。headless 没有窗口，按同意处理——否则 `--headless` 联调
时这个接口永远用不了。同一时刻只处理一条：上一条没结束，下一条在锁外排队。
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Callable
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from config import store
from control import process

import i18n
import netguard

router = APIRouter(prefix="/api/community")

logger = logging.getLogger(__name__)

# 只认这一个来源：社区站以后换域名，改 store 里的社区地址即可。
_SOURCE = "handeck-commands-hub"
# Supabase 主键（uuid）会拼进 action_id 再下发给手机，字符集必须收紧。
_ID_RE = re.compile(r"[0-9A-Za-z][0-9A-Za-z_-]{0,63}")
_TITLE_LIMIT = 80        # 与库里的 check 对齐
_COMMAND_LIMIT = 20000
_SUBTITLE_LIMIT = 32     # 手机卡片只有一行小字

# 社区站的色名落到具体色值；站点里挑的自定义色是 #rrggbb，原样透传。
# 客户端按 accent 直接算配色，所以这里不做四色压平，保留作者选的颜色。
_TONE_HEX = {
    "blue": "#0d84ff",
    "teal": "#0d9488",
    "violet": "#7c5cff",
    "orange": "#ff6900",
    "green": "#00b578",
    "rose": "#e5484d",
}
_ACCENT_HEX_RE = re.compile(r"#[0-9a-f]{6}")

# 这类命令在手机上点一下就会真的执行，拦不住误触的代价太高，默认要一次确认。
# 只做最简单的子串判断：宁可多一次点击，也不要少一次。
_RISKY_TOKENS_WINDOWS = (
    "shutdown",
    "restart-computer",
    "stop-computer",
    "format-volume",
    "format ",
    "diskpart",
    "clear-disk",
    "del /f",
    "del /q",
    "rd /s",
    "rmdir /s",
    "remove-item -recurse",
    "remove-item -force",
)
_RISKY_PATTERNS_LINUX = (
    # 提权命令：sudo / pkexec / doas / su（su 仅在命令位置匹配，避免误伤路径或单词）
    re.compile(r"\b(?:sudo|pkexec|doas)\b", re.IGNORECASE),
    re.compile(r"(?:^|[;&|(\s])(?:/(?:usr/)?bin/)?su(?=$|[;&|)\s])"),
    # 破坏性删除：rm -rf / -fr / -r -f / -f / --recursive / --force 及 shred / srm
    re.compile(
        r"\brm\b[^;&|\n]*(?:\s-[a-zA-Z]*[rRf][a-zA-Z]*\b|\s--(?:recursive|force)\b)"
    ),
    re.compile(r"\b(?:shred|srm)\b", re.IGNORECASE),
    # 格式化 / 分区 / 块设备覆盖
    re.compile(r"\bmkfs(?:\.[a-z0-9_+-]+)?\b", re.IGNORECASE),
    re.compile(
        r"\b(?:wipefs|fdisk|sfdisk|cfdisk|gdisk|parted|blkdiscard|cryptsetup|lvremove|vgremove|pvremove)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\bdd\b[^;&|\n]*(?:\bof=|\s+)", re.IGNORECASE),
    re.compile(r">\s*/dev/(?:sd|hd|vd|nvme|mmcblk|loop|mapper)\S*", re.IGNORECASE),
    # 电源与运行级别变更
    re.compile(r"\b(?:reboot|poweroff|halt|shutdown)\b", re.IGNORECASE),
    re.compile(
        r"\bsystemctl\s+(?:poweroff|reboot|halt|kexec|rescue|emergency|isolate)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b(?:init|telinit)\s+[06]\b", re.IGNORECASE),
    # 强制终止进程：kill / pkill / killall 的 -9 / -KILL / -SIGKILL / -s KILL 等变体
    re.compile(
        r"\b(?:kill|pkill|killall)\b[^;&|\n]*(?:\s-(?:9|(?:sig)?kill)\b|\s(?:-s\s+|--signal(?:=|\s+))(?:9|(?:sig)?kill)\b)",
        re.IGNORECASE,
    ),
    # 递归权限/属主修改与防火墙清空
    re.compile(
        r"\b(?:chmod|chown)\b[^;&|\n]*(?:\s-[a-zA-Z]*R[a-zA-Z]*\b|\s--recursive\b)"
    ),
    re.compile(
        r"\b(?:iptables|nft|ufw)\b[^;&|\n]*\b(?:flush|reset|disable)\b",
        re.IGNORECASE,
    ),
    # 远程脚本直接管道进 shell（含绝对路径与 env 包装）
    re.compile(
        r"\b(?:curl|wget)\b[^;\n]*\|\s*(?:(?:/[^\s;&|]+/)?env\s+)?(?:/[^\s;&|]+/)?(?:ba|da|z|k|a)?sh\b",
        re.IGNORECASE,
    ),
)

_LOCAL_ONLY = "指令社区只能连本机"

# 社区卡片的形态字段白名单：键名和编辑器写进 orderlist.json 的完全一致，
# 值域也按手机端真正认的范围收窄，别让网页决定这台电脑怎么执行。
_CARD_TYPES = ("button", "toggle", "slider")
_ACCENTS = ("blue", "orange", "green", "red")
_CONFIRM_LIMIT = 40
_UNIT_LIMIT = 6

# 一次只处理一条：上一条没确认完，下一条在锁外等着，不会叠出第二个确认窗。
_import_lock = asyncio.Lock()

# GUI 就绪后由 main.py 注入，签名是 (payload) -> "import" / "cancel"，同步阻塞。
_confirm_hook: Callable[[dict], str] | None = None


def set_confirm_hook(hook: Callable[[dict], str]) -> None:
    global _confirm_hook
    _confirm_hook = hook


async def _ask_confirm(approval: dict) -> str:
    """把这条命令摆到用户面前等一句答复。

    headless 没有窗口可弹，按同意处理——否则 `--headless` 联调时这个接口永远用不了。
    """
    hook = _confirm_hook
    if hook is None:
        logger.info("没有界面可询问，直接导入「%s」", approval.get("title") or "")
        return "import"
    try:
        return await asyncio.to_thread(hook, approval)
    except Exception:  # pragma: no cover - 窗口出事时宁可没导入，也不能变成写入
        logger.exception("导入确认窗出错，按取消处理")
        return "cancel"


def _community_origin() -> str:
    """社区地址的源（scheme://host[:port]），跟着 community.json 走。"""
    url = store.get_community_url()
    try:
        parts = urlsplit(url)
    except ValueError:
        return ""
    if not parts.scheme or not parts.hostname:
        return ""
    port = f":{parts.port}" if parts.port else ""
    return f"{parts.scheme}://{parts.hostname}{port}".lower()


def _origin_allowed(origin: str) -> bool:
    """Origin 白名单：社区站自己，或本机页面（任意端口）。

    `null`（file:// 页面、sandbox iframe）一律拒绝：`<iframe sandbox>` 就能造出
    Origin: null，放行等于给任何网页留了一道后门。
    """
    if not origin:
        # 浏览器发起的跨源请求一定带 Origin；不带的是 curl 这类本机脚本。
        return True
    value = origin.strip().lower()
    if value == _community_origin():
        return True
    try:
        parts = urlsplit(value)
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and (parts.hostname or "") in netguard.LOCAL_HOST_NAMES


def _cors_headers(origin: str) -> dict[str, str]:
    headers = {
        "Access-Control-Allow-Methods": "POST, OPTIONS",
        "Access-Control-Allow-Headers": "content-type",
        "Access-Control-Max-Age": "600",
        "Vary": "Origin",
        "Cache-Control": "no-store",
    }
    if origin:
        headers["Access-Control-Allow-Origin"] = origin
    return headers


def _reject_origin(request: Request, origin: str) -> None:
    if _origin_allowed(origin):
        return
    logger.warning("拒绝指令导入：Origin 不在白名单（%s）", origin or "缺失")
    raise HTTPException(status_code=403, detail=i18n.t("这个网页不能往本机导入指令"))


def _fail(headers: dict[str, str], message: str) -> JSONResponse:
    """业务失败也用 200：页面靠 `ok: false` 判读，错误文案原样弹给用户。"""
    return JSONResponse({"ok": False, "error": i18n.t(message)}, headers=headers)


def _text(value: object) -> str:
    """只认字符串：数字、对象、null 一律当空，免得把 `{'a': 1}` 写成标题。"""
    return value.strip() if isinstance(value, str) else ""


def _needs_confirm(command: str) -> bool:
    if process.is_windows_platform():
        lowered = " ".join(command.split()).lower()
        return any(token in lowered for token in _RISKY_TOKENS_WINDOWS)
    return any(pattern.search(command) for pattern in _RISKY_PATTERNS_LINUX)


def _flag(value: object, default: bool = False) -> bool:
    """只认真正的布尔：字符串 "false" 不能当成开。"""
    return value if isinstance(value, bool) else default


def _number(value: object, fallback: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return fallback
    return float(value)


def _parse_card(raw: object) -> dict:
    """社区卡片形态：白名单取值，其它键一律不认。

    手机端只给按钮卡弹二次确认；开关和滑块带着确认标记会让卡片点了没反应，
    所以这两类不接收这个字段。
    """
    source = raw if isinstance(raw, dict) else {}
    kind = _text(source.get("type")).lower()
    if kind not in _CARD_TYPES:
        kind = "button"

    card = {
        "type": kind,
        "span": 2 if _number(source.get("span"), 1) == 2 else 1,
        "_wait": _flag(source.get("_wait")),
        "_hidden": _flag(source.get("_hidden"), default=True),
        # 回执只对「等待完成」有效，社区卡片里带 _receipt 的启动即走一律不算数。
        "_receipt": _flag(source.get("_receipt")) and _flag(source.get("_wait")),
    }

    if kind == "toggle":
        card["_exec_on"] = _text(source.get("_exec_on"))[:_COMMAND_LIMIT]
        card["_exec_off"] = _text(source.get("_exec_off"))[:_COMMAND_LIMIT]
    elif kind == "slider":
        low = _number(source.get("min"), 0.0)
        high = _number(source.get("max"), 100.0)
        if high <= low:
            high = low + 1
        card["min"] = int(low) if low.is_integer() else low
        card["max"] = int(high) if high.is_integer() else high
        card["step"] = max(1, int(_number(source.get("step"), 1)))
        card["unit"] = _text(source.get("unit"))[:_UNIT_LIMIT]
        start = _number(source.get("value"), float(card["min"]))
        card["value"] = min(max(start, card["min"]), card["max"])
        if float(card["value"]).is_integer():
            card["value"] = int(card["value"])
    else:
        card["require_confirm"] = _flag(source.get("require_confirm"))
        card["confirm_msg"] = _text(source.get("confirm_msg"))[:_CONFIRM_LIMIT]

    return card


def _accent(payload: dict) -> str:
    """颜色：预设四色照办，社区色名落成色值，自定义 #rrggbb 直接透传。"""
    raw = _text(payload.get("accent")).lower()
    if raw in _ACCENTS or _ACCENT_HEX_RE.fullmatch(raw):
        return raw
    tone = _text(payload.get("tone")).lower()
    if _ACCENT_HEX_RE.fullmatch(tone):
        return tone
    return _TONE_HEX.get(tone, "blue")


@router.options("/import")
async def import_preflight(request: Request) -> Response:
    """Chrome 的私网访问校验会先发 OPTIONS，不回 `Allow-Private-Network` 就被拦。"""
    netguard.require_local(request, _LOCAL_ONLY)
    origin = request.headers.get("origin") or ""
    _reject_origin(request, origin)
    headers = _cors_headers(origin)
    headers["Access-Control-Allow-Private-Network"] = "true"
    return Response(status_code=204, headers=headers)


@router.post("/import")
async def import_command(request: Request) -> JSONResponse:
    netguard.require_local(request, _LOCAL_ONLY)
    origin = request.headers.get("origin") or ""
    _reject_origin(request, origin)
    headers = _cors_headers(origin)

    try:
        payload = await request.json()
    except Exception:
        return _fail(headers, "请求内容不是 JSON")
    if not isinstance(payload, dict):
        return _fail(headers, "请求内容不是 JSON")

    if _text(payload.get("source")) != _SOURCE:
        return _fail(headers, "这条指令不是来自指令社区")

    raw_id = _text(payload.get("id"))
    if not _ID_RE.fullmatch(raw_id):
        return _fail(headers, "指令编号不对")

    title = _text(payload.get("title"))[:_TITLE_LIMIT]
    if not title:
        return _fail(headers, "这条指令没有标题")

    command = _text(payload.get("command"))
    if len(command) > _COMMAND_LIMIT:
        return _fail(headers, "命令太长，拆成一条脚本更稳")

    # 手机连的是当前这台电脑：别的系统的命令导进来只会是一条点了就失败的卡片。
    expected_os = "windows" if process.is_windows_platform() else "linux"
    if _text(payload.get("os")).lower() != expected_os:
        message = (
            "这条指令不是给 Windows 的，本机跑不了"
            if process.is_windows_platform()
            else "这条指令不是给 Linux 的，本机跑不了"
        )
        return _fail(headers, message)

    card = _parse_card(payload.get("card"))
    if card["type"] == "toggle":
        # 老社区站只发一条 command：当成「打开时执行」
        if not card["_exec_on"] and not card["_exec_off"] and command:
            card["_exec_on"] = command
        if not card["_exec_on"] and not card["_exec_off"]:
            return _fail(headers, "开关卡片要写清打开和关闭各自执行什么")
        command = card["_exec_on"] or card["_exec_off"]
    elif not command:
        return _fail(headers, "命令是空的")

    description = _text(payload.get("description"))
    subtitle = description.splitlines()[0][:_SUBTITLE_LIMIT] if description else ""

    action_id = f"hub_{raw_id}"
    raw_env = _text(payload.get("env")).lower()
    if process.is_windows_platform():
        shell_kind = "powershell" if raw_env == "powershell" else "cmd"
    else:
        if not raw_env:
            shell_kind = process.default_shell()
        elif process.is_supported_shell(raw_env):
            shell_kind = process.normalize_shell(raw_env)
        else:
            return _fail(headers, "Linux 首版只支持 sh 或 bash")

    # 危险命令宁可多一次点击：按钮卡由服务端补一次确认；开关和滑块在手机端
    # 本来就不弹确认，只能在电脑这边的导入确认窗里把话说明白。
    probes = (command, card.get("_exec_off") or "")
    risky = any(_needs_confirm(text) for text in probes if text)

    item = {
        "action_id": action_id,
        "title": title,
        "subtitle": subtitle.strip(),
        "icon": _text(payload.get("icon")),  # store 校验内置图标名或 http(s) 链接，不合法会落 circle
        "accent": _accent(payload),
        "type": card["type"],
        "span": card["span"],
        "_shell": shell_kind,
        "_wait": card["_wait"],
        "_hidden": card["_hidden"],
        "_receipt": card["_receipt"],
    }

    if card["type"] == "toggle":
        item["_exec_on"] = card["_exec_on"]
        item["_exec_off"] = card["_exec_off"]
        item["value"] = False
    elif card["type"] == "slider":
        item["_exec"] = command
        item["min"] = card["min"]
        item["max"] = card["max"]
        item["step"] = card["step"]
        item["unit"] = card["unit"]
        item["value"] = card["value"]
    else:
        item["_exec"] = command
        item["require_confirm"] = card["require_confirm"] or risky
        if card["confirm_msg"]:
            item["confirm_msg"] = card["confirm_msg"]

    approval = {
        "title": title,
        "shell": "PowerShell" if shell_kind == "powershell" else shell_kind,
        "shell_kind": shell_kind,
        "author": _text(payload.get("author_name")),
        "command": command,
        "command_off": card.get("_exec_off") or "",
        "card_type": card["type"],
        "span": card["span"],
        "wait": card["_wait"],
        "show_window": card["_hidden"] is False,
        "needs_confirm": item.get("require_confirm", False),
        "confirm_msg": item.get("confirm_msg", ""),
        "risky": risky,
        "overwrites": store.find_action(action_id) is not None,
    }

    async with _import_lock:
        verdict = await _ask_confirm(approval)
        if verdict != "import":
            # 取消或没人回来：网页那边只要把按钮放回原样，不该再弹一条失败文案。
            return JSONResponse(
                {"ok": False, "cancelled": True, "timeout": verdict == "timeout"},
                headers=headers,
            )
        result = store.upsert_import_item(item)
        if result is None:
            return _fail(headers, "写入 orderlist.json 失败")

    # 手机端不刷新的话，用户会以为没导进来。
    try:
        import ws_handler

        ws_handler.push_orderlist()
    except Exception:  # pragma: no cover - 推送失败不影响已经落盘的卡片
        logger.warning("导入后推送指令列表失败", exc_info=True)

    logger.info("从指令社区%s「%s」（%s）", "导入" if result == "created" else "更新", title, action_id)
    return JSONResponse(
        {"ok": True, "action_id": action_id, "created": result == "created"}, headers=headers
    )
