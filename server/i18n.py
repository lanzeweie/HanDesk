"""界面语言：中文原文就是 key，英文查表。

- 中文环境原样返回；英文查 `_EN`，查不到就退回中文。
  漏翻只会看到中文，不会把 `tray.pair_qr` 这种 key 泄到界面上。
- 偏好存 id.json 的 `lang` 字段：`system` / `zh` / `en`，首次启动默认 `system`。
- `system` 在 Windows 走界面语言（GetUserDefaultUILanguage），Linux 走 locale。
  只有中英两种：中文（含 zh-TW / zh-HK）走中文，其余语言一律英文。
- 这里只管服务端自己弹的窗口、托盘、编辑器页面。手机端文案由客户端自己的
  js/i18n.js 决定，服务端推下去的回执文字跟服务端语言走。
"""

from __future__ import annotations

import ctypes
import locale
import logging
import sys

from config import store

logger = logging.getLogger(__name__)

PREF_SYSTEM = "system"
PREF_ZH = "zh"
PREF_EN = "en"
VALID = (PREF_SYSTEM, PREF_ZH, PREF_EN)

# 中文原文 → 英文。按控件分组，改文案时两边一起改。
# 带变量的条目两端都写 {name}，t() 用 str.format 填。
_EN: dict[str, str] = {
    # ---------------- 通用 ----------------
    "知道了": "OK",
    "关闭": "Close",
    "取消": "Cancel",
    "未命名设备": "Unnamed device",
    "未知设备": "Unknown device",
    # ---------------- 托盘 ----------------
    "服务地址：{addr}": "Server: {addr}",
    "当前版本 {version}": "Version {version}",
    "配对新手机": "Pair new phone",
    "开机自启动": "Launch at startup",
    "打开编辑器": "Open editor",
    "打开命令社区": "Open command hub",
    "打开数据目录": "Open data folder",
    "语言": "Language",
    "跟随系统": "System",
    "关于": "About",
    "退出 HanDeck": "Quit HanDeck",
    "有新版本可用，点开查看更新说明。": "A new version is available — open it for details.",
    "当前已是最新版本 {version}。": "You are on the latest version, {version}.",
    "当前已是商店最新版本 {version}。": "You are on the latest Microsoft Store version, {version}.",
    "检查更新失败，请检查网络后再试。": "Update check failed. Check your network and try again.",
    "无法自动获取微软商店更新状态，是否直接打开微软商店查看？":
        "Could not check Microsoft Store for updates. Open Microsoft Store to check manually?",
    "打开微软商店": "Open Microsoft Store",
    "HanDeck 更新 {version}": "HanDeck update {version}",
    "HanDeck 有新版本可用": "HanDeck update available",
    "HanDeck 有重要更新可用": "Important HanDeck update available",
    "微软商店已上架新版本，点击前往更新。": "A new version is available on Microsoft Store. Click to update.",
    "检测到新版本发布，请打开微软商店确认更新。":
        "A new release is out. Open Microsoft Store to check for the update.",
    "无法生成配对信息，请查看日志。": "Could not create pairing info. Check the log.",
    "HanDeck 配对成功": "HanDeck paired",
    "已与「{name}」完成配对": "Paired with “{name}”",
    "HanDeck 配对新设备": "HanDeck pairing",
    "配对失败：{reason}": "Pairing failed: {reason}",
    "打不开浏览器，请手动访问 {url}": "Could not open a browser. Open {url} manually.",
    "打不开浏览器，社区地址：{url}": "Could not open a browser. Command hub: {url}",
    "打不开浏览器，地址：{url}": "Could not open a browser: {url}",
    "已开启开机自启动": "Launch at startup enabled",
    "已关闭开机自启动": "Launch at startup disabled",
    "Windows 没有接受这次改动，请到「设置 → 应用 → 启动」里手动设置。":
        "Windows did not accept the change. Set it manually in Settings > Apps > Startup.",
    "写入注册表失败，可能被安全软件拦截。":
        "Could not write the registry entry — a security tool may be blocking it.",
    "写入桌面自启动文件失败，请检查自启动目录的权限。":
        "Could not write the desktop autostart file. Check permissions on the autostart folder.",
    "数据目录：{path}": "Data folder: {path}",
    "HanDeck 已在后台运行": "HanDeck is running in the background",
    "右键托盘图标可以勾选「开机自启动」，下次开机它自己就起来了。":
        "Right-click the tray icon and turn on “Launch at startup” so it starts on its own next time.",
    "点击托盘图标可以勾选「开机自启动」，下次开机它自己就起来了。":
        "Click the tray icon and turn on “Launch at startup” so it starts on its own next time.",
    # ---------------- 配对窗口 ----------------
    "HanDeck · 添加手机": "HanDeck · Add phone",
    "扫码": "QR code",
    "口令": "PIN",
    "下载": "Download",
    "用手机扫码下载手机端": "Scan to download the phone app",
    "安卓 64 位安装包": "Android 64-bit package",
    "用手机相机扫这张码": "Scan this with your phone camera",
    "手机上点「添加电脑」，把这个码扫进去就行":
        "Tap “Add computer” on the phone and scan this code.",
    "二维码生成失败，请查看日志": "Could not generate the QR code. Check the log.",
    "在手机上输入这 6 位数字": "Type these 6 digits on your phone",
    "手机和电脑在同一个 Wi-Fi 下，输错 3 次这张口令就作废":
        "Phone and computer must be on the same Wi-Fi. Three wrong tries void this PIN.",
    "这张码 {seconds} 秒后失效": "This code expires in {seconds}s",
    "这串口令 {seconds} 秒后失效": "This PIN expires in {seconds}s",
    # ---------------- 关于 / 更新窗口 ----------------
    "关于 HanDeck · 涵涵轻控": "About HanDeck",
    "版权所有 © 涵涵大王": "© 涵涵大王. All rights reserved.",
    "联系邮箱": "Email",
    "QQ群": "QQ group",
    "微软商店": "Microsoft Store",
    "HanDeck · 版本更新": "HanDeck · Update",
    "新版本 {version}": "New version {version}",
    "当前 {version}": "Current {version}",
    "这个版本没有写更新说明。": "No release notes for this version.",
    "前往 GitHub 下载": "Download from GitHub",
    "微软商店有新版本可用": "Update available on Microsoft Store",
    "微软商店有重要更新可用": "Important update available on Microsoft Store",
    "打开微软商店更新": "Update in Microsoft Store",
    "微软商店已发布新版本。在商店点击更新后，HanDeck 会自动关闭以完成升级。":
        "A new version is available on Microsoft Store. HanDeck will close automatically while the Store applies the update.",
    "微软商店已发布重要更新，建议尽快安装。在商店点击更新后，HanDeck 会自动关闭以完成升级。":
        "An important update is available on Microsoft Store. HanDeck will close automatically while the Store applies the update.",
    "检测到 HanDeck 已发布新版本。本机当前无法自动查询商店状态，请打开微软商店确认是否已上架。":
        "A new HanDeck release was detected, but this PC could not query Microsoft Store automatically. Open Microsoft Store to check if it is live.",
    # ---------------- 编辑器接口错误 ----------------
    "编辑器只允许在本机打开": "The editor only opens on this computer",
    "缺少编辑器请求头": "Missing editor request header",
    "items 必须是数组": "items must be an array",
    "动作数量过多": "Too many commands",
    "写入 orderlist.json 失败": "Could not write orderlist.json",
    # ---------------- 指令社区一键导入 ----------------
    "指令社区只能连本机": "The command hub only connects on this computer",
    "这个网页不能往本机导入指令": "This page can't import commands into this computer",
    "请求内容不是 JSON": "The request body is not JSON",
    "这条指令不是来自指令社区": "This command didn't come from the command hub",
    "开关卡片要写清打开和关闭各自执行什么": "A toggle card needs a command for on, off, or both",
    "指令编号不对": "Invalid command id",
    "这条指令没有标题": "This command has no title",
    "这条指令不是给 Windows 的，本机跑不了":
        "This command is not for Windows, so it can't run on this computer",
    "这条指令不是给 Linux 的，本机跑不了":
        "This command is not for Linux, so it can't run on this computer",
    "本平台不支持该 Shell：{shell}":
        "This platform does not support the {shell} shell",
    "Linux 首版只支持 sh 或 bash":
        "The Linux release supports only sh or bash",
    # ---------------- 指令社区导入的确认窗 ----------------
    "从指令社区导入": "Import from the command hub",
    "确认后这张卡片会出现在手机主界面": "The card lands on your phone once you confirm",
    "命令": "Command",
    "测试输出": "Test output",
    "点「测试」会真的执行一次这条命令": "Test runs this command for real",
    "测试": "Test",
    "再测一次": "Test again",
    "导入": "Import",
    "正在执行…": "Running…",
    "启动失败：{error}": "Could not start: {error}",
    "来自 {author}": "from {author}",
    "开关卡片": "Toggle card",
    "滑块卡片": "Slider card",
    "整行": "Full width",
    "等待完成": "Waits for finish",
    "会弹出终端窗口": "Opens a console window",
    "手机上执行前会先弹确认": "The phone asks for confirmation first",
    "{text}：{msg}": "{text}: {msg}",
    "这张卡在手机上一按就执行，没有二次确认": "This card runs immediately on the phone, with no confirmation",
    "关闭时执行": "Runs when switched off",
    "会覆盖编辑器里已有的同名卡片": "Overwrites the existing card with the same id",
    "这台设备已经不在名单里": "This device is no longer paired",
    "名字不能空着": "The name cannot be empty",
    "名字最多 24 个字": "The name is limited to 24 characters",
    "命令启动不了：{error}": "Could not start the command: {error}",
    "命令是空的": "The command is empty",
    "命令太长，拆成一条脚本更稳": "Command too long — put it in a script instead",
    # ---------------- 卡片执行回执 ----------------
    "动作不在白名单内": "This action is not in the whitelist",
    "该动作需要二次确认": "This action needs confirmation",
    "该动作没有配置执行源": "This action has no execution backend configured",
    "命令返回码 {code}": "Exit code {code}",
    "命令无法启动：{error}": "Could not start the command: {error}",
    "动作执行失败：{error}": "Action failed: {error}",
    "非法 handler：{name}": "Invalid handler: {name}",
    "handler 模块不存在：{name}": "Handler module not found: {name}",
    "handler 未实现：{name}": "Handler not implemented: {name}",
    "命令模板需要数值参数，但收到的值与类型不符":
        "The command template needs a number, but the value had the wrong type",
    "滑块动作需要数值": "Slider actions need a number",
    "开关动作需要布尔值": "Toggle actions need a boolean",
    "这个开关没写打开时执行的命令": "This toggle has no command for turning on",
    "这个开关没写关闭时执行的命令": "This toggle has no command for turning off",
    "{seconds} 秒没有任何输出，已经停掉":
        "No output for {seconds}s — stopped",
    "跑满 {seconds} 秒还没结束，已经停掉":
        "Hit the {seconds}s limit — stopped",
}

