#!/usr/bin/env bash
# HanDeck Linux x86_64 打包脚本（Nuitka standalone → portable tar.gz / 可选 RPM / DEB）。
# 不执行 sudo、不自动安装系统包；缺少构建工具时明确退出对应目标。
set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd -- "$SCRIPT_DIR/.." && pwd)"
SERVER_DIR="$ROOT/server"
STORE_PY="$SERVER_DIR/config/store.py"
VENV_DIR="$ROOT/.venv"
VENV_PY="$VENV_DIR/bin/python"
DIST_ROOT="$SCRIPT_DIR/dist"
LINUX_BUILD_ROOT="$DIST_ROOT/linux-build"
NUITKA_OUT="$LINUX_BUILD_ROOT/nuitka"
STAGE_ROOT="$DIST_ROOT/linux-x64"
STAGE_DIR="$STAGE_ROOT/HanDeck"
PACKAGES_DIR="$DIST_ROOT/packages"

DO_CLEAN=0
VERSION_ARG=""
SKIP_DEPS=0
NO_PORTABLE=0
BUILD_RPM=0
BUILD_DEB=0

info() { printf '\n[INFO] %s\n' "$*"; }
ok()   { printf '[OK]   %s\n' "$*"; }
warn() { printf '[WARN] %s\n' "$*" >&2; }
die()  { printf '[ERROR] %s\n' "$*" >&2; exit 1; }
trap 'printf "[ERROR] 构建在第 %s 行失败\n" "$LINENO" >&2' ERR

usage() {
    cat <<'USAGE'
用法: 打包资源/linux-build.sh [选项]

  --clean            清理 Linux 构建目录与 Linux 产物（不碰 Windows 产物），然后继续构建
  --version <ver>    写回 server/config/store.py 的 SERVER_VERSION 后构建
  --rpm              额外生成 RPM 包（要求本机已有 rpmbuild）
  --deb              额外生成 DEB 包（要求本机已有 dpkg-deb）
  --no-portable      不生成 portable .tar.gz（仍生成展开目录）
  --skip-deps        跳过 uv 依赖同步与 Nuitka 安装
  -h, --help         显示本帮助
USAGE
}

while (($#)); do
    case "$1" in
        --clean)
            DO_CLEAN=1
            shift
            ;;
        --version)
            (($# >= 2)) || die "--version 需要一个版本号"
            VERSION_ARG="$2"
            shift 2
            ;;
        --rpm)
            BUILD_RPM=1
            shift
            ;;
        --deb)
            BUILD_DEB=1
            shift
            ;;
        --no-portable)
            NO_PORTABLE=1
            shift
            ;;
        --skip-deps)
            SKIP_DEPS=1
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            usage >&2
            die "未知参数：$1"
            ;;
    esac
done

[[ "$(uname -s)" == "Linux" ]] || die "linux-build.sh 只能在 Linux 上运行"
[[ "$(uname -m)" == "x86_64" ]] || die "首版仅支持 Linux x86_64，当前架构：$(uname -m)"

