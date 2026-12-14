"""mDNS 服务注册（zeroconf）。

替代旧版裸 UDP 5201 广播：手机端用 `scan_mdns()` 主动扫描
`_handeckd._tcp.local.`，解析到 IP + 端口 + 设备名即可发起配对。

service name 只用 ASCII（hostname + 短哈希）保证跨平台兼容，
用户看到的中文设备名放 TXT 记录里。
"""

from __future__ import annotations

import logging
import socket
import threading
import uuid

from zeroconf import ServiceInfo, Zeroconf

from config import store

logger = logging.getLogger(__name__)

SERVICE_TYPE = "_handeckd._tcp.local."
WS_PATH = "/ws"


class MDNSService:
    """一个进程内只应存在一个实例，由 main.py 持有。"""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._zeroconf: Zeroconf | None = None
        self._info: ServiceInfo | None = None
        self._ip: str | None = None
        self._port: int | None = None

    @property
    def running(self) -> bool:
        return self._zeroconf is not None and self._info is not None

    @property
    def service_name(self) -> str:
        return self._info.name if self._info else SERVICE_TYPE

    def _build_info(self, ip: str, port: int) -> ServiceInfo:
        server_name = store.get_server_name()
        hostname = socket.gethostname() or "handeck"
        # service 实例名必须唯一且为 ASCII，冲突时 zeroconf 才能自动改名
        instance = f"{hostname}-{uuid.uuid4().hex[:6]}"
        return ServiceInfo(
            SERVICE_TYPE,
            f"{instance}.{SERVICE_TYPE}",
            addresses=[socket.inet_aton(ip)],
            port=port,
            properties={
                "name": server_name.encode("utf-8"),
                "version": store.SERVER_VERSION,
                "path": WS_PATH,
                # 稳定标识：实例名每次启动都会换，手机只能靠这个认出「还是那台电脑」。
                "id": store.get_server_id(),
            },
            server=f"{hostname}.local.",
        )

    def start(self, ip: str | None = None, port: int | None = None) -> bool:
        with self._lock:
            if self.running:
                return True
            target_ip = ip or store.get_local_ipv4()
            target_port = int(port or store.get_port())
            try:
                zeroconf = Zeroconf()
                info = self._build_info(target_ip, target_port)
                zeroconf.register_service(info, allow_name_change=True)
            except Exception as exc:
                logger.error("mDNS 注册失败: %s", exc)
                try:
                    zeroconf.close()  # type: ignore[possibly-undefined]
                except Exception:
                    pass
                return False

            self._zeroconf = zeroconf
            self._info = info
            self._ip = target_ip
            self._port = target_port
            logger.info("mDNS 已广播 %s → %s:%s", info.name, target_ip, target_port)
            return True

    def stop(self) -> None:
        with self._lock:
            if self._zeroconf is None:
                return
            try:
                if self._info is not None:
                    self._zeroconf.unregister_service(self._info)
            except Exception as exc:
                logger.warning("mDNS 注销失败: %s", exc)
            finally:
                try:
                    self._zeroconf.close()
                except Exception:
                    pass
                self._zeroconf = None
                self._info = None
                logger.info("mDNS 已停止广播")

    def restart(self, ip: str | None = None, port: int | None = None) -> bool:
        """设置页「一键重置服务」：先注销再重新注册（byebye → register）。"""
        with self._lock:
            self.stop()
            return self.start(ip, port)

    def ensure_ip(self, ip: str, port: int) -> bool:
        """IP 或端口变化时重新广播，返回是否发生了重播。"""
        with self._lock:
            if not self.running:
                return self.start(ip, port)
            if self._ip == ip and self._port == port:
                return False
            logger.info("网络地址变化 %s:%s → %s:%s，重播 mDNS", self._ip, self._port, ip, port)
            self.stop()
            self.start(ip, port)
            return True
