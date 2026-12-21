<#
.SYNOPSIS
    HanDeck 服务端 Windows 打包脚本（Nuitka 目录式 → 绿色包 → Inno Setup 安装包）。

.DESCRIPTION
    编译形态固定为「目录内散装 exe + dll/pyd」，**不使用 --onefile**：
    单文件每次启动都要把自己解压到 %TEMP%，冷启动慢，杀软和便携场景都不友好。

    步骤：前置检查 → 依赖/Nuitka → Nuitka standalone 编译 → 组绿色包目录
          → 绿色包 zip → Inno Setup 安装包。

    版本号唯一真相源是 server/config/store.py 的 SERVER_VERSION，而且它会被编译进
    exe：只改包文件名和 exe 的文件版本、不改源码，打出来的程序内部仍然报旧版本，
    用户装完照样收到「有新版本」通知。所以 -Version 会先写回 store.py 再编译，
    两处永远同步；-SkipNuitka 复用旧产物时不允许版本号与源码不一致。

    打包参数已内置精简（不让第三方库的可选依赖进包）：Nuitka 做的是静态分析，
    看见 `import X` 就收进包，分不清 `try: import yaml except ImportError` 和
    `if not self.enabled: return`。numpy、PIL 的 AVIF/WebP/ImageCms 插件、
    yaml、uvicorn 的 reload 监管器、plyer 截图模块因此被误收进来。
    实测体积：默认 202 MB → 精简后 153 MB → 再加 UPX 36 MB（只省磁盘，代价见下）。

    关于 UPX（默认关闭，常驻托盘程序不要开）：它只压磁盘，不压内存，反而会
    显著抬高内存。Windows 上被 UPX 压缩过的 DLL / pyd 无法按需分页，加载时
    整个镜像要一次性解压进私有工作集，系统再也无法共享或丢弃这些页。
    实测安装目录 158.6 MB → 40.4 MB，代价是常驻内存 87.6 MB → 240 MB
    （任务管理器「内存」列）。而下载体积上 UPX 从来没有优势——同一份目录用
    Inno Setup 的 lzma2 压成安装包只有 30 MB 出头，比 UPX 版还小。

    无参数运行时进入交互式问答；带参数时直接执行（适合 CI / 自动化）。

.PARAMETER Python
    指定构建使用的 Python 解释器。默认使用仓库 .venv。

.PARAMETER Version
    本次发布的版本号，会先写回 server/config/store.py 的 SERVER_VERSION 再编译。
    不指定时沿用 store.py 里的值。

.PARAMETER Clean
    清理 Nuitka 构建目录、Windows 绿色包目录及已有的绿色包、安装包。

.PARAMETER SkipNuitka
    跳过 Nuitka 编译，复用已有的 dist\win-x64\HanDeck 重新组包。

.PARAMETER NoPortable
    不生成绿色包 zip（目录仍会生成）。

.PARAMETER NoInstaller
    不生成安装包（没装 Inno Setup 时也用它跳过）。

.PARAMETER MinGW
    用 Nuitka 自带 MinGW64 编译，而不是 MSVC。没装 Visual Studio C++ 生成工具时的备用路线。

.PARAMETER SkipDeps
    跳过 uv 依赖同步与 Nuitka 安装（离线、或确定环境已就绪）。

.PARAMETER Upx
    【默认关闭】把 dist 里所有 exe / dll / pyd 用 UPX 压小。

    收益：安装后磁盘 158.6 MB → 40.4 MB。
    代价（按重要性排序）：
      1. 常驻内存 87.6 MB → 240 MB。UPX 压缩过的 PE 在 Windows 上无法按需
         分页，加载时整个镜像要一次性解压进私有工作集，系统再也无法把这些页
         共享出去或丢弃。对开机自启、永不退出的服务端是纯负收益。
      2. 首次启动会被 Defender 扫描拖慢数秒到数十秒。
      3. UPX 是杀软启发式的常见误报来源。

    注意：UPX 不省下载体积。安装包由 Inno Setup 的 lzma2/max 压缩，同一份
    目录压出来只有 30 MB 出头，比 UPX 后的 40 MB 还小。
    只有出「一次性运行的小工具」时，这个开关才值得打开。

.PARAMETER Msix
    绿色包目录就绪后接着打 MSIX：调用 MSIX\build-msix.ps1，自动自签名并导出 .cer。
    需要 Windows 10/11 SDK 的 makeappx / makepri / signtool。

.EXAMPLE
    .\windows-build.ps1
    .\windows-build.ps1 -Clean
    .\windows-build.ps1 -Version 1.1.0 -NoInstaller
    .\windows-build.ps1 -SkipNuitka -MinGW
    .\windows-build.ps1 -Upx -NoInstaller
    .\windows-build.ps1 -Msix -NoInstaller
#>

param(
    [string]$Version = "",
    [string]$Python = "",
    [switch]$Clean,
    [switch]$SkipNuitka,
    [switch]$NoPortable,
    [switch]$NoInstaller,
    [switch]$MinGW,
    [switch]$SkipDeps,
    [switch]$Upx,       # 默认关闭：省磁盘但显著抬高常驻内存，详见 .PARAMETER Upx
    [switch]$Msix
)

