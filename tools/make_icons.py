"""从 打包资源 里的原图生成各端打包需要的图标尺寸。

源图（原图不动，只读）：
    服务端 / 编辑器   打包资源\\HanDesk-ico\\1024x1024.png                     (1024x1024，透明)
    客户端            打包资源\\HanDesk-cilent\\512x512透明.png                     (2048x2048，透明)
    社区站            打包资源\\HanDesk-community\\2k.png                    (2048x2048，透明)

输出（全部就地覆盖，没有中间目录）：
    打包资源\\HanDesk-ico\\handeck-*.png / handeck.ico          尺寸池
    打包资源\\HanDesk-cilent-ico\\handeck-*.png / .ico / .icns  尺寸池
    server\\assets\\                                        托盘 + PyInstaller 用的内置图标
    server\\editor\\static\\                                 编辑器 favicon / 品牌图标
    HanDeck-client\\src-tauri\\icons\\                       Tauri 桌面打包图标集
    HanDeck-client\\src\\                                   浏览器/WebView favicon
    HanDeck-client\\src-tauri\\gen\\android\\...\\res\\       安卓启动器图标（gen 是生成目录）
    handeck-commands-hub\\assets\\                          社区站 favicon / 品牌图标

用法（在仓库根目录）：
    .venv\\Scripts\\python.exe tools\\make_icons.py            # 全都生成
    .venv\\Scripts\\python.exe tools\\make_icons.py server     # 只生成服务端 / 编辑器
    .venv\\Scripts\\python.exe tools\\make_icons.py client     # 只生成客户端
    .venv\\Scripts\\python.exe tools\\make_icons.py community  # 只生成社区站图标
换了新原图就重跑对应那一条。
"""

from __future__ import annotations

import io
import struct
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
RES = ROOT / "打包资源"

SERVER_DIR = RES / "HanDesk-ico"
CLIENT_DIR = RES / "HanDesk-cilent-ico"

SERVER_SRC = RES / "HanDesk-ico" / "1024x1024.png"
CLIENT_SRC = CLIENT_DIR / "512x512透明.png"
COMMUNITY_SRC = RES / "HanDesk-community" / "2k.png"

SERVER_ASSETS = ROOT / "server" / "assets"
EDITOR_STATIC = ROOT / "server" / "editor" / "static"
CLIENT_TAURI_ICONS = ROOT / "HanDeck-client" / "src-tauri" / "icons"
CLIENT_WEB = ROOT / "HanDeck-client" / "src"
ANDROID_RES = ROOT / "HanDeck-client" / "src-tauri" / "gen" / "android" / "app" / "src" / "main" / "res"
HUB_ASSETS = ROOT / "handeck-commands-hub" / "assets"

# Windows 托盘 / 资源管理器 / 安装包会挑的几档
SERVER_PNGS = (16, 24, 32, 48, 64, 128, 256, 512)
CLIENT_PNGS = (16, 24, 32, 48, 64, 128, 256, 512, 1024)
# 社区站：浏览器标签 32/64、Windows 快捷方式 48、顶栏 2 倍图 128、分享预览 256、PWA 512
COMMUNITY_PNGS = (32, 48, 64, 128, 256, 512)
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)
ICNS_SIZES = (("icp4", 16), ("icp5", 32), ("ic07", 128), ("ic08", 256), ("ic09", 512), ("ic10", 1024))

# 安卓启动器密度：l(传统方形 / 圆形) 与 adaptive 前景
ANDROID_LAUNCHER = {"mdpi": 48, "hdpi": 72, "xhdpi": 96, "xxhdpi": 144, "xxxhdpi": 192}
ANDROID_FOREGROUND = {"mdpi": 108, "hdpi": 162, "xhdpi": 216, "xxhdpi": 324, "xxxhdpi": 432}

# 微软商店磁贴：build-msix.ps1 会把 打包资源\HanDesk-ico 下的 png 全量拷进包，
# 这些文件由商店后台按固定命名生成，这里只按原尺寸重绘内容，文件名一律不动。
MSIX_TILE_PATTERNS = ("ZDSERVER-*.png", "StoreLogo*.png")

