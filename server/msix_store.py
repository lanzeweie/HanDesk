"""Windows MSIX 与微软商店更新检测（Windows 专属）。

跨平台分层：本模块封装 `kernel32.GetCurrentPackageFullName` 与 `winsdk` WinRT 调用；
非 Windows 平台或无包身份的绿色版会在第一步直接短路，不触发任何 WinRT 导入。

渠道判定三步链（进程生命周期内恒定，缓存一次）：
1. `GetCurrentPackageFullName` != 15700（排除绿色包 / 安装包 / 源码开发态）；
2. `Package.current.id.name` 匹配官方清单 `553787E6.5091851C1C97B`；
3. `Package.current.signature_kind == PackageSignatureKind.STORE`（排除自签名侧载包）。
"""

from __future__ import annotations

import ctypes
import functools
import logging
import os
import sys
import threading
import webbrowser
from dataclasses import dataclass
from typing import Any, Callable

logger = logging.getLogger(__name__)

CHANNEL_GITHUB = "github"
CHANNEL_STORE = "store"
CHANNEL_OFF = "off"

# 与 打包资源/MSIX/AppxManifest.xml 的 Identity.Name 及 Partner Center Store ID 一致。
STORE_IDENTITY_NAME = "553787E6.5091851C1C97B"
STORE_PRODUCT_ID = "9pc5zqbjrt5w"
STORE_PROTOCOL_URL = f"ms-windows-store://pdp/?ProductId={STORE_PRODUCT_ID}"

# 微软商店 InstallService 冷启动查询常需 4~7 秒，给 10 秒硬超时避免误判失败。
STORE_CHECK_TIMEOUT = 10.0

# 仅用于本机开发与打包冒烟验证：auto（默认）/ store / github / off。
_ENV_CHANNEL = "HANDECK_UPDATE_CHANNEL"
_APPMODEL_ERROR_NO_PACKAGE = 15700

# WinRT Windows.Foundation.AsyncStatus 枚举值
_ASYNC_COMPLETED = 1
_ASYNC_CANCELED = 2


@dataclass(frozen=True)
class StoreQueryOutcome:
    """一次微软商店更新查询的原始结果。"""

    ok: bool
    has_update: bool = False
    mandatory: bool = False
    error: str = ""


def has_package_identity() -> bool:
    """当前进程是否跑在 MSIX 包身份内。

    传空缓冲区调 `GetCurrentPackageFullName`：有包身份返回
    ERROR_INSUFFICIENT_BUFFER(122)，无包身份返回 APPMODEL_ERROR_NO_PACKAGE(15700)。
    纯 Win32 C API，不依赖 WinRT。
    """
    if sys.platform != "win32":
        return False
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        length = ctypes.c_uint32(0)
        return (
            kernel32.GetCurrentPackageFullName(ctypes.byref(length), None)
            != _APPMODEL_ERROR_NO_PACKAGE
        )
    except (AttributeError, OSError):
        return False


@functools.lru_cache(maxsize=1)
def detect_channel() -> str:
    """判定当前进程的更新渠道：'store' / 'github' / 'off'。"""
    override = os.environ.get(_ENV_CHANNEL, "").strip().lower()
    if override in (CHANNEL_GITHUB, CHANNEL_STORE, CHANNEL_OFF):
        logger.info("更新检查渠道已由环境变量覆盖：%s", override)
        return override

    if not has_package_identity():
        logger.info("更新检查渠道：github（无包身份）")
        return CHANNEL_GITHUB

    try:
        from winsdk.windows.applicationmodel import Package, PackageSignatureKind

        pkg = Package.current
        if pkg is None or pkg.id is None:
            logger.warning("检测到包身份但 Package.current 为空，回退 github 渠道")
            return CHANNEL_GITHUB

        pkg_name = str(pkg.id.name or "")
        if pkg_name.upper() != STORE_IDENTITY_NAME.upper():
            logger.info("更新检查渠道：github（包名 %s 非官方商店标识）", pkg_name)
            return CHANNEL_GITHUB

        sig_kind = pkg.signature_kind
        if sig_kind != PackageSignatureKind.STORE:
            sig_name = getattr(sig_kind, "name", str(sig_kind))
            logger.info(
                "更新检查渠道：github（检测到侧载 MSIX，signature_kind=%s）", sig_name
            )
            return CHANNEL_GITHUB

        logger.info("更新检查渠道：store（%s）", pkg_name)
        return CHANNEL_STORE
    except Exception as exc:
        logger.warning("读取 MSIX 包签名信息失败，回退 github 渠道：%s", exc)
        return CHANNEL_GITHUB