# UPX 只能在真正编译时生效；跳过编译时直接说清楚，别让人以为压过了。
if ($SkipNuitka -and $Upx) {
    Write-Host "  [WARN] -Upx 需要实际执行 Nuitka 编译，-SkipNuitka 下已忽略" -ForegroundColor Yellow
    $Upx = $false
}

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

# Nuitka 会去 PyPI 下载依赖工具链；国内直连很慢，优先走镜像。
if (-not $env:UV_INDEX_URL) { $env:UV_INDEX_URL = 'https://pypi.tuna.tsinghua.edu.cn/simple' }

# ------------------------------------------------------------
#  路径
# ------------------------------------------------------------

$root        = Split-Path -Parent $PSScriptRoot          # 仓库根（HanDeck）
$serverDir   = Join-Path $root 'server'
$entryScript = Join-Path $serverDir 'main.py'
$storePy     = Join-Path $serverDir 'config/store.py'
$assetsDir   = Join-Path $serverDir 'assets'
$staticDir   = Join-Path $serverDir 'editor/static'
$iconIco     = Join-Path $assetsDir 'handeck.ico'
$venvPython  = if ($Python) { (Resolve-Path -LiteralPath $Python).Path } else { Join-Path $root '.venv/Scripts/python.exe' }

$distRoot    = Join-Path $PSScriptRoot 'dist'
$nuitkaDir   = Join-Path $distRoot 'nuitka'              # Nuitka 原始产物（*.dist）
$winDir      = Join-Path $distRoot 'win-x64'
$stageDir    = Join-Path $winDir 'HanDeck'               # 绿色包内容，同时是安装包的 SourceDir
$packages    = Join-Path $distRoot 'packages'

$issPath     = Join-Path $PSScriptRoot 'windows/HanDeck.iss'

$exeName     = 'HanDeckServer.exe'

# ------------------------------------------------------------
#  输出工具
# ------------------------------------------------------------

function Write-Step {
    param([string]$Step, [string]$Msg)
    Write-Host ""
    Write-Host "  [$Step] $Msg" -ForegroundColor Cyan
    Write-Host "  $('-' * 50)" -ForegroundColor DarkGray
}

function Write-OK   { param([string]$Msg) Write-Host "  [OK] $Msg" -ForegroundColor Green }
function Write-Err  { param([string]$Msg) Write-Host "  [ERROR] $Msg" -ForegroundColor Red }
function Write-Warn { param([string]$Msg) Write-Host "  [WARN] $Msg" -ForegroundColor Yellow }
function Write-Note { param([string]$Msg) Write-Host "        $Msg" -ForegroundColor DarkGray }

function Test-Command {
    param([string]$Name)
    return [bool](Get-Command $Name -ErrorAction SilentlyContinue)
}

function Format-Duration {
    param([TimeSpan]$Duration)
    if ($Duration.TotalMinutes -ge 1) {
        return "{0}m {1:N0}s" -f [math]::Floor($Duration.TotalMinutes), $Duration.Seconds
    }
    return "{0:N1}s" -f $Duration.TotalSeconds
}

function Format-Size {
    param([long]$Bytes)
    if ($Bytes -ge 1GB) { return "{0:N2} GB" -f ($Bytes / 1GB) }
    if ($Bytes -ge 1MB) { return "{0:N1} MB" -f ($Bytes / 1MB) }
    return "{0:N0} KB" -f ($Bytes / 1KB)
}

function Ask-YesNo {
    param([string]$Prompt, [bool]$Default = $false)
    $suffix = if ($Default) { '[Y/n]' } else { '[y/N]' }
    $answer = Read-Host "  $Prompt $suffix"
    if ([string]::IsNullOrWhiteSpace($answer)) { return $Default }
    return $answer -match '^[yY]'
}

function Get-DirSize {
    param([string]$Path)
    if (-not (Test-Path $Path)) { return 0 }
    return [long]((Get-ChildItem $Path -Recurse -File -ErrorAction SilentlyContinue |
        Measure-Object -Property Length -Sum).Sum)
}

function Confirm-BuildDirectory {
    param([string]$Path)
    $full = [IO.Path]::GetFullPath($Path)
    $boundary = [IO.Path]::GetFullPath($distRoot).TrimEnd('\') + '\'
    if (-not $full.StartsWith($boundary, [StringComparison]::OrdinalIgnoreCase)) {
        throw "构建路径超出 dist: $full"
    }
    # Reject junctions between the protected workspace and the build target.
    for ($parent = $full; $parent -ne $PSScriptRoot; $parent = Split-Path -Parent $parent) {
        if (Test-Path -LiteralPath $parent) {
            $item = Get-Item -LiteralPath $parent -Force
            if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
                throw "构建路径包含重解析点: $parent"
            }
        }
    }
}

# 版本号唯一真相源：server/config/store.py 的 SERVER_VERSION。
function Get-ProductVersion {
    param([string]$Path)
    if (-not (Test-Path $Path)) { return $null }
    $match = Select-String -LiteralPath $Path -Pattern 'SERVER_VERSION\s*=\s*"([^"]+)"' |
        Select-Object -First 1
    if (-not $match) { return $null }
    return $match.Matches[0].Groups[1].Value.Trim()
}

