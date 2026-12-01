"""从 打包资源 里的原图生成各端打包需要的图标尺寸。

源图（原图不动，只读）：
    服务端 / 编辑器   打包资源\\HanDesk\\ZDSERVER-Square310x310Logo.scale-400.png   (1240x1240)
    客户端            打包资源\\HanDesk-cilent\\512x512透明.png                     (2048x2048，透明)

输出（全部就地覆盖，没有中间目录）：
    打包资源\\HanDesk\\handeck-*.png / handeck.ico          尺寸池
    打包资源\\HanDesk-cilent\\handeck-*.png / .ico / .icns  尺寸池
    server\\assets\\                                        托盘 + PyInstaller 用的内置图标
    server\\editor\\static\\                                 编辑器 favicon / 品牌图标
    HanDeck-client\\src-tauri\\icons\\                       Tauri 桌面打包图标集
    HanDeck-client\\src\\                                   浏览器/WebView favicon
    HanDeck-client\\src-tauri\\gen\\android\\...\\res\\       安卓启动器图标（gen 是生成目录）

用法（在仓库根目录）：
    .venv\\Scripts\\python.exe tools\\make_icons.py
换了新原图就重跑这一条。
"""

from __future__ import annotations

import io
import struct
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
RES = ROOT / "打包资源"

SERVER_DIR = RES / "HanDesk"
CLIENT_DIR = RES / "HanDesk-cilent"

SERVER_SRC = SERVER_DIR / "ZDSERVER-Square310x310Logo.scale-400.png"
CLIENT_SRC = CLIENT_DIR / "512x512透明.png"

SERVER_ASSETS = ROOT / "server" / "assets"
EDITOR_STATIC = ROOT / "server" / "editor" / "static"
CLIENT_TAURI_ICONS = ROOT / "HanDeck-client" / "src-tauri" / "icons"
CLIENT_WEB = ROOT / "HanDeck-client" / "src"
ANDROID_RES = ROOT / "HanDeck-client" / "src-tauri" / "gen" / "android" / "app" / "src" / "main" / "res"

# Windows 托盘 / 资源管理器 / 安装包会挑的几档
SERVER_PNGS = (16, 24, 32, 48, 64, 128, 256, 512)
CLIENT_PNGS = (16, 24, 32, 48, 64, 128, 256, 512, 1024)
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)
ICNS_SIZES = (("icp4", 16), ("icp5", 32), ("ic07", 128), ("ic08", 256), ("ic09", 512), ("ic10", 1024))

# 安卓启动器密度：l(传统方形 / 圆形) 与 adaptive 前景
ANDROID_LAUNCHER = {"mdpi": 48, "hdpi": 72, "xhdpi": 96, "xxhdpi": 144, "xxxhdpi": 192}
ANDROID_FOREGROUND = {"mdpi": 108, "hdpi": 162, "xhdpi": 216, "xxhdpi": 324, "xxxhdpi": 432}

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


def main() -> None:
    build_server(load(SERVER_SRC))
    build_client(load(CLIENT_SRC))
    print(f"生成 {len(written)} 个文件：")
    for path in written:
        print(f"  {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