written: list[Path] = []


# --------------------------------------------------------------------------- #
# 基础工具
# --------------------------------------------------------------------------- #


def load(src: Path) -> Image.Image:
    if not src.is_file():
        raise SystemExit(f"找不到原图：{src}")
    return Image.open(src).convert("RGBA")


def scaled(art: Image.Image, size: int) -> Image.Image:
    return art.resize((size, size), Image.LANCZOS)


def png(art: Image.Image, path: Path, size: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    scaled(art, size).save(path, format="PNG", optimize=True)
    written.append(path)


def ico(art: Image.Image, path: Path, sizes=ICO_SIZES) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    base = scaled(art, max(sizes))
    base.save(path, format="ICO", sizes=[(s, s) for s in sizes])
    written.append(path)


def icns(art: Image.Image, path: Path) -> None:
    """手写 ICNS 容器：只放 PNG 类型的记录，macOS 10.7+ 全认。"""
    chunks = []
    for kind, size in ICNS_SIZES:
        buf = io.BytesIO()
        scaled(art, size).save(buf, format="PNG")
        data = buf.getvalue()
        chunks.append(kind.encode("ascii") + struct.pack(">I", len(data) + 8) + data)
    body = b"".join(chunks)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"icns" + struct.pack(">I", len(body) + 8) + body)
    written.append(path)


def round_mask(im: Image.Image) -> Image.Image:
    size = im.size[0]
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
    out = im.copy()
    out.putalpha(mask)
    return out


def adaptive_foreground(art: Image.Image, size: int) -> Image.Image:
    """自适应图标前景：画布全透明，图形收在安全区（内 84%）里。"""
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    inner = max(1, int(size * 0.84))
    offset = (size - inner) // 2
    canvas.paste(scaled(art, inner), (offset, offset))
    return canvas


