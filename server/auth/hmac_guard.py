"""重连鉴权与指令签名校验（HMAC-SHA256）。

规则（ARCHITECTURE.md §7.4）：
1. `sig` 必须等于 `HMAC-SHA256(session_key, JSON({type,payload,ts,nonce}))` 前 32 位 hex；
2. `ts` 与服务器时间偏差不超过 ±30 秒；
3. `nonce` 不在去重队列里（控制帧最近 1000 条、HID 高频帧独立最近 300 条）。

高频帧 `HID_MOUSE_MOVE` / `HID_MOUSE_SCROLL` 按 §8.3 豁免签名计算，
但仍校验 ts 与 nonce，防止签名豁免变成重放豁免。
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import secrets
import threading
import time
from collections import deque

logger = logging.getLogger(__name__)

TIMESTAMP_WINDOW_MS = 30_000
NONCE_QUEUE_SIZE = 1000
HID_NONCE_QUEUE_SIZE = 300
SIGNATURE_HEX_LEN = 32

# 与 ErrorCode RFC（§8.4）一致的失败原因，由 ws_handler 直接放进响应帧。
CODE_AUTH_HMAC_MISMATCH = 1002
CODE_TIMESTAMP_OUT_OF_WINDOW = 3001
CODE_NONCE_REPLAY_DETECTED = 3002

SIGNATURE_EXEMPT_TYPES = frozenset({"HID_MOUSE_MOVE", "HID_MOUSE_SCROLL"})


def compute_hmac(session_key_hex: str, message: str) -> str:
    """完整 64 位 hex 的 HMAC-SHA256。"""
    return hmac.new(
        bytes.fromhex(session_key_hex), message.encode("utf-8"), hashlib.sha256
    ).hexdigest()


def signing_payload(frame_type: str, payload, ts: int, nonce: str) -> str:
    """签名串的规范形式：与客户端 `JSON.stringify({type,payload,ts,nonce})` 对齐。"""
    return json.dumps(
        {"type": frame_type, "payload": payload, "ts": ts, "nonce": nonce},
        separators=(",", ":"),
        ensure_ascii=False,
    )


def compute_signature(session_key_hex: str, frame_type: str, payload, ts: int, nonce: str) -> str:
    return compute_hmac(session_key_hex, signing_payload(frame_type, payload, ts, nonce))[
        :SIGNATURE_HEX_LEN
    ]


def new_challenge() -> str:
    """16 字节随机 challenge。"""
    return secrets.token_hex(16)


def verify_auth_response(session_key_hex: str, challenge: str, hmac_hex: str) -> bool:
    """重连鉴权：客户端回传的 HMAC 是否等于 HMAC(key, challenge)。"""
    if not session_key_hex or not challenge or not hmac_hex:
        return False
    expected = compute_hmac(session_key_hex, challenge)
    return hmac.compare_digest(expected, str(hmac_hex).lower())


class NonceGuard:
    """按连接维护的 nonce 去重队列（控制帧上限 1000，HID 高频帧独立上限 300）。"""

    def __init__(
        self,
        size: int = NONCE_QUEUE_SIZE,
        hid_size: int = HID_NONCE_QUEUE_SIZE,
    ):
        self._seen: deque[str] = deque(maxlen=size)
        self._hid_seen: deque[str] = deque(maxlen=hid_size)
        self._lock = threading.Lock()

    def check_and_add(self, nonce: str | None, *, hid: bool = False) -> bool:
        """True 表示首次出现、可放行；False 表示重放。"""
        if not nonce:
            return False
        queue = self._hid_seen if hid else self._seen
        with self._lock:
            if nonce in queue:
                return False
            queue.append(nonce)
            return True

    def reset(self) -> None:
        with self._lock:
            self._seen.clear()
            self._hid_seen.clear()


def _timestamp_ok(ts) -> bool:
    try:
        value = float(ts)
    except (TypeError, ValueError):
        return False
    return abs(time.time() * 1000 - value) <= TIMESTAMP_WINDOW_MS


def verify_frame(
    frame: dict,
    session_key_hex: str,
    nonce_guard: NonceGuard,
) -> tuple[bool, int | None]:
    """校验一个控制帧。

    返回 `(ok, error_code)`；error_code 为 None 表示通过。
    """
    frame_type = str(frame.get("type") or "")
    payload = frame.get("payload") or {}
    ts = frame.get("ts")
    nonce = frame.get("nonce")

    if not _timestamp_ok(ts):
        return False, CODE_TIMESTAMP_OUT_OF_WINDOW
    is_hid = frame_type in SIGNATURE_EXEMPT_TYPES
    if not nonce_guard.check_and_add(nonce, hid=is_hid):
        return False, CODE_NONCE_REPLAY_DETECTED
    if is_hid:
        return True, None

    sig = str(frame.get("sig") or "").lower()
    if not sig:
        return False, CODE_AUTH_HMAC_MISMATCH
    expected = compute_signature(session_key_hex, frame_type, payload, int(float(ts)), str(nonce))
    if not hmac.compare_digest(expected, sig[:SIGNATURE_HEX_LEN]):
        return False, CODE_AUTH_HMAC_MISMATCH
    return True, None


def verify_pair_signature(
    session_key_hex: str, frame: dict
) -> tuple[bool, int | None]:
    """配对帧签名校验：不消耗 nonce（nonce 队列随连接建立时才启用）。"""
    frame_type = str(frame.get("type") or "")
    payload = frame.get("payload") or {}
    ts = frame.get("ts")
    nonce = frame.get("nonce")
    if not _timestamp_ok(ts):
        return False, CODE_TIMESTAMP_OUT_OF_WINDOW
    sig = str(frame.get("sig") or "").lower()
    if not sig:
        return False, CODE_AUTH_HMAC_MISMATCH
    expected = compute_signature(session_key_hex, frame_type, payload, int(float(ts)), str(nonce))
    if not hmac.compare_digest(expected, sig[:SIGNATURE_HEX_LEN]):
        return False, CODE_AUTH_HMAC_MISMATCH
    return True, None
