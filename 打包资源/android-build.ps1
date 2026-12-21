<#
.SYNOPSIS
    HanDeck 手机端 Android APK 打包脚本（Tauri 2 + 既有 upload-keystore 签名）。

.DESCRIPTION
    用 打包资源\Android\upload-keystore.jks 签 release 包，老客户才能直接覆盖升级：
    包名不变（com.handeck.app）+ 同一把钥匙 + versionCode 递增，三条缺一条系统就拒装。

    注意 versionCode 由 tauri.conf.json 的 version 推导（major*1000000 + minor*1000 + patch），
    光改 versionCode 没用。所以 -Version 会同时改写 tauri.conf.json 和重算 versionCode。

    客户端版本号有三份，-Version 一起写：tauri.conf.json（APK 的 versionName）、
    src/js/state.js 的 HD.VERSION（界面显示 + 更新检查真正比对的就是它）、
    src-tauri/Cargo.toml。只改第一份，打出来的就是「安装包 4.0.0、界面还是 3.7.3」
    的包，用户装完新包照样收到更新提示。

    签名配置是幂等注入到 src-tauri\gen\android\app\build.gradle.kts 里的：
    首次运行插入带标记的 signingConfigs 块，之后重复运行不会叠加。
    gen\android 是 tauri init 的本地产物（在 .gitignore 里），删掉重建后重跑本脚本即可。

    无参数运行时进入交互式问答；带参数时直接执行。

.PARAMETER Version
    设置为 release 包的版本号，写回 tauri.conf.json、src/js/state.js、src-tauri/Cargo.toml（x.y.z）。
    不传则沿用 tauri.conf.json 的值，并把另外两处对齐到它。

.PARAMETER Target
    目标 ABI，默认 aarch64。可选 aarch64 / armv7 / x86_64 / i686，多个用逗号分隔。
    只有装了对应的 rust target 才能编：rustup target add <triple>。

.PARAMETER Debug
    出 debug 包（不签名 release，用于自己装机器测试）。

.PARAMETER NoCopy
    只构建，不把 APK 复制到 打包资源\dist\packages。

.PARAMETER KeepAssets
    复用 gen\android 里已有的前端 assets（默认每次都由 tauri 重新同步 src\ 下的前端文件）。

.EXAMPLE
    .\android-build.ps1
    .\android-build.ps1 -Version 0.2.0
    .\android-build.ps1 -Target aarch64,armv7
    .\android-build.ps1 -Debug -NoCopy
#>