def fitted(art: Image.Image, width: int, height: int) -> Image.Image:
    """保持比例缩放并居中放进目标画布。

    商店磁贴有 310×150 这种宽扁规格，直接 resize 会把图形拉变形。
    """
    ratio = min(width / art.width, height / art.height)
    resized = art.resize(
        (max(1, int(art.width * ratio)), max(1, int(art.height * ratio))),
        Image.LANCZOS,
    )
    canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    canvas.alpha_composite(
        resized,
        ((width - resized.width) // 2, (height - resized.height) // 2),
    )
    return canvas


def build_msix(art: Image.Image) -> None:
    """按现有文件名与尺寸重绘微软商店磁贴。

    这些文件是商店后台按固定命名产出的，不能改名也不能漏，所以读原尺寸、
    原地覆盖，尺寸和命名都保持原样。
    """
    for pattern in MSIX_TILE_PATTERNS:
        for path in sorted(SERVER_DIR.glob(pattern)):
            with Image.open(path) as existing:
                width, height = existing.size
            fitted(art, width, height).save(path, format="PNG", optimize=True)
            written.append(path)


# --------------------------------------------------------------------------- #
# 1. 服务端 / 编辑器：打包资源\HanDesk
# --------------------------------------------------------------------------- #


def build_server(art: Image.Image) -> None:
    # 尺寸池，就放在原图旁边
    for size in SERVER_PNGS:
        png(art, SERVER_DIR / f"handeck-{size}.png", size)
    ico(art, SERVER_DIR / "handeck.ico")

    # 生产目录：托盘 / exe 图标 / 未来的安装包
    for size in SERVER_PNGS:
        png(art, SERVER_ASSETS / f"handeck-{size}.png", size)
    ico(art, SERVER_ASSETS / "handeck.ico")

    # 编辑器：favicon + 顶栏品牌图标
    ico(art, EDITOR_STATIC / "favicon.ico", (16, 32, 48))
    png(art, EDITOR_STATIC / "favicon-16.png", 16)
    png(art, EDITOR_STATIC / "favicon-32.png", 32)
    png(art, EDITOR_STATIC / "apple-touch-icon.png", 180)
    png(art, EDITOR_STATIC / "icon-192.png", 192)
    png(art, EDITOR_STATIC / "icon-512.png", 512)
    png(art, EDITOR_STATIC / "brand-mark.png", 84)  # 顶栏 42px，2 倍图

    # 微软商店磁贴：MSIX 打包会把 打包资源\HanDesk-ico 下的 png 全量拷进包。
    build_msix(art)


# --------------------------------------------------------------------------- #
# 2. 客户端：打包资源\HanDesk-cilent
# --------------------------------------------------------------------------- #


def build_client(art: Image.Image) -> None:
    for size in CLIENT_PNGS:
        png(art, CLIENT_DIR / f"handeck-{size}.png", size)
    ico(art, CLIENT_DIR / "handeck.ico")
    icns(art, CLIENT_DIR / "handeck.icns")

    # Tauri 桌面打包图标集（Windows exe / 安装包 / macOS / Store 磁贴）
    png(art, CLIENT_TAURI_ICONS / "icon.png", 512)
    png(art, CLIENT_TAURI_ICONS / "32x32.png", 32)
    png(art, CLIENT_TAURI_ICONS / "128x128.png", 128)
    png(art, CLIENT_TAURI_ICONS / "128x128@2x.png", 256)
    ico(art, CLIENT_TAURI_ICONS / "icon.ico")
    icns(art, CLIENT_TAURI_ICONS / "icon.icns")
    png(art, CLIENT_TAURI_ICONS / "StoreLogo.png", 50)
    for size in (30, 44, 71, 89, 107, 142, 150, 284, 310):
        png(art, CLIENT_TAURI_ICONS / f"Square{size}x{size}Logo.png", size)

    # 浏览器 / WebView 里的 favicon
    ico(art, CLIENT_WEB / "favicon.ico", (16, 32, 48))
    png(art, CLIENT_WEB / "favicon-32.png", 32)
    png(art, CLIENT_WEB / "apple-touch-icon.png", 180)
    png(art, CLIENT_WEB / "icon-192.png", 192)
    png(art, CLIENT_WEB / "icon-512.png", 512)

    # 安卓启动器（gen 目录由 Tauri 生成，这里只覆盖图标本身）
    if ANDROID_RES.is_dir():
        for density, size in ANDROID_LAUNCHER.items():
            folder = ANDROID_RES / f"mipmap-{density}"
            if not folder.is_dir():
                continue
            png(art, folder / "ic_launcher.png", size)
            png(round_mask(art), folder / "ic_launcher_round.png", size)
        for density, size in ANDROID_FOREGROUND.items():
            folder = ANDROID_RES / f"mipmap-{density}"
            if not folder.is_dir():
                continue
            path = folder / "ic_launcher_foreground.png"
            path.parent.mkdir(parents=True, exist_ok=True)
            adaptive_foreground(art, size).save(path, format="PNG", optimize=True)
            written.append(path)


# --------------------------------------------------------------------------- #
# 3. 社区站：打包资源\HanDesk-community
# --------------------------------------------------------------------------- #


def build_community(art: Image.Image) -> None:
    """社区站是纯静态的，assets 目录原样发到 GitHub Pages，文件名跟着 index.html 走。"""
    for size in COMMUNITY_PNGS:
        png(art, HUB_ASSETS / f"handeck-icon-{size}.png", size)
    ico(art, HUB_ASSETS / "favicon.ico", (16, 32, 48))
    png(art, HUB_ASSETS / "apple-touch-icon.png", 180)
    png(art, HUB_ASSETS / "brand-mark.png", 72)  # 顶栏 36px，2 倍图


# --------------------------------------------------------------------------- #


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    target = args[0].lower() if args else "all"
    if target not in ("all", "server", "client", "community"):
        raise SystemExit("用法：make_icons.py [all|server|client|community]")

    if target in ("all", "server"):
        build_server(load(SERVER_SRC))
    if target in ("all", "client"):
        build_client(load(CLIENT_SRC))
    if target in ("all", "community"):
        build_community(load(COMMUNITY_SRC))

    print(f"生成 {len(written)} 个文件：")
    for path in written:
        print(f"  {path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