def _format_error(exc: BaseException) -> str:
    winerr = getattr(exc, "winerror", None)
    if winerr is not None:
        try:
            return f"hresult=0x{int(winerr) & 0xFFFFFFFF:08X}"
        except (TypeError, ValueError):
            pass
    return f"{type(exc).__name__}: {exc}"


def query_store_updates(
    *,
    ui_call: Callable[[Callable[[], None]], None] | None = None,
    hwnd: int = 0,
    timeout: float = STORE_CHECK_TIMEOUT,
) -> StoreQueryOutcome:
    """向微软商店查询当前包是否有可用更新。

    桌面桥（Windows.FullTrustApplication）调用 StoreContext 需要本进程合法 HWND
    并建议在 STA UI 线程发起；传入 `ui_call`（如 `wx.CallAfter`）时会在 UI 线程
    非阻塞发起异步操作，当前工作线程等待完成事件或超时后取消。
    """
    if sys.platform != "win32":
        return StoreQueryOutcome(ok=False, error="non_windows")

    done = threading.Event()
    result_box: list[StoreQueryOutcome] = []
    # 持有 ctx / op / 回调的强引用直到异步完成，防止 Python GC 提前回收导致回调丢失。
    holder: dict[str, Any] = {"ctx": None, "op": None, "cb": None}

    def _finish(outcome: StoreQueryOutcome) -> None:
        if not result_box:
            result_box.append(outcome)
        done.set()

    def _on_completed(async_op: Any, status: Any) -> None:
        try:
            code = int(status)
            if code == _ASYNC_COMPLETED:
                items = list(async_op.get_results() or [])
                mandatory = any(bool(getattr(u, "mandatory", False)) for u in items)
                _finish(
                    StoreQueryOutcome(
                        ok=True,
                        has_update=len(items) > 0,
                        mandatory=mandatory,
                    )
                )
            elif code == _ASYNC_CANCELED:
                _finish(StoreQueryOutcome(ok=False, error="canceled"))
            else:
                err_obj = getattr(async_op, "error_code", None)
                hr_val = getattr(err_obj, "value", None)
                if hr_val is not None:
                    err = f"hresult=0x{int(hr_val) & 0xFFFFFFFF:08X}"
                else:
                    err = f"async_status={code}"
                _finish(StoreQueryOutcome(ok=False, error=err))
        except Exception as exc:
            _finish(StoreQueryOutcome(ok=False, error=_format_error(exc)))

    def _start() -> None:
        try:
            from winsdk._winrt import initialize_with_window
            from winsdk.windows.services.store import StoreContext

            ctx = StoreContext.get_default()
            if ctx is None:
                _finish(StoreQueryOutcome(ok=False, error="context_none"))
                return
            if hwnd:
                initialize_with_window(ctx, int(hwnd))
            op = ctx.get_app_and_optional_store_package_updates_async()
            holder["ctx"] = ctx
            holder["op"] = op
            holder["cb"] = _on_completed
            op.completed = _on_completed
        except Exception as exc:
            _finish(StoreQueryOutcome(ok=False, error=_format_error(exc)))

    if ui_call is not None:
        try:
            ui_call(_start)
        except Exception as exc:
            return StoreQueryOutcome(ok=False, error=_format_error(exc))
    else:
        _start()

    if not done.wait(timeout=timeout):
        op = holder.get("op")
        if op is not None:
            try:
                op.cancel()
            except Exception:
                pass
        holder.clear()
        return StoreQueryOutcome(ok=False, error="timeout")

    outcome = result_box[0] if result_box else StoreQueryOutcome(ok=False, error="empty_outcome")
    holder.clear()
    return outcome


def open_store_page(fallback_url: str) -> bool:
    """优先直呼本机微软商店客户端定位到涵涵轻控详情页，失败再退回浏览器网页。"""
    if sys.platform == "win32":
        try:
            os.startfile(STORE_PROTOCOL_URL)  # noqa: S606 - 打开系统商店协议
            return True
        except OSError as exc:
            logger.warning("拉起微软商店协议失败，改用浏览器打开：%s", exc)
    try:
        webbrowser.open(fallback_url)
        return True
    except Exception:
        logger.exception("打开微软商店网页失败")
        return False