param(
    [string]$Version = '',
    [string]$Target  = 'aarch64',
    [switch]$Debug,
    [switch]$NoCopy,
    [switch]$KeepAssets
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

# ------------------------------------------------------------
#  路径
# ------------------------------------------------------------

$resRoot      = $PSScriptRoot                                   # 打包资源
$repoRoot     = Split-Path -Parent $resRoot                     # 仓库根
$clientRoot   = Join-Path $repoRoot 'HanDeck-client'
$tauriDir     = Join-Path $clientRoot 'src-tauri'
$genAndroid   = Join-Path $tauriDir 'gen/android'
$gradleFile   = Join-Path $genAndroid 'app/build.gradle.kts'
$genKeyProps  = Join-Path $genAndroid 'key.properties'
$confJson     = Join-Path $tauriDir 'tauri.conf.json'
$stateJs      = Join-Path $clientRoot 'src/js/state.js'
$cargoToml    = Join-Path $tauriDir 'Cargo.toml'

$srcKeyProps  = Join-Path $resRoot 'Android/key.properties'
$srcKeystore  = Join-Path $resRoot 'Android/upload-keystore.jks'

$packages     = Join-Path $resRoot 'dist/packages'

# ABI 短名 → rust target triple
$abiMap = @{
    'aarch64' = 'aarch64-linux-android'
    'armv7'   = 'armv7-linux-androideabi'
    'x86_64'  = 'x86_64-linux-android'
    'i686'    = 'i686-linux-android'
}

# 归档用的 Android 官方 ABI 名（aarch64 → arm64-v8a）。release 包固定叫
# app-<这个名字>-release.apk，不带版本号：托盘二维码里的 GitHub latest 链接
# 按这个资产名下载，名字一变老版本客户端就下不到新包。
$abiAndroidName = @{
    'aarch64' = 'arm64-v8a'
    'armv7'   = 'armeabi-v7a'
    'x86_64'  = 'x86_64'
    'i686'    = 'x86'
}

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

function Format-Size {
    param([long]$Bytes)
    if ($Bytes -ge 1GB) { return "{0:N2} GB" -f ($Bytes / 1GB) }
    if ($Bytes -ge 1MB) { return "{0:N1} MB" -f ($Bytes / 1MB) }
    return "{0:N0} KB" -f ($Bytes / 1KB)
}

# java.util.Properties 的 load(InputStream) 按 ISO-8859-1 解码，不是 UTF-8。
# 「打包资源」这类中文路径原样写进去，Gradle 读到的是逐字节乱码，报
#   Keystore file 'G:\...\??????è?????\Android\upload-keystore.jks' not found
# 规范做法是把非 ASCII 转成 \uXXXX 转义，reader 与 stream 两种解析结果一致。
function ConvertTo-JavaPropertyValue {
    param([string]$Value)
    $sb = [System.Text.StringBuilder]::new()
    foreach ($ch in $Value.ToCharArray()) {
        $code = [int]$ch
        if ($ch -eq '\')                           { [void]$sb.Append('\\') }
        elseif ($code -lt 0x20 -or $code -gt 0x7e) { [void]$sb.Append('\u{0:x4}' -f $code) }
        else                                       { [void]$sb.Append($ch) }
    }
    return $sb.ToString()
}

function Ask-YesNo {
    param([string]$Prompt, [bool]$Default = $false)
    $suffix = if ($Default) { '[Y/n]' } else { '[y/N]' }
    $answer = Read-Host "  $Prompt $suffix"
    if ([string]::IsNullOrWhiteSpace($answer)) { return $Default }
    return $answer -match '^[yY]'
}

# ------------------------------------------------------------
#  工具链环境
# ------------------------------------------------------------

# 这台机器的 Android 工具链装在 G:\SDK，配的是用户级环境变量；
# 新开的终端/CI 进程往往还没加载，这里按 进程 → 用户 的顺序补一次。
function Get-EnvValue {
    param([string]$Name)
    $v = [Environment]::GetEnvironmentVariable($Name)
    if ($v) { return $v }
    return [Environment]::GetEnvironmentVariable($Name, 'User')
}

function Import-Toolchain {
    $vars = @('JAVA_HOME', 'ANDROID_HOME', 'ANDROID_SDK_ROOT', 'NDK_HOME', 'GRADLE_USER_HOME', 'CARGO_HOME', 'RUSTUP_HOME')
    foreach ($name in $vars) {
        $value = Get-EnvValue $name
        if ($value) { Set-Item -Path "Env:$name" -Value $value }
    }
    if (-not $env:ANDROID_HOME -and $env:ANDROID_SDK_ROOT) { $env:ANDROID_HOME = $env:ANDROID_SDK_ROOT }
    if (-not $env:ANDROID_SDK_ROOT -and $env:ANDROID_HOME) { $env:ANDROID_SDK_ROOT = $env:ANDROID_HOME }

    # cargo / java / platform-tools 必须在 PATH 里，gradle 和 tauri 都要用。
    $extra = @()
    if ($env:CARGO_HOME) { $extra += (Join-Path $env:CARGO_HOME 'bin') }
    if ($env:JAVA_HOME)  { $extra += (Join-Path $env:JAVA_HOME 'bin') }
    if ($env:ANDROID_HOME) {
        $extra += (Join-Path $env:ANDROID_HOME 'platform-tools')
    }
    foreach ($dir in $extra) {
        if ((Test-Path $dir) -and ($env:PATH -notlike "*$dir*")) {
            $env:PATH = "$dir;$env:PATH"
        }
    }
}

# ------------------------------------------------------------
#  横幅 + 目录校验
# ------------------------------------------------------------

Write-Host ""
Write-Host "  ========================================" -ForegroundColor Yellow
Write-Host "   HanDeck Android 打包脚本 (Tauri 2)"     -ForegroundColor Yellow
Write-Host "  ========================================" -ForegroundColor Yellow
Write-Host ""

if (-not (Test-Path $tauriDir)) {
    Write-Err "找不到 HanDeck-client\src-tauri，请确认目录结构"
    exit 1
}

# ------------------------------------------------------------
#  交互式选项（无参数时）
# ------------------------------------------------------------

$anyParam = ($Version -ne '') -or ($Target -ne 'aarch64') -or $Debug -or $NoCopy -or $KeepAssets

Import-Toolchain

if (-not $anyParam) {
    Write-Host ""
    Write-Host "  请选择构建选项:" -ForegroundColor Cyan
    Write-Host ""

    $Debug = Ask-YesNo '打包 debug 版（不签名，自己测试用）？'

    Write-Host ""
    $currentVer = ''
    if (Test-Path $confJson) {
        $currentVer = ((Get-Content $confJson -Raw -Encoding utf8 | ConvertFrom-Json).version)
    }
    Write-Host "  当前版本: $currentVer" -ForegroundColor Cyan
    Write-Note 'versionCode = major*1000000 + minor*1000 + patch，覆盖升级必须比线上大'
    $versionInput = "$(Read-Host '  输入新版本号（写回 tauri.conf.json / state.js / Cargo.toml），回车保持不变')".Trim()
    if ($versionInput) {
        if ($versionInput -notmatch '^\d+\.\d+\.\d+$') {
            Write-Err "Android 版本号必须是三段式 x.y.z: $versionInput"
            exit 1
        }
        $Version = $versionInput
    }

    Write-Host ""
    Write-Host "  ┌─────────────────────────────────────┐" -ForegroundColor DarkGray
    Write-Host "  │  构建配置                            │" -ForegroundColor DarkGray
    Write-Host "  ├─────────────────────────────────────┤" -ForegroundColor DarkGray

    function Format-YN { param([bool]$Value) if ($Value) { return '✓ 是' } else { return '✗ 否' } }

    Write-Host ("  │  debug 包:    {0}              │" -f (Format-YN $Debug))    -ForegroundColor $(if ($Debug) { 'Yellow' } else { 'DarkGray' })
    Write-Host ("  │  目标 ABI:    {0,-16}│" -f $Target)                   -ForegroundColor Yellow
    Write-Host "  └─────────────────────────────────────┘" -ForegroundColor DarkGray
    Write-Host ""

    if (-not (Ask-YesNo '确认开始构建？' $true)) {
        Write-Host "  已取消" -ForegroundColor Yellow
        exit 0
    }
}

$buildStart = Get-Date

# ------------------------------------------------------------
#  Step 1: 工具链
# ------------------------------------------------------------

Write-Step '1' '检查工具链...'

$jdkHome = $env:JAVA_HOME
if (-not $jdkHome -or -not (Test-Path (Join-Path $jdkHome 'bin/java.exe'))) {
    Write-Err "JAVA_HOME 无效: '$jdkHome'"
    Write-Note '需要 JDK 17~21（AGP 8.11 不接受更新的 JDK）。G:\SDK\setup-android.ps1 会一并装好。'
    exit 1
}
$javaVer = (& (Join-Path $jdkHome 'bin/java.exe') -version 2>&1 | Select-Object -First 1)
Write-OK "JAVA_HOME  $jdkHome"
Write-Note "$javaVer"

if (-not $env:ANDROID_HOME -or -not (Test-Path $env:ANDROID_HOME)) {
    Write-Err "ANDROID_HOME 无效: '$($env:ANDROID_HOME)'"
    exit 1
}
Write-OK "ANDROID_HOME  $env:ANDROID_HOME"

if (-not $env:NDK_HOME -or -not (Test-Path $env:NDK_HOME)) {
    Write-Warn "NDK_HOME 无效: '$($env:NDK_HOME)'（Rust 交叉编译需要 NDK）"
}

$cargo = Get-Command 'cargo' -ErrorAction SilentlyContinue
if (-not $cargo) {
    Write-Err 'cargo 不在 PATH 里'
    Write-Note 'CARGO_HOME\bin 应被加进 PATH；或运行 G:\SDK\setup-android.ps1'
    exit 1
}
Write-OK "cargo        $($cargo.Source)"

# tauri CLI：npm 全局版优先，其次 cargo-tauri。
$tauriCli = (Get-Command 'tauri' -ErrorAction SilentlyContinue | Select-Object -First 1).Source
if (-not $tauriCli) {
    $cargoTauri = Join-Path (Split-Path (Split-Path $cargo.Source -Parent) -Parent) 'bin/cargo-tauri.exe'
    if (Test-Path $cargoTauri) { $tauriCli = $cargoTauri }
}
if (-not $tauriCli) {
    Write-Err '找不到 tauri CLI'
    Write-Note '安装: npm i -g @tauri-apps/cli   或   cargo install tauri-cli'
    exit 1
}
Write-OK "tauri CLI    $tauriCli"

# ------------------------------------------------------------
#  Step 2: 版本号
# ------------------------------------------------------------

Write-Step '2' '确定版本号...'

if (-not (Test-Path $confJson)) {
    Write-Err "找不到 $confJson"
    exit 1
}

$confText = Get-Content $confJson -Raw -Encoding utf8
$confObj  = $confText | ConvertFrom-Json
$currentVersion = $confObj.version
if (-not $currentVersion) {
    Write-Err 'tauri.conf.json 里没有 version 字段'
    exit 1
}

# 客户端版本号有三份，必须一起写：
#   tauri.conf.json  → APK 的 versionName（versionCode 由它推导）
#   src/js/state.js  → HD.VERSION，界面显示和更新检查比对的就是它
#   Cargo.toml       → Rust crate 版本
# 只改第一份，打出来的就是「安装包 4.0.0、界面还是 3.7.3」的包，装完照样提示更新。
# 三段都具名：.NET 里命名分组排在所有普通分组之后，混用 ${1}${3} 会替换错位置。
$versionTargets = @(
    @{ Path = $confJson;  Label = 'tauri.conf.json';       Pattern = '(?m)^(?<p>\s*"version"\s*:\s*")(?<v>[^"]+)(?<s>")' },
    @{ Path = $stateJs;   Label = 'src/js/state.js';       Pattern = "(?m)^(?<p>\s*HD\.VERSION\s*=\s*')(?<v>[^']+)(?<s>')" },
    @{ Path = $cargoToml; Label = 'src-tauri/Cargo.toml';  Pattern = '(?m)^(?<p>version = ")(?<v>[^"]+)(?<s>")' }
)

if ($Version) {
    if ($Version -notmatch '^\d+\.\d+\.\d+$') {
        Write-Err "Android 版本号必须是三段式 x.y.z: $Version"
        exit 1
    }
}
else {
    $Version = $currentVersion
    Write-Note "沿用当前版本: $Version"
}

foreach ($verTarget in $versionTargets) {
    $text  = Get-Content -LiteralPath $verTarget.Path -Raw -Encoding utf8
    $regex = [regex]$verTarget.Pattern
    $found = $regex.Match($text)
    if (-not $found.Success) {
        Write-Err "$($verTarget.Label) 里没匹配到版本行"
        exit 1
    }
    $before = $found.Groups['v'].Value
    if ($before -eq $Version) { continue }

    # 只替换版本那一行，整体回写会把文件重排（ConvertTo-Json 尤其）。
    [IO.File]::WriteAllText($verTarget.Path, $regex.Replace($text, "`${p}$Version`${s}", 1),
        [Text.UTF8Encoding]::new($false))

    # 复读校验：写没写进去，以重新读到的值为准。
    $after = $regex.Match(
        (Get-Content -LiteralPath $verTarget.Path -Raw -Encoding utf8)).Groups['v'].Value
    if ($after -ne $Version) {
        Write-Err "$($verTarget.Label) 写回失败：现在是 $after"
        exit 1
    }
    Write-OK "版本已写回 $($verTarget.Label): $before → $Version"
}

$currentVersion = $Version

# versionCode 由 Tauri 从 version 推导：major*1000000 + minor*1000 + patch
$vParts = $currentVersion.Split('.')
$computedCode = ([int]$vParts[0]) * 1000000 + ([int]$vParts[1]) * 1000 + [int]$vParts[2]
Write-OK "版本 $currentVersion（versionCode 推导值 $computedCode）"
Write-Note '覆盖升级要求 versionCode 大于线上版本；拿不准就至少把 minor 加一'

# ------------------------------------------------------------
#  Step 3: gen/android 与签名装配
# ------------------------------------------------------------

Write-Step '3' '装配 Android 工程与 release 签名...'

if (-not (Test-Path $gradleFile)) {
    Write-Note 'gen\android 不存在，先跑 tauri android init（约 1 分钟）'
    Push-Location $clientRoot
    try {
        & $tauriCli android init
        if ($LASTEXITCODE -ne 0) { throw "tauri android init 失败（退出码 $LASTEXITCODE）" }
    }
    finally {
        Pop-Location
    }
    if (-not (Test-Path $gradleFile)) {
        Write-Err "tauri android init 之后仍找不到 $gradleFile"
        exit 1
    }
    Write-OK 'gen\android 初始化完成'
}
else {
    Write-Note 'gen\android 已存在，复用'
}

if ($Debug) {
    Write-Note 'debug 包不签名，跳过 keystore 装配'
}
else {
    if (-not (Test-Path $srcKeyProps)) {
        Write-Err "找不到签名配置: $srcKeyProps"
        exit 1
    }
    if (-not (Test-Path $srcKeystore)) {
        Write-Err "找不到密钥库: $srcKeystore"
        exit 1
    }

    # key.properties 里的 storeFile 是相对仓库根的路径；gradle 的 file() 相对 module 目录，
    # 所以这里统一换算成绝对路径再写进 gen\android\key.properties。
    $keyProps = @{}
    foreach ($line in (Get-Content $srcKeyProps -Encoding utf8)) {
        if ($line -match '^\s*#' -or $line -notmatch '=') { continue }
        $k, $v = $line.Split([char]'=', 2)
        $keyProps[$k.Trim()] = $v.Trim()
    }

    foreach ($required in @('storePassword', 'keyPassword', 'keyAlias', 'storeFile')) {
        if (-not $keyProps.ContainsKey($required)) {
            Write-Err "key.properties 缺少 $required"
            exit 1
        }
    }

    $storeFilePath = $keyProps['storeFile']
    if (-not [System.IO.Path]::IsPathRooted($storeFilePath)) {
        $storeFilePath = Join-Path $repoRoot $storeFilePath
    }
    if (-not (Test-Path $storeFilePath)) {
        Write-Err "key.properties 指向的密钥库不存在: $storeFilePath"
        exit 1
    }
    $storeFilePath = (Resolve-Path $storeFilePath).ProviderPath.Replace('\', '/')

    $genProps = @(
        "# 由 打包资源\android-build.ps1 生成，每次构建重写；不要手改。",
        "# 原文件: 打包资源\Android\key.properties",
        "storePassword=$(ConvertTo-JavaPropertyValue $keyProps['storePassword'])",
        "keyPassword=$(ConvertTo-JavaPropertyValue $keyProps['keyPassword'])",
        "keyAlias=$(ConvertTo-JavaPropertyValue $keyProps['keyAlias'])",
        "storeFile=$(ConvertTo-JavaPropertyValue $storeFilePath)"
    ) -join "`n"
    [System.IO.File]::WriteAllText($genKeyProps, $genProps + "`n", (New-Object System.Text.UTF8Encoding($false)))
    Write-OK "签名配置已写入 gen\android\key.properties（alias=$($keyProps['keyAlias'])）"

    # build.gradle.kts 幂等注入 signingConfigs：带标记，重复运行不会叠加。
    $gradleText = Get-Content $gradleFile -Raw -Encoding utf8
    if ($gradleText -notmatch '>>> handeck-signing') {
        Write-Note '向 build.gradle.kts 注入 signingConfigs...'

        $topBlock = @"
// >>> handeck-signing（打包资源\android-build.ps1 维护，勿手改）
val keystoreProperties = Properties().apply {
    val propFile = rootProject.file("key.properties")
    if (propFile.exists()) {
        propFile.inputStream().use { load(it) }
    }
}
val hasReleaseKeystore = keystoreProperties.getProperty("storeFile") != null
// <<< handeck-signing
"@

        $signingBlock = @"
    // >>> handeck-signing
    signingConfigs {
        if (hasReleaseKeystore) {
            create("release") {
                storeFile = file(keystoreProperties.getProperty("storeFile"))
                storePassword = keystoreProperties.getProperty("storePassword")
                keyAlias = keystoreProperties.getProperty("keyAlias")
                keyPassword = keystoreProperties.getProperty("keyPassword")
            }
        }
    }
    // <<< handeck-signing
"@

        # 锚点 1：tauriProperties 块之后放 keystore 读取。
        $anchorTop = "android {"
        $idxTop = $gradleText.IndexOf($anchorTop)
        if ($idxTop -lt 0) {
            Write-Err 'build.gradle.kts 结构不认识（找不到 `android {`），无法注入签名'
            exit 1
        }
        $gradleText = $gradleText.Insert($idxTop, $topBlock + "`n`n")

        # 锚点 2：buildTypes 之前放 signingConfigs。
        $anchorBuildTypes = "    buildTypes {"
        $idxBuildTypes = $gradleText.IndexOf($anchorBuildTypes)
        if ($idxBuildTypes -lt 0) {
            Write-Err 'build.gradle.kts 结构不认识（找不到 `buildTypes {`），无法注入签名'
            exit 1
        }
        $gradleText = $gradleText.Insert($idxBuildTypes, $signingBlock + "`n")

        # 锚点 3：release 块里挂上 signingConfig。
        $anchorRelease = '        getByName("release") {'
        $idxRelease = $gradleText.IndexOf($anchorRelease)
        if ($idxRelease -lt 0) {
            Write-Err 'build.gradle.kts 结构不认识（找不到 release buildType），无法注入签名'
            exit 1
        }
        $insertAt = $idxRelease + $anchorRelease.Length
        $gradleText = $gradleText.Insert($insertAt, "`n            // >>> handeck-signing`n            if (hasReleaseKeystore) {`n                signingConfig = signingConfigs.getByName(`"release`")`n            }`n            // <<< handeck-signing")

        [System.IO.File]::WriteAllText($gradleFile, $gradleText, (New-Object System.Text.UTF8Encoding($false)))
        Write-OK 'build.gradle.kts 已注入 signingConfigs'
    }
    else {
        Write-Note 'build.gradle.kts 已有签名配置，跳过注入'
    }
}

# ------------------------------------------------------------
#  Step 3a: 明文流量（release 必须放开）
# ------------------------------------------------------------

Write-Step '3a' '放开 release 的明文流量...'

# defaultConfig 把 usesCleartextTraffic 定成 false，debug 的 buildType 覆盖成 true，
# release 没覆盖 —— 于是 release 包把客户端所有 ws://<局域网IP>:5202 拦成
# net::ERR_CLEARTEXT_NOT_PERMITTED，现象是设备扫得到、一点就连不上。
# gen\android 是生成物、重建会丢，所以这里按标记幂等注入。
$cleartextText = Get-Content $gradleFile -Raw -Encoding utf8
if ($cleartextText -match 'handeck-cleartext') {
    Write-Note 'build.gradle.kts 已放开明文流量，跳过注入'
}
else {
    $anchorCleartext = '        getByName("release") {'
    $idxCleartext = $cleartextText.IndexOf($anchorCleartext)
    if ($idxCleartext -lt 0) {
        Write-Err 'build.gradle.kts 结构不认识（找不到 release buildType），无法放开明文流量'
        exit 1
    }
    $cleartextBlock = @'

            // >>> handeck-cleartext（打包资源\android-build.ps1 维护，勿手改）
            // 客户端只连局域网 ws://，release 不放开明文会被系统直接拦掉。
            manifestPlaceholders["usesCleartextTraffic"] = "true"
            // <<< handeck-cleartext
'@
    $cleartextText = $cleartextText.Insert($idxCleartext + $anchorCleartext.Length, $cleartextBlock)
    [System.IO.File]::WriteAllText($gradleFile, $cleartextText, (New-Object System.Text.UTF8Encoding($false)))
    Write-OK 'build.gradle.kts 已放开 release 明文流量'
}

# ------------------------------------------------------------
#  Step 3b: 屏幕常亮（Activity 侧）
# ------------------------------------------------------------

Write-Step '3b' '注入屏幕常亮标志...'

# ndk_context 里只有 ApplicationContext，Rust 侧拿不到 Window（会抛 NoSuchMethodError 闪退），
# 所以常亮改在 Activity 上挂 FLAG_KEEP_SCREEN_ON。gen\android 是生成物、重建会丢，
# 这里按标记幂等注入，重复运行不会叠加。
$mainActivity = Get-ChildItem (Join-Path $genAndroid 'app/src/main/java') -Recurse -Filter 'MainActivity.kt' -File -ErrorAction SilentlyContinue |
    Select-Object -First 1

if (-not $mainActivity) {
    Write-Warn '找不到 MainActivity.kt，跳过常亮注入（App 不会崩，只是会自己锁屏）'
}
else {
    $activityText = Get-Content $mainActivity.FullName -Raw -Encoding utf8
    if ($activityText -match 'handeck-keep-screen-on') {
        Write-Note 'MainActivity.kt 已有常亮标志，跳过注入'
    }
    else {
        $anchor = 'super.onCreate(savedInstanceState)'
        $idxAnchor = $activityText.IndexOf($anchor)
        if ($idxAnchor -lt 0) {
            Write-Warn 'MainActivity.kt 结构不认识（找不到 super.onCreate），跳过常亮注入'
        }
        else {
            if ($activityText -notmatch 'import android\.view\.WindowManager') {
                $activityText = $activityText.Replace(
                    'import android.os.Bundle',
                    "import android.os.Bundle`nimport android.view.WindowManager"
                )
                # import 插进正文后所有索引都会后移，锚点必须重新定位。
                $idxAnchor = $activityText.IndexOf($anchor)
            }
            $keepScreenOn = "`n    // >>> handeck-keep-screen-on（打包资源\android-build.ps1 维护，勿手改）`n    // 当床头遥控器时不能锁屏；窗口不可见时系统自动忽略这个标志。`n    window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)`n    // <<< handeck-keep-screen-on"
            $activityText = $activityText.Insert($idxAnchor + $anchor.Length, $keepScreenOn)
            [System.IO.File]::WriteAllText($mainActivity.FullName, $activityText, (New-Object System.Text.UTF8Encoding($false)))
            Write-OK "常亮标志已注入 $($mainActivity.Name)"
        }
    }
}

