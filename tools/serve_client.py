"""开发期客户端静态服务：改了前端刷新就能看到。

`python -m http.server` 不带缓存头，Chrome 会按 Last-Modified 做启发式缓存，
改完 CSS / JS 刷新拿到的还是旧文件（2026-12-03 颜色组件就这么踩过）。
这里统一发 no-store，并给 index.html 里的 css / js 引用补上文件修改时间，
两层都堵住：浏览器不缓存，缓存了也换 URL。

用法：python tools/serve_client.py 8123 HanDeck-client/src
"""

from __future__ import annotations

import os
import re
import sys
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

_ASSET_RE = re.compile(r'(href|src)="((?:css|js)/[^"?#]+)"')


class CachedNothingHandler(SimpleHTTPRequestHandler):
    """每次都给最新文件：no-store + 资源引用带版本号。"""

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_GET(self) -> None:  # noqa: N802 - 基类方法名就是驼峰
        path = self.translate_path(self.path)
        if os.path.isdir(path):
            path = os.path.join(path, "index.html")
        if os.path.isfile(path) and os.path.basename(path) == "index.html":
            self._send_index(path)
            return
        super().do_GET()

    def _send_index(self, path: str) -> None:
        try:
            html = Path(path).read_text(encoding="utf-8")
        except OSError:
            self.send_error(404, "index.html not readable")
            return

        root = Path(self.directory)

        def stamp(match: re.Match[str]) -> str:
            rel = match.group(2)
            try:
                version = int((root / rel).stat().st_mtime)
            except OSError:
                version = 0
            return f'{match.group(1)}="{rel}?v={version}"'

        data = _ASSET_RE.sub(stamp, html).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def main() -> int:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8123
    root = sys.argv[2] if len(sys.argv) > 2 else "HanDeck-client/src"
    if not os.path.isdir(root):
        print(f"目录不存在：{root}", file=sys.stderr)
        return 1
    handler = partial(CachedNothingHandler, directory=root)
    with ThreadingHTTPServer(("127.0.0.1", port), handler) as server:
        print(f"HanDeck 客户端静态服务 http://127.0.0.1:{port}/  （{root}）", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