# 把版本号写回源码。只替换 SERVER_VERSION 那一行，保留文件其余排版
# （Get-Content -Raw 再整体回写会改掉换行与缩进，diff 会炸）。
function Set-ProductVersion {
    param([string]$Path, [string]$Value)

    $text = Get-Content -LiteralPath $Path -Raw -Encoding utf8
    $pattern = [regex]'(?m)^(\s*SERVER_VERSION\s*=\s*")[^"]+(")'
    if (-not $pattern.IsMatch($text)) {
        throw "在 $Path 里找不到 SERVER_VERSION 行"
    }

    $updated = $pattern.Replace($text, "`${1}$Value`${2}", 1)
    if ($updated -ne $text) {
        [IO.File]::WriteAllText($Path, $updated, [Text.UTF8Encoding]::new($false))
    }
    return (Get-ProductVersion $Path)
}

# 1.2.3 → 1.2.3.0：Windows VERSIONINFO 的 FileVersion 必须四段。
function ConvertTo-FourPartVersion {
    param([string]$Value)
    $clean = ($Value.Trim() -replace '^[vV]', '') -replace '[-+].*$', ''
    $parts = $clean.Split('.')
    $nums = @('0', '0', '0', '0')
    for ($i = 0; $i -lt [math]::Min(4, $parts.Count); $i++) { $nums[$i] = $parts[$i] }
    return ($nums -join '.')
}

# Nuitka 2.x 不再暴露 nuitka.__version__（模块里只剩 Version 子模块）。
# 最稳的是问 CLI：`python -m nuitka --version` 首行就是纯版本号。
function Get-NuitkaVersion {
    param([string]$Python)

    $out = & $Python -m nuitka --version 2>&1
    foreach ($line in $out) {
        if ("$line".Trim() -match '^(\d+\.\d+(\.\d+)?)') { return $Matches[1] }
    }

    # 兜底：老版本走 Version 子模块。
    $fallback = & $Python -c "from nuitka.Version import getNuitkaVersion; print(getNuitkaVersion())" 2>&1 |
        Select-Object -Last 1
    $fallback = "$fallback".Trim()
    if ($fallback -match '^(\d+\.\d+(\.\d+)?)') { return $Matches[1] }
    return $null
}