# ------------------------------------------------------------
#  Step 3c: 开屏画面与中文应用名
# ------------------------------------------------------------

Write-Step '3c' '注入开屏画面与中文应用名...'

# gen\android 是生成物，重建后会丢，所以这里每次都写一遍（内容固定，幂等）：
#   res/values-zh/strings.xml         系统语言为中文时，桌面图标与任务卡显示「涵涵轻控」
#   res/drawable-nodpi/handeck_splash.png
#   res/drawable/handeck_splash_bg.xml
#   res/values/handeck_splash_colors.xml
#   values/themes.xml 与 values-night/themes.xml 的 windowBackground（带标记，只插一次）
$resDir = Join-Path $genAndroid 'app/src/main/res'
$splashSource = Join-Path $resRoot 'HanDesk-cilent-ico/start_jiemian.png'

if (-not (Test-Path $resDir)) {
    Write-Warn "找不到 res 目录，跳过开屏与应用名注入: $resDir"
}
else {
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)

    $zhStringsDir = Join-Path $resDir 'values-zh'
    New-Item -ItemType Directory -Force -Path $zhStringsDir | Out-Null
    $zhStrings = @"
<?xml version="1.0" encoding="utf-8"?>
<resources>
    <string name="app_name">涵涵轻控</string>
    <string name="main_activity_title">涵涵轻控</string>