# 读文件有开销，托盘菜单每次右键都要重建，语言在一次运行里是稳定的：
# 入缓存，切换时由 set_preference 覆盖。
_state: dict[str, str | None] = {"preference": None, "lang": None}


def _normalize(value: object) -> str:
    text = str(value or "").strip().lower()
    return text if text in VALID else PREF_SYSTEM


def preference() -> str:
    """用户显式选的语言偏好（system / zh / en）。"""
    if _state["preference"] is None:
        _state["preference"] = _normalize(store.get_language())
    return _state["preference"] or PREF_SYSTEM


def set_preference(value: object) -> str:
    """写入偏好并让缓存失效；返回规范化后的值。调用方负责重建界面。"""
    chosen = _normalize(value)
    _state["preference"] = chosen
    _state["lang"] = None
    store.save_identity({"lang": chosen})
    return chosen


def _windows_language() -> str | None:
    """Windows 界面语言：LANG_CHINESE = 0x04，其余一律英文。"""
    try:
        langid = ctypes.windll.kernel32.GetUserDefaultUILanguage()  # type: ignore[attr-defined]
    except Exception:
        return None
    return PREF_ZH if (int(langid) & 0x3FF) == 0x04 else PREF_EN


def _locale_language() -> str:
    code = ""
    try:
        code = (locale.getlocale()[0] or "").lower()
    except Exception:
        code = ""
    return PREF_ZH if code.startswith("zh") else PREF_EN


def system_language() -> str:
    """系统语言归一到 zh / en。"""
    if sys.platform == "win32":
        detected = _windows_language()
        if detected:
            return detected
    return _locale_language()


def current() -> str:
    """实际生效的语言（把 system 解析掉）。"""
    if _state["lang"] is None:
        pref = preference()
        _state["lang"] = pref if pref in (PREF_ZH, PREF_EN) else system_language()
    return _state["lang"] or PREF_ZH


def is_english() -> bool:
    return current() == PREF_EN


def t(text: str, /, **vars: object) -> str:
    """取译文。缺翻译就返回中文原文；占位符出错也不抛异常。

    text 是位置参数：模板里的 {text} 这类占位符才能作为关键字传进来。
    """
    key = str(text)
    out = _EN.get(key, key) if is_english() else key
    if vars:
        try:
            out = out.format(**vars)
        except (KeyError, IndexError, ValueError):
            logger.debug("文案占位符不匹配: %s", key)
    return out