# Inno Setup 6 不一定在 PATH：常规目录之后再用注册表兜底。
function Find-Iscc {
    $bases = @()
    if (${env:ProgramFiles(x86)}) { $bases += (Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6/ISCC.exe') }
    if ($env:ProgramFiles)        { $bases += (Join-Path $env:ProgramFiles 'Inno Setup 6/ISCC.exe') }
    if ($env:LOCALAPPDATA)        {
        $bases += (Join-Path $env:LOCALAPPDATA 'Programs/Inno Setup 6/ISCC.exe')
        $bases += (Join-Path $env:LOCALAPPDATA 'Inno Setup 6/ISCC.exe')
    }
    foreach ($candidate in $bases) {
        if (Test-Path $candidate) { return $candidate }
    }

    foreach ($hive in @('HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\Inno Setup 6_is1',
                        'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Inno Setup 6_is1',
                        'HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Inno Setup 6_is1')) {
        if (Test-Path $hive) {
            $loc = (Get-ItemProperty $hive -ErrorAction SilentlyContinue).InstallLocation
            if ($loc) {
                $exe = Join-Path $loc 'ISCC.exe'
                if (Test-Path $exe) { return $exe }
            }
        }
    }

    $cmd = Get-Command 'ISCC.exe' -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($cmd) { return $cmd.Source }
    return $null
}

# UPX 可能不在 PATH：PATH 之后按「打包资源\tools\upx\upx.exe」找。
function Find-Upx {
    $cmd = Get-Command 'upx.exe' -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($cmd) { return $cmd.Source }

    foreach ($candidate in @(
        (Join-Path $PSScriptRoot 'tools/upx/upx.exe'),
        (Join-Path $PSScriptRoot 'upx/upx.exe')
    )) {
        if (Test-Path $candidate) { return $candidate }
    }
    return $null
}

# ------------------------------------------------------------
#  横幅 + 目录校验
# ------------------------------------------------------------

Write-Host ""
Write-Host "  ========================================" -ForegroundColor Yellow
Write-Host "   HanDeck 构建脚本 (Windows / Nuitka)"     -ForegroundColor Yellow
Write-Host "  ========================================" -ForegroundColor Yellow
Write-Host ""

if (-not (Test-Path $entryScript)) {
    Write-Err "找不到 server\main.py，请在仓库内的「打包资源」目录下运行此脚本"
    exit 1
}

# ------------------------------------------------------------
#  Step 1: 前置依赖
# ------------------------------------------------------------

Write-Step '1' '检查前置依赖...'

$missing = @()
foreach ($c in @('uv')) {
    if (-not (Test-Command $c)) { $missing += $c }
}
if (-not (Test-Path $venvPython)) { $missing += '.venv\Scripts\python.exe' }

if ($missing.Count -gt 0) {
    Write-Err "缺少以下依赖: $($missing -join ', ')"
    Write-Note '初始化虚拟环境: uv venv -p 3.12 ; uv pip install -r server\requirements.txt'
    exit 1
}

$pyVer = (& $venvPython --version) 2>&1 | Select-Object -First 1
Write-OK "uv $((& uv --version) 2>&1 | Select-Object -First 1)"
Write-OK "python $pyVer"

if (-not (Test-Path $iconIco)) {
    Write-Warn "缺少 server\assets\handeck.ico，exe 将没有图标"
    Write-Note '生成图标: .venv\Scripts\python.exe tools\make_icons.py'
}

# ------------------------------------------------------------
#  交互式选项（无参数时）
# ------------------------------------------------------------

$anyParam = $Python -or $Clean -or $SkipNuitka -or $NoPortable -or $NoInstaller -or $MinGW -or $SkipDeps -or $Upx -or $Msix -or ($Version -ne '')

$currentVersion = Get-ProductVersion $storePy
if (-not $currentVersion) {
    Write-Err "无法从 server\config\store.py 读取 SERVER_VERSION"
    exit 1
}

if (-not $anyParam) {
    Write-Host ""
    Write-Host "  请选择构建选项:" -ForegroundColor Cyan
    Write-Host ""

    $Clean       = Ask-YesNo '清理旧产物（dist）？'
    $SkipNuitka  = -not (Ask-YesNo '重新编译服务端（Nuitka）？' $true)
    $NoPortable  = -not (Ask-YesNo '生成绿色包 zip？' $true)
    $NoInstaller = -not (Ask-YesNo '生成安装包（Inno Setup）？' $true)
    Write-Host "  UPX 压缩：安装目录 158 MB → 40 MB，但常驻内存 88 MB → 240 MB。" -ForegroundColor DarkGray
    Write-Host "  常驻托盘程序默认关闭；只有出一次性小工具才值得开。" -ForegroundColor DarkGray
    $Upx         = Ask-YesNo '用 UPX 压缩已打包内容（会显著增加内存）默认 n' $false
    $Msix        = Ask-YesNo '打 MSIX（自动自签名）？' $false

    Write-Host ""
    Write-Host "  当前版本: $currentVersion" -ForegroundColor Cyan
    $versionInput = "$(Read-Host '  输入新版本号（会写回 store.py 再编译），直接回车保持不变')".Trim()
    if ($versionInput) {
        if ($versionInput -notmatch '^\d+\.\d+(\.\d+){0,2}') {
            Write-Err "版本号格式不合法: $versionInput"
            exit 1
        }
        $Version = $versionInput
    }

    Write-Host ""
    Write-Host "  ┌─────────────────────────────────────┐" -ForegroundColor DarkGray
    Write-Host "  │  构建配置                            │" -ForegroundColor DarkGray
    Write-Host "  ├─────────────────────────────────────┤" -ForegroundColor DarkGray

    function Format-YN { param([bool]$Value) if ($Value) { return '✓ 是' } else { return '✗ 否' } }

    Write-Host ("  │  清理旧产物:  {0}              │" -f (Format-YN $Clean))              -ForegroundColor $(if ($Clean) { 'Yellow' } else { 'DarkGray' })
    Write-Host ("  │  编译服务端:  {0}              │" -f (Format-YN (-not $SkipNuitka)))  -ForegroundColor $(if (-not $SkipNuitka) { 'Yellow' } else { 'DarkGray' })
    Write-Host ("  │  绿色包:      {0}              │" -f (Format-YN (-not $NoPortable)))  -ForegroundColor $(if (-not $NoPortable) { 'Yellow' } else { 'DarkGray' })
    Write-Host ("  │  安装包:      {0}              │" -f (Format-YN (-not $NoInstaller))) -ForegroundColor $(if (-not $NoInstaller) { 'Yellow' } else { 'DarkGray' })
    Write-Host ("  │  UPX 压缩:    {0}              │" -f (Format-YN $Upx))               -ForegroundColor $(if ($Upx) { 'Yellow' } else { 'DarkGray' })
    Write-Host ("  │  MSIX:        {0}              │" -f (Format-YN $Msix))              -ForegroundColor $(if ($Msix) { 'Yellow' } else { 'DarkGray' })
    Write-Host "  └─────────────────────────────────────┘" -ForegroundColor DarkGray
    if ($Upx) {
        Write-Host "  [WARN] UPX 会把常驻内存从约 88 MB 抬到约 240 MB（换取安装目录 158 MB → 40 MB）" -ForegroundColor Yellow
    }
    Write-Host ""

    if (-not (Ask-YesNo '确认开始构建？' $true)) {
        Write-Host "  已取消" -ForegroundColor Yellow
        exit 0
    }
}
else {
    if ($Clean)       { Write-Host "  模式: 清理旧产物" -ForegroundColor DarkYellow }
    if ($SkipNuitka)  { Write-Host "  模式: 跳过 Nuitka 编译" -ForegroundColor DarkYellow }
    if ($NoPortable)  { Write-Host "  模式: 不生成绿色包 zip" -ForegroundColor DarkYellow }
    if ($NoInstaller) { Write-Host "  模式: 不生成安装包" -ForegroundColor DarkYellow }
    if ($MinGW)       { Write-Host "  模式: MinGW64 编译" -ForegroundColor DarkYellow }
    if ($SkipDeps)    { Write-Host "  模式: 跳过依赖同步" -ForegroundColor DarkYellow }
    if ($Upx)         { Write-Host "  模式: UPX 压缩已打包内容（省磁盘 158→40 MB，常驻内存 88→240 MB）" -ForegroundColor DarkYellow }
    if ($Msix)        { Write-Host "  模式: 追加打 MSIX" -ForegroundColor DarkYellow }
    Write-Host ""
}

# ------------------------------------------------------------
#  Step 2: 版本号
# ------------------------------------------------------------

Write-Step '2' '确定版本号...'

if (-not $Version) { $Version = $currentVersion }
if ($Version -notmatch '^\d+\.\d+(\.\d+){0,2}([-+][0-9A-Za-z.\-]+)?$') {
    Write-Err "版本号格式不合法: $Version"
    exit 1
}

# 源码里的 SERVER_VERSION 会被编译进 exe，所以新版本必须先写回源码再编译。
if ($Version -ne $currentVersion) {
    if ($SkipNuitka) {
        Write-Err "版本号 $Version 与 store.py 里的 $currentVersion 不一致"
        Write-Note '-SkipNuitka 复用已经编译好的 exe，改版本号只会打出「包名新、程序内旧」的包'
        Write-Note '改版本号就去掉 -SkipNuitka 重新编译，或把版本号写成与 store.py 一致'
        exit 1
    }
    $written = Set-ProductVersion -Path $storePy -Value $Version
    if ($written -ne $Version) {
        Write-Err "版本号写回失败：store.py 里现在是 $written"
        exit 1
    }
    $currentVersion = $written
    Write-OK "版本已写回 server\config\store.py: $Version"
    Write-Note '和这次改动一起提交，否则下次构建又会读到旧版本号'
}

$version4 = ConvertTo-FourPartVersion $Version
Write-OK "版本 $Version（文件版本 $version4）"

$buildStart = Get-Date

# ------------------------------------------------------------
#  Step 3: 清理（可选）
# ------------------------------------------------------------

foreach ($dir in @($nuitkaDir, $winDir, $packages, $stageDir)) { Confirm-BuildDirectory $dir }
if ($Clean -and $SkipNuitka) { throw '-Clean 与 -SkipNuitka 不能同时使用' }
if ($Clean) {
    Write-Step '3' '清理旧产物...'
    foreach ($dir in @($nuitkaDir, $stageDir)) {
        if (Test-Path -LiteralPath $dir) { Remove-Item -LiteralPath $dir -Recurse -Force }
    }
    if (Test-Path -LiteralPath $packages) {
        Get-ChildItem -LiteralPath $packages -File | Where-Object {
            $_.Name -like 'HanDeck-*-win-x64-portable.zip' -or
            $_.Name -like 'HanDeck-*-win-x64-setup.exe' -or
            $_.Name -like 'HanDeck-*-win-x64.msix' -or
            $_.Name -like 'HanDeck-test-*.cer'
        } | ForEach-Object { Remove-Item -LiteralPath $_.FullName -Force }
    }
    Write-OK '清理完成'
}
else {
    Write-Step '3' '跳过清理'
}

# ------------------------------------------------------------
#  Step 4: Python 依赖 + Nuitka
# ------------------------------------------------------------

if ($SkipDeps) {
    Write-Step '4' '跳过依赖同步'
}
else {
    Write-Step '4' '同步 Python 依赖并确认 Nuitka...'

    & uv pip install --python $venvPython -r (Join-Path $serverDir 'requirements.txt')
    if ($LASTEXITCODE -ne 0) { Write-Err 'uv pip install -r requirements.txt 失败'; exit 1 }

    # ordered-set / zstandard 是 Nuitka standalone 的加速与压缩依赖。
    & uv pip install --python $venvPython nuitka ordered-set zstandard
    if ($LASTEXITCODE -ne 0) { Write-Err 'uv pip install nuitka 失败'; exit 1 }

    $nuitkaVer = Get-NuitkaVersion $venvPython
    if ($nuitkaVer) { Write-OK "nuitka $nuitkaVer" } else { Write-Warn '读不到 Nuitka 版本（下面编译前会再试一次）' }
}

# ------------------------------------------------------------
#  Step 5: Nuitka 编译（目录式，非 onefile）
# ------------------------------------------------------------

if ($SkipNuitka) {
    Write-Step '5' '跳过 Nuitka 编译'
    if (-not (Test-Path (Join-Path $stageDir $exeName))) {
        Write-Err "$stageDir\$exeName 不存在，无法跳过编译"
        exit 1
    }
    Write-Note "复用 $stageDir"
}
else {
    Write-Step '5' '编译服务端（Nuitka standalone，目录式）...'

    # Nuitka 2.0 才把 --windows-disable-console 换成 --windows-console-mode=disable。
    $nuitkaVerPlain = Get-NuitkaVersion $venvPython
    $nuitkaMajor = 0
    if ($nuitkaVerPlain -and ($nuitkaVerPlain -match '^(\d+)\.')) { $nuitkaMajor = [int]$Matches[1] }
    else {
        Write-Err '读不到 Nuitka 版本，可能没装好'
        Write-Note '安装: uv pip install nuitka'
        Write-Note "手动确认: `"$venvPython`" -m nuitka --version"
        exit 1
    }
    Write-OK "nuitka $nuitkaVerPlain"
    if ($nuitkaMajor -lt 2) {
        Write-Err "需要 Nuitka 2.0+（当前 $nuitkaVerPlain），参数 --windows-console-mode 是 2.0 才有的"
        exit 1
    }


    # MSVC 优先：wxPython 是 MSVC 编的，同 ABI 最稳；-MinGW 是没装 C++ 生成工具时的备用路线。
    $compilerArg = if ($MinGW) { '--mingw64' } else { '--msvc=latest' }
    Write-Note "编译器: $(if ($MinGW) { 'Nuitka 自带 MinGW64' } else { 'MSVC（Visual Studio 2022 C++ 生成工具）' })"

    $nuitkaArgs = @(
        '-m', 'nuitka',
        $compilerArg,
        '--standalone',                       # 目录式产物；绝不加 --onefile
        '--assume-yes-for-downloads',
        '--remove-output',                    # 清掉上一次的 .build/.dist
        '--windows-console-mode=disable',     # 托盘程序不带黑框
        '--windows-icon-from-ico=assets/handeck.ico',
        "--windows-company-name=HanDeck",
        "--windows-product-name=HanDeck",
        "--windows-file-description=HanDeck 局域网遥控服务端",
        "--windows-file-version=$version4",
        "--windows-product-version=$Version",

        # 静态资源：dest 路径必须和源码里的 __file__ 相对位置对齐。
        #   gui/icons.py     → <dist>\assets
        #   editor/routes.py → <dist>\editor\static
        '--include-data-dir=assets=assets',
        '--include-data-dir=editor/static=editor/static',

        # uvicorn 与 wx 的子模块走字符串导入，Nuitka 静态分析看不到。
        '--include-module=uvicorn.loops.asyncio',
        '--include-module=pynput.keyboard._win32',
        '--include-module=pynput.mouse._win32',
        '--include-module=plyer.platforms.win.notification',
        '--include-module=wx.adv',
        '--include-module=uvicorn.logging',
        '--include-module=uvicorn.loops.auto',
        '--include-module=uvicorn.protocols.http.auto',
        '--include-module=uvicorn.protocols.websockets.auto',
        '--include-module=uvicorn.lifespan.on',
        # MSIX 微软商店更新检测走惰性函数内导入，显式声明防止静态分析漏收。
        '--include-module=winsdk._winrt',
        '--include-module=winsdk.system',
        '--include-module=winsdk.windows.applicationmodel',
        '--include-module=winsdk.windows.services.store',
        '--include-module=winsdk.windows.foundation',
        '--include-module=winsdk.windows.foundation.collections',
        '--include-module=winsdk.windows.system',
        '--include-module=winsdk.windows.web.http',

        # 桌面端用不到的重量级依赖，别让它们被拖进来。
        '--nofollow-import-to=tkinter',
        '--nofollow-import-to=matplotlib',
        '--nofollow-import-to=pandas',
        '--nofollow-import-to=scipy',
        '--nofollow-import-to=IPython',
        '--nofollow-import-to=pytest',

        # 精简打包：这些是第三方库的「可选依赖」，你的业务一行都没用，
        # 但打包器做的是静态分析——看见 import 就收进包，分不清
        # `try: import yaml except ImportError` 和 `if not self.enabled: return`。
        #   numpy  → comtypes._npsupport 与 PIL.ImageFilter 里的条件导入（25 MB）
        #   PIL 插件 → AVIF/WebP/ImageCms，二维码只走 PNG（8 MB）
        #   yaml  → uvicorn 只在 --log-config 指向 YAML 时才 import
        #   watchfiles → uvicorn 的 reload 监管器，本项目不用 --reload
        #   plyer screenshot → 只用了 plyer.notification
        # 实测 202 MB → 153 MB，功能不变。
        # 注意：不要加 no_annotations，FastAPI/Pydantic 依赖运行时注解。
        '--python-flag=no_docstrings,no_asserts',
        '--nofollow-import-to=numpy',
        '--nofollow-import-to=PIL.AvifImagePlugin,PIL.WebPImagePlugin,PIL.ImageCms',
        '--nofollow-import-to=yaml',
        '--nofollow-import-to=uvicorn.supervisors.watchfilesreload',
        '--nofollow-import-to=plyer.platforms.win.screenshot',
        '--noinclude-pytest-mode=nofollow',
        '--noinclude-unittest-mode=nofollow',
        '--noinclude-IPython-mode=nofollow',

        "--output-dir=$nuitkaDir",
        "--output-filename=$exeName"
    )

    # -Upx：只省磁盘，不省内存——反而会显著抬高。
    #   实测安装目录 158.6 MB → 40.4 MB，常驻内存 87.6 MB → 240 MB。
    #   原因：Nuitka 的 upx 插件会压缩每一个被拷贝进 dist 的 DLL / pyd
    #   （只跳过 vcruntime140*.dll，见 UpxPlugin.onCopiedDLL）。这些文件在
    #   Windows 上被压缩后无法按需分页，加载时整个镜像一次性解压进私有工作集，
    #   系统再也无法共享或丢弃这些页。
    #   默认关闭（-Upx 是 switch，交互式问答也默认 N）。发布前用目标机器实测。
    if ($Upx) {
        $upxExe = Find-Upx
        if (-not $upxExe) {
            Write-Err '启用了 -Upx，但找不到 upx.exe'
            Write-Note '把 upx.exe 放到 PATH，或放到「打包资源\tools\upx\upx.exe」'
            Write-Note '下载: https://github.com/upx/upx/releases'
            exit 1
        }
        Write-Note "UPX: $upxExe（安装目录 158→40 MB，但常驻内存 88→240 MB；首次启动还会被 Defender 扫描拖慢）"
        $nuitkaArgs += @('--enable-plugin=upx', "--upx-binary=$upxExe")
    }

    $nuitkaArgs += 'main.py'

    Write-Note "工作目录: $serverDir"
    Write-Note '首次编译 wxPython 全量跟踪通常要 10~30 分钟，别以为卡死了'

    Push-Location $serverDir
    try {
        & $venvPython @nuitkaArgs
        if ($LASTEXITCODE -ne 0) { throw "Nuitka 编译失败（退出码 $LASTEXITCODE）" }
    }
    catch {
        Write-Err "$_"
        Write-Note '没装 MSVC 时先装 Visual Studio 2022 生成工具的「使用 C++ 的桌面开发」工作负载，'
        Write-Note '或用 -MinGW 让 Nuitka 自动下载 MinGW64。'
        exit 1
    }
    finally {
        Pop-Location
    }

    # Nuitka 的 .dist 目录名跟着 --output-filename 走，但不同版本有差异，这里按 glob 找。
    $builtDist = Get-ChildItem $nuitkaDir -Directory -Filter '*.dist' -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if (-not $builtDist) {
        Write-Err "Nuitka 没有产出 .dist 目录（$nuitkaDir）"
        exit 1
    }
    if (-not (Test-Path (Join-Path $builtDist.FullName $exeName))) {
        Write-Err "$($builtDist.FullName) 里没有 $exeName"
        exit 1
    }

    # 防回归：目录式产物里必须有大量 .pyd/.dll，退化成一个 exe 就是又跑去单文件了。
    $pydCount = (Get-ChildItem $builtDist.FullName -Filter '*.pyd' -File -ErrorAction SilentlyContinue).Count
    $dllCount = (Get-ChildItem $builtDist.FullName -Filter '*.dll' -File -ErrorAction SilentlyContinue).Count
    if (($pydCount + $dllCount) -lt 5) {
        Write-Err "产物里只有 $pydCount 个 pyd / $dllCount 个 dll，疑似退化成单文件形态"
        exit 1
    }

    if (Test-Path $stageDir) {
        Remove-Item -LiteralPath $stageDir -Recurse -Force
    }
    & robocopy $builtDist.FullName $stageDir /E /R:2 /W:2 /NFL /NDL /NJH /NJS /NP | Out-Null
    # robocopy 退出码 0-7 都算成功，8 以上才是真失败。
    if ($LASTEXITCODE -ge 8) {
        Write-Err "复制编译产物失败（robocopy 退出码 $LASTEXITCODE）"
        exit 1
    }

    Write-OK "编译完成（$(Format-Duration ((Get-Date) - $buildStart))，$pydCount pyd / $dllCount dll）"
}

# ------------------------------------------------------------
#  Step 6: 校验 + 补齐绿色包目录
# ------------------------------------------------------------

Write-Step '6' '校验绿色包目录...'

foreach ($required in @($exeName, 'assets/handeck.ico', 'editor/static/index.html')) {
    $p = Join-Path $stageDir $required
    if (-not (Test-Path $p)) {
        Write-Err "绿色包缺少 $required"
        Write-Note 'assets 与 editor/static 由 --include-data-dir 带入，缺失说明编译参数没生效'
        exit 1
    }
}

# 文档随包（用户看的是安装目录，仓库里的 README 不会跟过去）。
foreach ($doc in @('README.md', 'ARCHITECTURE.md')) {
    $src = Join-Path $root $doc
    if (Test-Path $src) { Copy-Item $src -Destination $stageDir -Force }
}

Write-OK "绿色包目录: $stageDir（$(Format-Size (Get-DirSize $stageDir))）"

# ------------------------------------------------------------
#  Step 7: 绿色包 zip
# ------------------------------------------------------------

if ($NoPortable) {
    Write-Step '7' '跳过绿色包 zip'
}
else {
    Write-Step '7' '生成绿色包 zip...'
    New-Item -ItemType Directory -Force -Path $packages | Out-Null

    $zipPath = Join-Path $packages "HanDeck-$Version-win-x64-portable.zip"
    if (Test-Path $zipPath) { Remove-Item $zipPath -Force }

    $zipStart = Get-Date
    Add-Type -AssemblyName System.IO.Compression.FileSystem -ErrorAction SilentlyContinue
    [System.IO.Compression.ZipFile]::CreateFromDirectory(
        $stageDir,
        $zipPath,
        [System.IO.Compression.CompressionLevel]::Optimal,
        $true)
    Write-OK "绿色包: $zipPath（$(Format-Size (Get-Item $zipPath).Length)，$(Format-Duration ((Get-Date) - $zipStart))）"
}

# ------------------------------------------------------------
#  Step 8: 安装包（Inno Setup）
# ------------------------------------------------------------

if ($NoInstaller) {
    Write-Step '8' '跳过安装包'
}
else {
    Write-Step '8' '生成安装包（Inno Setup）...'

    if (-not (Test-Path $issPath)) {
        Write-Err "找不到安装脚本: $issPath"
        exit 1
    }

    $iscc = Find-Iscc
    if (-not $iscc) {
        Write-Err '没找到 ISCC.exe（Inno Setup 6 未安装）'
        Write-Note '安装命令: winget install --id JRSoftware.InnoSetup --exact --source winget'
        Write-Note '或只想出绿色包: .\windows-build.ps1 -NoInstaller'
        exit 1
    }
    Write-Note "ISCC: $iscc"

    New-Item -ItemType Directory -Force -Path $packages | Out-Null

    $outputBase = "HanDeck-$Version-win-x64-setup"
    $isccStart = Get-Date
    $isccArgs = @(
        "/DAppVersion=$Version"
        "/DAppVersion4=$version4"
        "/DSourceDir=$($stageDir.TrimEnd('\'))"
        "/DOutputDir=$($packages.TrimEnd('\'))"
        "/DOutputBase=$outputBase"
        $issPath
    )

    # Inno 打完包会回头给自己刚生成的 Setup.exe 补图标与版本资源。杀软实时防护正好
    # 在扫这个新 exe 时它抢不到独占句柄：EndUpdateResource failed (110 = 打不开文件)。
    # 跟脚本和 iss 都没关系，隔几秒重跑一次就过——别当成配置错误去查。
    for ($attempt = 1; $attempt -le 2; $attempt++) {
        $isccLog = @()
        & $iscc @isccArgs 2>&1 | Tee-Object -Variable isccLog
        $isccCode = $LASTEXITCODE
        if ($isccCode -eq 0) { break }

        $blocked = ($isccLog -join "`n") -match 'EndUpdateResource|Resource update error'
        if ($blocked -and $attempt -eq 1) {
            Write-Warn '安装包被实时防护占着（EndUpdateResource failed），5 秒后重试一次'
            $partial = Join-Path $packages "$outputBase.exe"
            if (Test-Path -LiteralPath $partial) {
                Remove-Item -LiteralPath $partial -Force -ErrorAction SilentlyContinue
            }
            Start-Sleep -Seconds 5
            continue
        }

        Write-Err "Inno Setup 编译失败（退出码 $isccCode）"
        if ($blocked) {
            Write-Note '需要彻底避开就找管理员把 打包资源\dist 加进杀软排除目录'
            Write-Note '或者过一会儿单独重跑: .\windows-build.ps1 -SkipNuitka -NoPortable'
        }
        exit 1
    }

    $setupPath = Join-Path $packages "$outputBase.exe"
    if (-not (Test-Path $setupPath)) {
        Write-Err "安装包未生成: $setupPath"
        exit 1
    }
    Write-OK "安装包: $setupPath（$(Format-Size (Get-Item $setupPath).Length)，$(Format-Duration ((Get-Date) - $isccStart))）"
}

# ------------------------------------------------------------
#  Step 9: MSIX（可选）
# ------------------------------------------------------------

if (-not $Msix) {
    Write-Step '9' '跳过 MSIX'
}
else {
    Write-Step '9' '生成 MSIX...'

    $msixScript = Join-Path $PSScriptRoot 'MSIX/build-msix.ps1'
    if (-not (Test-Path $msixScript)) {
        Write-Err "找不到 MSIX 打包脚本: $msixScript"
        exit 1
    }

    # 绿色包目录就是 MSIX 的上游，版本号沿用本次构建值，不让子脚本再读一遍源码。
    & $msixScript -Version $Version -NoInstallPrompt
    if ($LASTEXITCODE -ne 0) {
        Write-Err "MSIX 打包失败（退出码 $LASTEXITCODE）"
        exit 1
    }
}

# ------------------------------------------------------------
#  完成
# ------------------------------------------------------------

$totalDuration = (Get-Date) - $buildStart

Write-Host ""
Write-Host "  ========================================" -ForegroundColor Green
Write-Host "   构建完成！"                             -ForegroundColor Green
Write-Host "  ========================================" -ForegroundColor Green
Write-Host ""
Write-Host "  耗时: $(Format-Duration $totalDuration)" -ForegroundColor Green
Write-Host ""
Write-Host "  输出:" -ForegroundColor Cyan
Write-Host "    绿色包目录:   打包资源\dist\win-x64\HanDeck\"
Write-Host "    程序入口:     $exeName"

$zipPath   = Join-Path $packages "HanDeck-$Version-win-x64-portable.zip"
$setupPath = Join-Path $packages "HanDeck-$Version-win-x64-setup.exe"
$msixPath  = Join-Path $packages "HanDeck-$Version-win-x64.msix"
if (Test-Path $zipPath)   { Write-Host "    绿色包 zip:   打包资源\dist\packages\$([System.IO.Path]::GetFileName($zipPath))" }
if (Test-Path $setupPath) { Write-Host "    安装包:       打包资源\dist\packages\$([System.IO.Path]::GetFileName($setupPath))" }
if (Test-Path $msixPath)  { Write-Host "    MSIX:         打包资源\dist\packages\$([System.IO.Path]::GetFileName($msixPath))" }

Write-Host ""
Write-Host "  版本 $Version    目录体积 $(Format-Size (Get-DirSize $stageDir))" -ForegroundColor DarkGray
Write-Host ""