</resources>
"@
    [System.IO.File]::WriteAllText((Join-Path $zhStringsDir 'strings.xml'), $zhStrings + "`n", $utf8NoBom)
    Write-OK '中文系统应用名: 涵涵轻控'

    $splashOk = $false
    if (Test-Path $splashSource) {
        $splashDir = Join-Path $resDir 'drawable-nodpi'
        New-Item -ItemType Directory -Force -Path $splashDir | Out-Null
        Copy-Item $splashSource (Join-Path $splashDir 'handeck_splash.png') -Force
        $splashOk = $true
    }
    else {
        Write-Warn "找不到开屏图，跳过原生开屏: $splashSource"
    }

    if ($splashOk) {
        New-Item -ItemType Directory -Force -Path (Join-Path $resDir 'drawable') | Out-Null

        # 图片是透明底 + 居中 logo：先用品牌底色铺满窗口，再把原图按原尺寸居中。
        # 不用 gravity=fill：1080x1920 拉到 9:20 屏幕会把圆形 logo 拉成椭圆。
        $splashLayer = @"
<?xml version="1.0" encoding="utf-8"?>
<layer-list xmlns:android="http://schemas.android.com/apk/res/android">
    <item android:drawable="@color/handeck_splash_bg" />
    <item>
        <bitmap android:src="@drawable/handeck_splash" android:gravity="center" />
    </item>
</layer-list>
"@
        [System.IO.File]::WriteAllText((Join-Path $resDir 'drawable/handeck_splash_bg.xml'), $splashLayer + "`n", $utf8NoBom)

        $splashColor = @"
<?xml version="1.0" encoding="utf-8"?>
<resources>
    <color name="handeck_splash_bg">#F5F6F8</color>
</resources>
"@
        [System.IO.File]::WriteAllText((Join-Path $resDir 'values/handeck_splash_colors.xml'), $splashColor + "`n", $utf8NoBom)

        # 系统深色时用同一张透明底 logo，只把窗口底色换成客户端的深色底；
        # 少了这一份，夜里冷启动会先闪一下白。
        $splashColorNight = @"
<?xml version="1.0" encoding="utf-8"?>
<resources>
    <color name="handeck_splash_bg">#0E1013</color>
</resources>
"@
        New-Item -ItemType Directory -Force -Path (Join-Path $resDir 'values-night') | Out-Null
        [System.IO.File]::WriteAllText((Join-Path $resDir 'values-night/handeck_splash_colors.xml'), $splashColorNight + "`n", $utf8NoBom)

        foreach ($themePath in @((Join-Path $resDir 'values/themes.xml'), (Join-Path $resDir 'values-night/themes.xml'))) {
            if (-not (Test-Path $themePath)) { continue }
            $themeText = Get-Content $themePath -Raw -Encoding utf8
            if ($themeText -match 'handeck-splash') {
                Write-Note "$($themePath.Substring($resDir.Length + 1)) 已挂开屏背景"
                continue
            }
            $anchor = '<style name="Theme.handeck_client"'
            $anchorIndex = $themeText.IndexOf($anchor)
            if ($anchorIndex -lt 0) {
                Write-Warn "$($themePath.Substring($resDir.Length + 1)) 结构不认识，跳过开屏背景"
                continue
            }
            $tagEnd = $themeText.IndexOf('>', $anchorIndex)
            if ($tagEnd -lt 0) { continue }
            $item = "`n        <!-- >>> handeck-splash（打包资源\android-build.ps1 维护，勿手改） -->`n        <item name=`"android:windowBackground`">@drawable/handeck_splash_bg</item>`n        <!-- <<< handeck-splash -->"
            $themeText = $themeText.Insert($tagEnd + 1, $item)
            [System.IO.File]::WriteAllText($themePath, $themeText, $utf8NoBom)
            Write-OK "$($themePath.Substring($resDir.Length + 1)) 已挂开屏背景"
        }
    }
}