if ((DO_CLEAN)); then
    info "清理 Linux 构建目录与 Linux 产物（保留 Windows 产物）"
    rm -rf -- "$LINUX_BUILD_ROOT" "$STAGE_ROOT"
    if [[ -d "$PACKAGES_DIR" ]]; then
        shopt -s nullglob
        linux_packages=(
            "$PACKAGES_DIR"/HanDeck-*-linux-x64-portable.tar.gz
            "$PACKAGES_DIR"/HanDeck-*-linux-x64.rpm
            "$PACKAGES_DIR"/HanDeck-*-linux-x64.deb
        )
        if ((${#linux_packages[@]})); then
            rm -f -- "${linux_packages[@]}"
        fi
        shopt -u nullglob
    fi
fi

[[ -x "$VENV_PY" ]] || die "找不到仓库虚拟环境 $VENV_PY。请先运行：uv venv --python 3.12 .venv"
export PATH="$VENV_DIR/bin:$PATH"
export PYTHONUTF8=1

if [[ -n "$VERSION_ARG" ]]; then
    [[ "$VERSION_ARG" =~ ^[0-9]+(\.[0-9]+)*$ ]] || die "--version 只接受点分数字版本号（例如 3.0.8）"
    "$VENV_PY" - "$STORE_PY" "$VERSION_ARG" <<'PY'
from pathlib import Path
import re
import sys

path = Path(sys.argv[1])
version = sys.argv[2]
text = path.read_text(encoding="utf-8")
updated, count = re.subn(
    r'(?m)^SERVER_VERSION = "[^"]*"$',
    f'SERVER_VERSION = "{version}"',
    text,
    count=1,
)
if count != 1:
    raise SystemExit("没有在 store.py 找到唯一的 SERVER_VERSION")
path.write_text(updated, encoding="utf-8")
PY
    ok "已写回 SERVER_VERSION=$VERSION_ARG"
fi

VERSION="$("$VENV_PY" - "$STORE_PY" <<'PY'
from pathlib import Path
import re
import sys
text = Path(sys.argv[1]).read_text(encoding="utf-8")
match = re.search(r'(?m)^SERVER_VERSION = "([^"]+)"$', text)
if not match:
    raise SystemExit("读不到 SERVER_VERSION")
print(match.group(1))
PY
)"
[[ "$VERSION" =~ ^[0-9]+(\.[0-9]+)*$ ]] || die "SERVER_VERSION 不是点分数字：$VERSION"

if ((SKIP_DEPS == 0)); then
    command -v uv >/dev/null 2>&1 || die "缺少 uv，无法同步 Python 依赖"
    info "同步 Python 依赖（uv）"
    uv pip install --python "$VENV_PY" -r "$SERVER_DIR/requirements.txt"
    uv pip install --python "$VENV_PY" nuitka ordered-set zstandard
else
    info "跳过 Python 依赖同步"
fi

command -v patchelf >/dev/null 2>&1 || die \
    "缺少 patchelf。请先自行安装（例如：uv pip install --python .venv/bin/python patchelf，或使用发行版包管理器）；脚本不会自动安装工具。"
"$VENV_PY" -m nuitka --version >/dev/null 2>&1 || die "当前 .venv 里没有可用的 Nuitka 模块"

if ((BUILD_RPM)); then
    command -v rpmbuild >/dev/null 2>&1 || {
        printf '%s\n' \
            '缺少 rpmbuild，无法生成 --rpm。脚本不会自动安装系统包。可复制命令示例：' \
            '  Fedora/RHEL: sudo dnf install rpm-build' \
            '  Debian/Ubuntu: sudo apt-get install rpm' >&2
        exit 1
    }
fi
if ((BUILD_DEB)); then
    command -v dpkg-deb >/dev/null 2>&1 || {
        printf '%s\n' \
            '缺少 dpkg-deb，无法生成 --deb。脚本不会自动安装系统包。可复制命令示例：' \
            '  Debian/Ubuntu: sudo apt-get install dpkg-dev' \
            '  Fedora/RHEL: sudo dnf install dpkg' >&2
        exit 1
    }
fi

mkdir -p "$NUITKA_OUT" "$PACKAGES_DIR" "$STAGE_ROOT"
info "Nuitka standalone 编译 HanDeck $VERSION（Linux x86_64）"
(
    cd "$SERVER_DIR"
    "$VENV_PY" -m nuitka \
        --standalone \
        --assume-yes-for-downloads \
        --remove-output \
        --output-dir="$NUITKA_OUT" \
        --output-filename=HanDeck \
        --include-data-dir=assets=assets \
        --include-data-dir=editor/static=editor/static \
        --include-module=wx.adv \
        --include-module=uvicorn.logging \
        --include-module=uvicorn.loops.asyncio \
        --include-module=uvicorn.loops.auto \
        --include-module=uvicorn.loops.uvloop \
        --include-module=uvicorn.protocols.http.auto \
        --include-module=uvicorn.protocols.http.h11_impl \
        --include-module=uvicorn.protocols.http.httptools_impl \
        --include-module=uvicorn.protocols.websockets.auto \
        --include-module=uvicorn.protocols.websockets.websockets_sansio_impl \
        --include-module=uvicorn.lifespan.on \
        --include-module=pynput.keyboard._xorg \
        --include-module=pynput.mouse._xorg \
        --include-module=watchdog.observers.inotify \
        --nofollow-import-to=winsdk \
        --nofollow-import-to=pycaw \
        --nofollow-import-to=comtypes \
        --nofollow-import-to=pythoncom \
        --nofollow-import-to=pywintypes \
        --nofollow-import-to=plyer \
        --nofollow-import-to=plyer.platforms.win \
        --nofollow-import-to=pynput.keyboard._win32 \
        --nofollow-import-to=pynput.mouse._win32 \
        --nofollow-import-to=pynput.keyboard._uinput \
        --nofollow-import-to=pynput._util.uinput \
        --nofollow-import-to=winreg \
        --nofollow-import-to=msvcrt \
        --nofollow-import-to=ctypes.wintypes \
        --nofollow-import-to=msix_store \
        --nofollow-import-to=screen_brightness_control \
        --nofollow-import-to=evdev \
        --nofollow-import-to=watchdog.observers.fsevents \
        --nofollow-import-to=watchdog.observers.kqueue \
        --nofollow-import-to=watchdog.observers.read_directory_changes \
        --nofollow-import-to=tkinter \
        --nofollow-import-to=matplotlib \
        --nofollow-import-to=pandas \
        --nofollow-import-to=scipy \
        --nofollow-import-to=IPython \
        --nofollow-import-to=pytest \
        --nofollow-import-to=numpy \
        --nofollow-import-to=yaml \
        --nofollow-import-to=uvicorn.supervisors.watchfilesreload \
        --python-flag=no_docstrings,no_asserts \
        --noinclude-pytest-mode=nofollow \
        --noinclude-unittest-mode=nofollow \
        --noinclude-IPython-mode=nofollow \
        main.py
)

mapfile -t built_dists < <(
    find "$NUITKA_OUT" -mindepth 1 -maxdepth 1 -type d -name '*.dist' \
        -printf '%T@ %p\n' | sort -nr | cut -d' ' -f2-
)
((${#built_dists[@]} > 0)) || die "Nuitka 没有产出 .dist 目录"
BUILT_DIST="${built_dists[0]}"
[[ -f "$BUILT_DIST/HanDeck" ]] || die "Nuitka 产物缺少可执行文件：$BUILT_DIST/HanDeck"

info "整理统一展开目录：$STAGE_DIR"
rm -rf -- "$STAGE_DIR"
mkdir -p "$STAGE_DIR"
cp -a "$BUILT_DIST/." "$STAGE_DIR/"
rm -rf -- "$BUILT_DIST"
if [[ -f "$ROOT/README.md" ]]; then
    cp -a "$ROOT/README.md" "$STAGE_DIR/README.md"
fi

[[ -x "$STAGE_DIR/HanDeck" ]] || die "整理后缺少可执行文件 $STAGE_DIR/HanDeck"
[[ -f "$STAGE_DIR/assets/handeck-512.png" ]] || die "standalone 目录缺少 assets/handeck-512.png"
[[ -f "$STAGE_DIR/editor/static/index.html" ]] || die "standalone 目录缺少 editor/static/index.html"
ok "展开目录就绪"

check_path_file() {
    local label="$1"
    local list_file="$2"
    local bad=""
    bad="$(grep -Ein '(^|/)(winsdk|pycaw|comtypes|pythoncom|pywintypes|winreg|msvcrt|msix_store|screen_brightness_control)([._/-]|$)|(^|/)plyer([._/-]|$)|_win32([._/-]|$)' "$list_file" || true)"
    if [[ -n "$bad" ]]; then
        printf '%s\n' "$bad" >&2
        die "$label 反向检查发现 Windows 专属模块或后端"
    fi
    bad="$(grep -Ei '\.(exe|dll|pyd)$' "$list_file" || true)"
    if [[ -n "$bad" ]]; then
        printf '%s\n' "$bad" >&2
        die "$label 反向检查发现 Windows 二进制后缀"
    fi
    bad="$(grep -E '^/|(^|/)\.\.(/|$)' "$list_file" || true)"
    if [[ -n "$bad" ]]; then
        printf '%s\n' "$bad" >&2
        die "$label 反向检查发现绝对路径或越界路径"
    fi
}

PATH_LIST="$LINUX_BUILD_ROOT/stage-paths.txt"
find "$STAGE_DIR" -mindepth 1 -printf '%P\n' > "$PATH_LIST"
check_path_file "Linux 展开目录" "$PATH_LIST"
ok "Linux 展开目录反向检查通过"

# 安装布局与 hicolor 图标补齐（生成物只在 dist 下，不写回 server/assets）。
INSTALL_ROOT="$LINUX_BUILD_ROOT/install-root"
info "生成安装布局：$INSTALL_ROOT"
rm -rf -- "$INSTALL_ROOT"
mkdir -p "$INSTALL_ROOT/opt/HanDeck"
mkdir -p "$INSTALL_ROOT/usr/bin"
mkdir -p "$INSTALL_ROOT/usr/share/applications"
mkdir -p "$INSTALL_ROOT/usr/share/metainfo"
mkdir -p "$INSTALL_ROOT/usr/share/icons/hicolor"
cp -a "$STAGE_DIR/." "$INSTALL_ROOT/opt/HanDeck/"

printf '%s\n' '#!/bin/sh' 'exec /opt/HanDeck/HanDeck "$@"' \
    > "$INSTALL_ROOT/usr/bin/handeck"
chmod 0755 "$INSTALL_ROOT/usr/bin/handeck"
install -m 0644 "$SCRIPT_DIR/linux/handeck.desktop" \
    "$INSTALL_ROOT/usr/share/applications/handeck.desktop"

BUILD_DATE="$(date -u +%F)"
"$VENV_PY" - "$SCRIPT_DIR/linux/handeck.metainfo.xml" \
    "$INSTALL_ROOT/usr/share/metainfo/handeck.metainfo.xml" \
    "$VERSION" "$BUILD_DATE" <<'PY'
from pathlib import Path
import sys
src, dst, version, build_date = sys.argv[1:5]
text = Path(src).read_text(encoding="utf-8")
text = text.replace("@VERSION@", version).replace("@DATE@", build_date)
Path(dst).write_text(text, encoding="utf-8")
PY

"$VENV_PY" - "$SERVER_DIR/assets" "$INSTALL_ROOT/usr/share/icons/hicolor" <<'PY'
from pathlib import Path
import shutil
import sys

from PIL import Image

assets = Path(sys.argv[1])
target = Path(sys.argv[2])
sizes = (16, 22, 24, 32, 36, 48, 64, 72, 96, 128, 192, 256, 512)
source_large = assets / "handeck-512.png"
if not source_large.is_file():
    raise SystemExit(f"缺少图标源文件：{source_large}")
with Image.open(source_large) as base_image:
    for size in sizes:
        destination = target / f"{size}x{size}" / "apps" / "HanDeck.png"
        destination.parent.mkdir(parents=True, exist_ok=True)
        source = assets / f"handeck-{size}.png"
        if source.is_file():
            shutil.copyfile(source, destination)
        else:
            resized = base_image.convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
            resized.save(destination, format="PNG")
PY

if command -v desktop-file-validate >/dev/null 2>&1; then
    desktop-file-validate "$INSTALL_ROOT/usr/share/applications/handeck.desktop"
fi
"$VENV_PY" - "$INSTALL_ROOT/usr/share/metainfo/handeck.metainfo.xml" "$VERSION" <<'PY'
import sys
import xml.etree.ElementTree as ET
path, version = sys.argv[1:3]
root = ET.parse(path).getroot()
if root.tag != "component":
    raise SystemExit("metainfo 根节点不是 component")
if root.findtext("id") != "io.github.lanzeweie.HanDeck":
    raise SystemExit("metainfo id 不对")
if root.findtext("metadata_license") != "CC0-1.0":
    raise SystemExit("metainfo metadata_license 不对")
if root.findtext("project_license") != "LicenseRef-proprietary":
    raise SystemExit("metainfo project_license 不对")
release = root.find("./releases/release")
if release is None or release.attrib.get("version") != version:
    raise SystemExit("metainfo release 版本没有注入")
PY
if command -v appstreamcli >/dev/null 2>&1; then
    appstreamcli validate --no-net "$INSTALL_ROOT/usr/share/metainfo/handeck.metainfo.xml" \
        || warn "appstreamcli 未完全通过（不阻塞打包，请按输出补元数据）"
fi

INSTALL_PATHS="$LINUX_BUILD_ROOT/install-paths.txt"
find "$INSTALL_ROOT" -mindepth 1 -printf '%P\n' > "$INSTALL_PATHS"
check_path_file "Linux 安装布局" "$INSTALL_PATHS"
ok "安装布局与桌面元数据就绪"

# GLIBC 符号版本记录：只报告构建产物事实，不猜最低发行版。
GLIBC_VERSIONS="$LINUX_BUILD_ROOT/glibc-version-list.txt"
GLIBC_REPORT="$STAGE_ROOT/GLIBC-max.txt"
: > "$GLIBC_VERSIONS"
if command -v readelf >/dev/null 2>&1; then
    while IFS= read -r -d '' elf; do
        readelf --version-info "$elf" 2>/dev/null \
            | grep -oE 'GLIBC_[0-9]+(\.[0-9]+)*' \
            | sed 's/^GLIBC_//' >> "$GLIBC_VERSIONS" || true
    done < <(find "$STAGE_DIR" -type f \( -name '*.so' -o -name '*.so.*' -o -perm -0100 \) -print0)
elif command -v objdump >/dev/null 2>&1; then
    while IFS= read -r -d '' elf; do
        objdump -T "$elf" 2>/dev/null \
            | grep -oE 'GLIBC_[0-9]+(\.[0-9]+)*' \
            | sed 's/^GLIBC_//' >> "$GLIBC_VERSIONS" || true
    done < <(find "$STAGE_DIR" -type f \( -name '*.so' -o -name '*.so.*' -o -perm -0100 \) -print0)
else
    warn "系统没有 readelf / objdump，跳过 GLIBC 符号版本记录"
fi
if [[ -s "$GLIBC_VERSIONS" ]]; then
    LC_ALL=C sort -Vu "$GLIBC_VERSIONS" -o "$GLIBC_VERSIONS"
    HIGHEST_GLIBC="$(tail -n 1 "$GLIBC_VERSIONS")"
    {
        printf 'Highest GLIBC symbol version: GLIBC_%s\n' "$HIGHEST_GLIBC"
        printf 'All referenced GLIBC symbol versions:\n'
        sed 's/^/  GLIBC_/' "$GLIBC_VERSIONS"
    } > "$GLIBC_REPORT"
    ok "最高 GLIBC 符号版本：GLIBC_$HIGHEST_GLIBC（记录：$GLIBC_REPORT）"
else
    warn "没有从产物中读到 GLIBC 符号版本"
fi

PORTABLE_OUT="$PACKAGES_DIR/HanDeck-${VERSION}-linux-x64-portable.tar.gz"
if ((NO_PORTABLE)); then
    info "按 --no-portable 跳过 portable tar.gz"
else
    info "生成 portable tar.gz"
    tar --owner=0 --group=0 --numeric-owner -czf "$PORTABLE_OUT" -C "$STAGE_ROOT" HanDeck
    TAR_PATHS="$LINUX_BUILD_ROOT/portable-paths.txt"
    tar -tzf "$PORTABLE_OUT" > "$TAR_PATHS"
    check_path_file "portable tar.gz" "$TAR_PATHS"
    ok "portable：$PORTABLE_OUT"
fi

build_rpm() {
    local rpm_root="$LINUX_BUILD_ROOT/rpmbuild"
    local spec_dir="$rpm_root/SPECS"
    local spec_file="$spec_dir/handeck.spec"
    local rpm_out="$PACKAGES_DIR/HanDeck-${VERSION}-linux-x64.rpm"
    info "生成 RPM"
    rm -rf -- "$rpm_root"
    mkdir -p "$spec_dir" "$rpm_root/BUILD" "$rpm_root/RPMS" \
        "$rpm_root/SOURCES" "$rpm_root/SRPMS" "$rpm_root/tmp"

    "$VENV_PY" - "$spec_file" "$VERSION" "$INSTALL_ROOT" <<'PY'
from pathlib import Path
import sys

spec_path, version, install_root = sys.argv[1:4]
spec = f"""%global debug_package %{{nil}}
%global __os_install_post %{{nil}}

Name: handeck
Version: {version}
Release: 1
Summary: HanDeck LAN remote control server
License: LicenseRef-proprietary
URL: https://github.com/lanzeweie/HanDesk
BuildArch: x86_64
AutoReqProv: no

%description
HanDeck is a LAN remote-control server for the HanDeck phone client.
Optional system tools are detected at runtime.

%prep

%build

%install
rm -rf %{{buildroot}}
mkdir -p %{{buildroot}}
cp -a "{install_root}/." %{{buildroot}}/

%files
%defattr(-,root,root,-)
/opt/HanDeck
/usr/bin/handeck
/usr/share/applications/handeck.desktop
/usr/share/metainfo/handeck.metainfo.xml
/usr/share/icons/hicolor
"""
Path(spec_path).write_text(spec, encoding="utf-8")
PY

    rpmbuild -bb \
        --define "_topdir $rpm_root" \
        --define "_tmppath $rpm_root/tmp" \
        "$spec_file"
    local built_rpm="$rpm_root/RPMS/x86_64/handeck-${VERSION}-1.x86_64.rpm"
    [[ -f "$built_rpm" ]] || die "rpmbuild 没有产出预期文件：$built_rpm"
    cp -f -- "$built_rpm" "$rpm_out"

    local rpm_paths="$LINUX_BUILD_ROOT/rpm-paths.txt"
    if command -v rpm2cpio >/dev/null 2>&1 && command -v cpio >/dev/null 2>&1; then
        rpm2cpio "$rpm_out" | cpio -it --quiet > "$rpm_paths"
    elif command -v rpm >/dev/null 2>&1; then
        rpm -qpl "$rpm_out" > "$rpm_paths"
    else
        die "无法列出 RPM 内容（缺少 rpm2cpio/cpio 或 rpm）"
    fi
    check_path_file "RPM" "$rpm_paths"

    if command -v rpm >/dev/null 2>&1; then
        local req_file="$LINUX_BUILD_ROOT/rpm-requires.txt"
        rpm -qp --requires "$rpm_out" > "$req_file" 2>/dev/null || true
        if grep -Eiq '(patchelf|rpmbuild|dpkg-deb|nuitka|winsdk|pycaw|comtypes|pythoncom|pywintypes|winreg|msvcrt)' "$req_file"; then
            cat "$req_file" >&2
            die "RPM 元数据误把构建工具或 Windows 模块写进了 Requires"
        fi
    fi
    ok "RPM：$rpm_out"
}

build_deb() {
    local deb_root="$LINUX_BUILD_ROOT/deb-root"
    local deb_out="$PACKAGES_DIR/HanDeck-${VERSION}-linux-x64.deb"
    info "生成 DEB"
    rm -rf -- "$deb_root"
    mkdir -p "$deb_root"
    cp -a "$INSTALL_ROOT/." "$deb_root/"
    mkdir -p "$deb_root/DEBIAN"

    local installed_size
    installed_size="$(du -sk "$deb_root" | awk '{print $1}')"
    cat > "$deb_root/DEBIAN/control" <<DEBCONTROL
Package: handeck
Version: ${VERSION}
Section: utils
Priority: optional
Architecture: amd64
Maintainer: 涵涵大王 <lanzeweie@foxmail.com>
Installed-Size: ${installed_size}
Homepage: https://github.com/lanzeweie/HanDesk
Description: HanDeck LAN remote control server
 HanDeck lets a phone on the same LAN control the computer.
 Optional system tools are detected at runtime.
DEBCONTROL
    (
        cd "$deb_root"
        find opt usr -type f -print0 | LC_ALL=C sort -z | xargs -0 md5sum > DEBIAN/md5sums
    )

    dpkg-deb --root-owner-group -Zxz --build "$deb_root" "$deb_out"
    [[ -f "$deb_out" ]] || die "dpkg-deb 没有产出预期文件：$deb_out"

    local deb_paths="$LINUX_BUILD_ROOT/deb-paths.txt"
    dpkg-deb --fsys-tarfile "$deb_out" | tar -tf - > "$deb_paths"
    check_path_file "DEB" "$deb_paths"

    local control_file="$LINUX_BUILD_ROOT/deb-control.txt"
    dpkg-deb -I "$deb_out" control > "$control_file"
    grep -Eq '^[[:space:]]*Package: handeck[[:space:]]*$' "$control_file" || die "DEB Package 字段不对"
    grep -Eq '^[[:space:]]*Architecture: amd64[[:space:]]*$' "$control_file" || die "DEB Architecture 字段不对"
    if grep -Eiq '(^Depends:|patchelf|rpmbuild|dpkg-deb|nuitka|winsdk|pycaw|comtypes|pythoncom|pywintypes|winreg|msvcrt)' "$control_file"; then
        cat "$control_file" >&2
        die "DEB 元数据误把构建工具或 Windows 模块写进了依赖"
    fi
    ok "DEB：$deb_out"
}

if ((BUILD_RPM)); then
    build_rpm
fi
if ((BUILD_DEB)); then
    build_deb
fi

info "构建完成"
printf '  展开目录: %s\n' "$STAGE_DIR"
if ((NO_PORTABLE == 0)); then
    printf '  portable: %s\n' "$PORTABLE_OUT"
fi
if ((BUILD_RPM)); then
    printf '  RPM:      %s\n' "$PACKAGES_DIR/HanDeck-${VERSION}-linux-x64.rpm"
fi
if ((BUILD_DEB)); then
    printf '  DEB:      %s\n' "$PACKAGES_DIR/HanDeck-${VERSION}-linux-x64.deb"
fi
if [[ -f "$GLIBC_REPORT" ]]; then
    printf '  GLIBC:    %s\n' "$GLIBC_REPORT"
fi
