"""配对：扫码（主流程）+ 6 位口令（备选）。

QR 流程把 32 字节随机会话密钥直接编码进二维码，手机扫到即拥有密钥；
PIN 流程让口令明文永不触网 —— 两端用 `PBKDF2-SHA256(pin, mac, 100000)` 各自
派生同一把会话密钥（ARCHITECTURE.md §7.2）。

盐只有网卡 MAC，所以 6 位口令的暴力面靠三个硬约束兜住：会话 60 秒过期、
同一时刻只允许一个会话、连续 3 次验签失败立刻作废。
托盘再点一次「配对新手机」也会作废旧会话。
"""

from __future__ import annotations

import base64
import hashlib
import io
import logging
import secrets
import threading
import time
from dataclasses import dataclass, field
from urllib.parse import quote

logger = logging.getLogger(__name__)

PAIRING_TTL_SECONDS = 60
PBKDF2_ITERATIONS = 100_000
PIN_MAX_ATTEMPTS = 3
PAIR_SCHEME = "handeckd://pair"

_lock = threading.RLock()
_session: "PairingSession | None" = None


@dataclass
class PairingSession:
    """一次待配对会话的全部内存态，过期即作废。"""

    method: str  # "qr" | "pin"
    session_key: str  # 64 位 hex（32 字节）
    expires_at: float
    pin: str | None = None
    qr_url: str | None = None
    paired_device_id: str | None = None
    failed_attempts: int = 0
    created_at: float = field(default_factory=time.time)

    @property
    def expired(self) -> bool:
        return time.time() >= self.expires_at

    @property
    def remaining(self) -> int:
        return max(0, int(self.expires_at - time.time()))


def derive_session_key(pin: str, mac: str) -> str:
    """PIN 派生会话密钥，与服务端/手机端完全一致的 64 位 hex。"""
    return hashlib.pbkdf2_hmac(
        "sha256",
        str(pin).encode("utf-8"),
        str(mac).encode("utf-8"),
        iterations=PBKDF2_ITERATIONS,
    ).hex()


def build_pair_url(ip: str, port: int, session_key: str, name: str) -> str:
    """二维码内容：手机扫到后自己生成 device_id 并发 PAIR_HELLO。

    `name` 必须 URL 编码：设备名常含中文和括号，直接拼进 query 会让
    手机的扫码结果在解析时空格/符号处断裂。
    """
    query = (
        f"ip={quote(str(ip), safe='')}&port={int(port)}"
        f"&key={quote(str(session_key), safe='')}&name={quote(str(name), safe='')}"
    )
    return f"{PAIR_SCHEME}?{query}"


def qr_png_bytes(text: str) -> bytes:
    """生成二维码 PNG 字节流，供 wx.StaticBitmap 直接显示。"""
    import qrcode

    image = qrcode.make(text, box_size=8, border=2)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def qr_data_uri(text: str) -> str:
    """调试/浏览器联调用的 data URI 形式。"""
    encoded = base64.b64encode(qr_png_bytes(text)).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def start(method: str, *, ip: str, port: int, name: str, mac: str) -> PairingSession:
    """开启一次配对会话，作废之前未完成的会话。"""
    global _session
    method = "pin" if str(method).lower() == "pin" else "qr"
    session = PairingSession(
        method=method,
        session_key=secrets.token_hex(32),
        expires_at=time.time() + PAIRING_TTL_SECONDS,
    )

    if method == "qr":
        session.qr_url = build_pair_url(ip, port, session.session_key, name)
    else:
        session.pin = f"{secrets.randbelow(1_000_000):06d}"
        session.session_key = derive_session_key(session.pin, mac)

    with _lock:
        _session = session
    logger.info("配对会话已开启（%s，%s 秒有效）", method, PAIRING_TTL_SECONDS)
    return session


def get_active() -> PairingSession | None:
    """当前可用会话；已过期则顺手清掉。"""
    global _session
    with _lock:
        session = _session
        if session is None:
            return None
        if session.expired:
            logger.info("配对会话已过期，自动作废")
            _session = None
            return None
        return session


def current_key() -> str | None:
    """PAIR_HELLO 校验时取本次会话应有的密钥。"""
    session = get_active()
    return session.session_key if session is not None else None


def register_failure() -> None:
    """口令验签失败：连错 3 次直接作废会话，堵住 60 秒内的在线穷举。"""
    global _session
    with _lock:
        session = _session
        if session is None or session.method != "pin":
            return
        session.failed_attempts += 1
        if session.failed_attempts >= PIN_MAX_ATTEMPTS:
            logger.info("口令连续输错 %s 次，作废本次配对", session.failed_attempts)
            _session = None


def mark_paired(device_id: str) -> None:
    """配对成功后立刻作废会话：一次口令/扫码只能换一次授权。"""
    global _session
    with _lock:
        if _session is not None:
            _session.paired_device_id = device_id
        _session = None


def invalidate() -> None:
    """窗口关闭或用户取消时主动作废。"""
    global _session
    with _lock:
        _session = None