# ------------------------------------------------------------
#  Step 4: rust target
# ------------------------------------------------------------

Write-Step '4' '检查 Rust 交叉编译目标...'

$targets = $Target.Split(',') | ForEach-Object { $_.Trim() } | Where-Object { $_ }
foreach ($abi in $targets) {
    if (-not $abiMap.ContainsKey($abi)) {
        Write-Err "不认识的 ABI: '$abi'（可选 $($abiMap.Keys -join ' / ')）"
        exit 1
    }
}

$installedTargets = @()
$rustup = Get-Command 'rustup' -ErrorAction SilentlyContinue
if ($rustup) {
    $installedTargets = @(& $rustup.Source target list --installed 2>&1)
}

foreach ($abi in $targets) {
    $triple = $abiMap[$abi]
    if ($installedTargets -notcontains $triple) {
        Write-Err "未安装 rust target: $triple"
        Write-Note "安装: rustup target add $triple"
        exit 1
    }
    Write-OK $triple
}

# ------------------------------------------------------------
#  Step 5: 构建
# ------------------------------------------------------------

$buildMode = if ($Debug) { 'debug' } else { 'release' }
Write-Step '5' "构建 APK（$buildMode，$($targets -join ', ')）..."

Push-Location $clientRoot
try {
    foreach ($abi in $targets) {
        Write-Note "tauri android build --apk --target $abi$(if ($Debug) { ' --debug' })"

        $buildArgs = @('android', 'build', '--apk', '--target', $abi)
        if ($Debug) { $buildArgs += '--debug' }

        & $tauriCli @buildArgs
        if ($LASTEXITCODE -ne 0) { throw "tauri android build 失败（$abi，退出码 $LASTEXITCODE）" }
    }
}
catch {
    Write-Err "$_"
    Write-Note '首次构建要下载 gradle 依赖并编译 Rust，10 分钟以上很正常；失败详情看上面的 gradle 输出'
    exit 1
}
finally {
    Pop-Location
}

$apkRoot = Join-Path $genAndroid 'app/build/outputs/apk'
if (-not (Test-Path $apkRoot)) {
    Write-Err "找不到 APK 输出目录: $apkRoot"
    exit 1
}

# 按 ABI 找最新产物：<abi>/<mode>/app-<abi>-<mode>.apk 或 universal 变体。
$found = @()
foreach ($abi in $targets) {
    $candidates = Get-ChildItem $apkRoot -Recurse -Filter "*.apk" -File -ErrorAction SilentlyContinue |
        Where-Object { $_.FullName -match [regex]::Escape("\$abi\") } |
        Sort-Object LastWriteTime -Descending
    if (-not $candidates) {
        # universal 变体：ABI 名不在路径里，退回按时间取最新的非 universal-debug 包。
        $candidates = Get-ChildItem $apkRoot -Recurse -Filter "*-$buildMode.apk" -File -ErrorAction SilentlyContinue |
            Sort-Object LastWriteTime -Descending
    }
    if (-not $candidates) {
        Write-Err "没有找到 $abi 的 $buildMode APK"
        exit 1
    }
    $found += [pscustomobject]@{ Abi = $abi; Path = $candidates[0].FullName }
}

Write-OK "构建完成（$([math]::Round(((Get-Date) - $buildStart).TotalMinutes, 1)) 分钟）"

# ------------------------------------------------------------
#  Step 6: 归档
# ------------------------------------------------------------

if ($NoCopy) {
    Write-Step '6' '跳过归档'
    foreach ($item in $found) { Write-Note "$($item.Abi): $($item.Path)" }
}
else {
    Write-Step '6' '归档到 dist\packages...'
    New-Item -ItemType Directory -Force -Path $packages | Out-Null

    foreach ($item in $found) {
        if ($Debug) {
            $destName = "HanDeck-$currentVersion-$($item.Abi)-debug.apk"
        }
        else {
            $destName = "app-$($abiAndroidName[$item.Abi])-release.apk"
        }
        $destPath = Join-Path $packages $destName
        Copy-Item $item.Path $destPath -Force
        Write-OK "$destName（$(Format-Size (Get-Item $destPath).Length)）"
    }
}

# ------------------------------------------------------------
#  完成
# ------------------------------------------------------------

Write-Host ""
Write-Host "  ========================================" -ForegroundColor Green
Write-Host "   构建完成！"                             -ForegroundColor Green
Write-Host "  ========================================" -ForegroundColor Green
Write-Host ""
Write-Host "  包名:       com.handeck.app" -ForegroundColor Cyan
Write-Host "  版本:       $currentVersion（versionCode $computedCode）" -ForegroundColor Cyan
Write-Host "  签名:       $(if ($Debug) { 'debug 自签名' } else { 'upload-keystore.jks / alias upload' })" -ForegroundColor Cyan
Write-Host ""
Write-Host "  覆盖升级要求：包名一致、同一把签名、versionCode 更大。换签名或降版本都会被系统拒绝安装。" -ForegroundColor DarkGray
Write-Host "  安装到手机: adb install -r <apk>" -ForegroundColor DarkGray
Write-Host ""
