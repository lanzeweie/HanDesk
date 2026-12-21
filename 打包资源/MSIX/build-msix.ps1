<#
.SYNOPSIS
    HanDeck MSIX 打包：把绿色包目录重新封装成 MSIX。

.DESCRIPTION
    只读 ..\dist\win-x64\HanDeck（由 ..\windows-build.ps1 产出），
    写本目录的 build-msix\ 与 ..\dist\packages，不改动上游产物。

    不传证书时自动生成（或复用）自签名证书并签名，同时导出 .cer 到 packages。
    拿到 .cer 的人先导入「受信任的根证书颁发机构」，再双击 .msix 即可安装。

    版本号默认读 server\config\store.py 的 SERVER_VERSION。MSIX 只接受四段式且
    Revision 必须为 0（商店规则），多出来的段会被丢掉。

    运行数据由服务端写入 %LOCALAPPDATA%\HanDeck。

.PARAMETER Version
    覆盖版本号；不传则读 SERVER_VERSION。

.PARAMETER Publisher
    覆盖 Identity Publisher（形如 CN=GUID 或 CN=HanDeck）。
    正式上架必须用 Partner Center 分配的值，且与签名证书 Subject 完全一致。

.PARAMETER PackageName
    覆盖 Identity Name，默认读取清单模板。

.PARAMETER PfxPath
    用指定的 .pfx 签名。不传则走自签名。

.PARAMETER PfxPassword
    .pfx 密码。也可用环境变量 MSIX_PFX_PASSWORD。

.PARAMETER CertificateThumbprint
    用 CurrentUser\My 里已有证书的指纹签名。

.PARAMETER CreateTestCertificate
    已并入默认行为，传不传都一样。

.PARAMETER SkipVfs
    复用 build-msix\VFS，不重新复制上游产物（只改了清单/图标时用）。

.PARAMETER NoInstallPrompt
    打包完不询问是否安装到本机。

.EXAMPLE
    pwsh .\build-msix.ps1
    pwsh .\build-msix.ps1 -SkipVfs -NoInstallPrompt
#>

param(
    [string]$Version               = '',
    [string]$Publisher             = '',
    [string]$PackageName           = '',
    [string]$PfxPath               = '',
    [string]$PfxPassword           = '',
    [string]$CertificateThumbprint = '',
    [switch]$CreateTestCertificate,
    [switch]$SkipVfs,
    [switch]$NoInstallPrompt
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

# ------------------------------------------------------------
#  路径
# ------------------------------------------------------------

$msixDir     = $PSScriptRoot                                   # 打包资源\MSIX
$resRoot     = Split-Path -Parent $msixDir                      # 打包资源
$repoRoot    = Split-Path -Parent $resRoot                      # 仓库根
$storePy     = Join-Path $repoRoot 'server/config/store.py'
$buildDir    = Join-Path $msixDir 'build-msix'
$vfsDir      = Join-Path $buildDir 'VFS'
$payloadDir  = Join-Path $vfsDir 'ProgramFilesX64/HanDeck'
$assetsDir   = Join-Path $buildDir 'Assets'
$iconDir     = Join-Path $resRoot 'HanDesk-ico'                   # 上游图标源（含商店全套命名）
$stageDir    = Join-Path $resRoot 'dist/win-x64/HanDeck'
$packagesDir = Join-Path $resRoot 'dist/packages'
$manifestTpl = Join-Path $msixDir 'AppxManifest.xml'
$priConfig   = Join-Path $msixDir 'priconfig.xml'
$guiExe      = 'HanDeckServer.exe'
$requiredFiles = @($guiExe, 'assets/handeck.ico', 'editor/static/index.html')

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

# ------------------------------------------------------------
#  版本号
# ------------------------------------------------------------

function Get-ProductVersion {
    param([string]$Path)
    if (-not (Test-Path $Path)) { return $null }
    $match = Select-String -LiteralPath $Path -Pattern 'SERVER_VERSION\s*=\s*"([^"]+)"' |
        Select-Object -First 1
    if (-not $match) { return $null }
    return $match.Matches[0].Groups[1].Value.Trim()
}

# 1.2.3 → 1.2.3.0；1.2.3.4 → 1.2.3.0（MSIX 要求 Revision=0）。
function ConvertTo-MsixVersion {
    param([string]$Value)

    $clean = ($Value.Trim() -replace '^[vV]', '') -replace '[-+].*$', ''
    if (-not $clean) { throw "版本号为空，无法生成 MSIX 版本" }

    $parts = $clean.Split('.')
    $nums = @('0', '0', '0')
    for ($i = 0; $i -lt [math]::Min(3, $parts.Count); $i++) {
        $n = 0
        if (-not [int]::TryParse($parts[$i], [ref]$n) -or $n -lt 0) {
            throw "版本号段不合法: '$($parts[$i])'（原始值 '$Value'）"
        }
        # 每段是 UInt16，超出会让 makeappx 拒绝整包。
        if ($n -gt 65535) { $n = 65535 }
        $nums[$i] = "$n"
    }
    return ($nums -join '.') + '.0'
}

# ------------------------------------------------------------
#  Windows SDK 工具定位
# ------------------------------------------------------------

# SDK 不一定装在系统盘：优先问注册表记录的 KitsRoot10，再退回 Program Files。
function Get-KitRoots {
    $roots = @()

    $envSdk = $env:WindowsSdkDir
    if ($envSdk -and (Test-Path $envSdk)) { $roots += $envSdk.TrimEnd('\') }

    foreach ($key in @('HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows Kits\Installed Roots',
                       'HKLM:\SOFTWARE\Microsoft\Windows Kits\Installed Roots')) {
        if (Test-Path $key) {
            $kits = (Get-ItemProperty $key -ErrorAction SilentlyContinue).KitsRoot10
            if ($kits -and (Test-Path $kits)) { $roots += $kits.TrimEnd('\') }
        }
    }

    foreach ($envName in @('ProgramFiles(x86)', 'ProgramFiles')) {
        $base = [Environment]::GetEnvironmentVariable($envName)
        if ($base) {
            $kit = Join-Path $base 'Windows Kits\10'
            if (Test-Path $kit) { $roots += $kit }
        }
    }

    return @($roots | Select-Object -Unique)
}

function Resolve-SdkTool {
    param([string]$Name)

    $cmd = Get-Command "$Name.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($cmd) { return $cmd.Source }

    foreach ($kit in (Get-KitRoots)) {
        # makeappx / signtool 归在 App Certification Kit 下，makepri 在 bin\<ver>\x64。
        $direct = Join-Path $kit "App Certification Kit\$Name.exe"
        if (Test-Path $direct) { return $direct }

        $binDir = Join-Path $kit 'bin'
        if (Test-Path $binDir) {
            $versions = Get-ChildItem $binDir -Directory -ErrorAction SilentlyContinue |
                Where-Object { $_.Name -match '^\d+(\.\d+)+$' } |
                Sort-Object { [version]$_.Name } -Descending
            foreach ($v in $versions) {
                $candidate = Join-Path $v.FullName "x64\$Name.exe"
                if (Test-Path $candidate) { return $candidate }
            }
        }
    }
    return $null
}

# ------------------------------------------------------------
#  清单生成
# ------------------------------------------------------------

function Write-PackageManifest {
    param(
        [string]$TemplatePath,
        [string]$OutputPath,
        [string]$Name,
        [string]$PublisherValue,
        [string]$Version4
    )

    [xml]$doc = Get-Content -LiteralPath $TemplatePath -Raw -Encoding utf8
    $identity = $doc.Package.Identity
    if (-not $identity) { throw "清单模板缺少 Identity 节点: $TemplatePath" }

    $identity.Name      = $Name
    $identity.Publisher = $PublisherValue
    $identity.Version   = $Version4

    $settings = New-Object System.Xml.XmlWriterSettings
    $settings.Encoding    = New-Object System.Text.UTF8Encoding($false)
    $settings.Indent      = $true
    $settings.IndentChars = '  '

    $writer = [System.Xml.XmlWriter]::Create($OutputPath, $settings)
    try { $doc.Save($writer) } finally { $writer.Dispose() }
}

# ------------------------------------------------------------
#  横幅
# ------------------------------------------------------------

Write-Host ""
Write-Host "  ========================================" -ForegroundColor Yellow
Write-Host "   HanDeck MSIX 打包"                        -ForegroundColor Yellow
Write-Host "  ========================================" -ForegroundColor Yellow
Write-Host ""
Write-Note "上游产物: 打包资源\dist\win-x64\HanDeck（先跑 ..\windows-build.ps1 -NoInstaller）"
Write-Note "输出:     打包资源\dist\packages\HanDeck-<ver>-win-x64.msix"

# ------------------------------------------------------------
#  1/9 版本号
# ------------------------------------------------------------

Write-Step '1/9' '确定版本号...'

$projectVersion = Get-ProductVersion $storePy
if (-not $projectVersion) {
    Write-Err "无法从 $storePy 读取 SERVER_VERSION"
    exit 1
}

if (-not $Version) { $Version = $projectVersion }
if ($Version -notmatch '^[vV]?\d+(\.\d+){0,3}([-+][0-9A-Za-z.+-]+)?$') {
    throw "版本号格式不合法: '$Version'"
}
$ver4 = ConvertTo-MsixVersion $Version
Write-OK "版本 $Version → MSIX $ver4"

# ------------------------------------------------------------
#  2/9 清单模板与身份信息
# ------------------------------------------------------------

Write-Step '2/9' '读取清单模板...'

if (-not (Test-Path $manifestTpl)) {
    Write-Err "找不到清单模板: $manifestTpl"
    exit 1
}

[xml]$template = Get-Content -LiteralPath $manifestTpl -Raw -Encoding utf8
$effectiveName      = if ($PackageName) { $PackageName } else { $template.Package.Identity.Name }
$effectivePublisher = if ($Publisher)   { $Publisher }   else { $template.Package.Identity.Publisher }

if ($effectiveName -notmatch '^[A-Za-z0-9](?:[A-Za-z0-9.-]{1,48})[A-Za-z0-9]$') {
    Write-Err "包名不合法: '$effectiveName'（只允许字母、数字、点和横线，3-50 字符）"
    exit 1
}
if ($effectivePublisher -notmatch '^CN=') {
    Write-Err "Publisher 必须是以 CN= 开头的证书主题: '$effectivePublisher'"
    exit 1
}

Write-OK "包名      $effectiveName"
Write-OK "发布者    $effectivePublisher"

# ------------------------------------------------------------
#  3/9 前置工具
# ------------------------------------------------------------

Write-Step '3/9' '检查 Windows SDK 工具...'

$makeappx = Resolve-SdkTool 'makeappx'
$makepri  = Resolve-SdkTool 'makepri'

if (-not $makeappx -or -not $makepri) {
    Write-Err '找不到 makeappx.exe / makepri.exe'
    Write-Note '需要 Windows 10/11 SDK：winget install --id Microsoft.WindowsSDK.10.0.26100'
    Write-Note '脚本也会自动搜 Windows Kits\10\bin\<版本>\x64'
    exit 1
}
Write-OK "makeappx  $makeappx"
Write-OK "makepri   $makepri"

# ------------------------------------------------------------
#  4/9 上游产物
# ------------------------------------------------------------

Write-Step '4/9' '检查上游绿色包目录...'

if ($SkipVfs) {
    Write-Note '跳过上游检查（-SkipVfs）：下面直接校验 build-msix\VFS'
}
else {
    Write-OK "上游目录  $stageDir"
}

$payloadSource = if ($SkipVfs) { $payloadDir } else { $stageDir }
foreach ($requiredFile in $requiredFiles) {
    if (-not (Test-Path -LiteralPath (Join-Path $payloadSource $requiredFile) -PathType Leaf)) {
        throw "目录包缺少 $requiredFile ($payloadSource)"
    }
}

# ------------------------------------------------------------
#  5/9 组装包目录（清单 + 图标 + VFS）
# ------------------------------------------------------------

Write-Step '5/9' '组装包目录...'

New-Item -ItemType Directory -Force -Path $buildDir | Out-Null

if ($SkipVfs) {
    Write-Note '复用 build-msix\VFS（-SkipVfs）'
}
else {
    if (Test-Path $vfsDir) {
        try {
            Remove-Item -LiteralPath $vfsDir -Recurse -Force
        }
        catch {
            Write-Err "删除 build-msix\VFS 失败（文件被占用？先退出 HanDeck）：$_"
            exit 1
        }
    }
    New-Item -ItemType Directory -Force -Path $payloadDir | Out-Null

    # robocopy 退出码 0-7 都算成功；8 以上才是真失败。
    & robocopy $stageDir $payloadDir /E /R:2 /W:2 /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) {
        Write-Err "复制上游产物失败（robocopy 退出码 $LASTEXITCODE）"
        exit 1
    }
    Write-Note "VFS 复制完成（$(Format-Size ((Get-ChildItem $vfsDir -Recurse -File | Measure-Object Length -Sum).Sum))）"
}

# 复制清单使用的商店图标及其 scale / targetsize 变体。
if (-not (Test-Path $iconDir)) {
    Write-Err "缺少图标素材目录: $iconDir"
    exit 1
}

if (Test-Path $assetsDir) { Remove-Item -LiteralPath $assetsDir -Recurse -Force }
New-Item -ItemType Directory -Force -Path $assetsDir | Out-Null

# 只取商店命名的素材（ZDSERVER-* / StoreLogo*），原图与尺寸池不进包。
$iconFiles = Get-ChildItem $iconDir -File -Filter '*.png' |
    Where-Object { $_.Name -like 'ZDSERVER-*' -or $_.Name -like 'StoreLogo*' }
if (-not $iconFiles) {
    Write-Err "$iconDir 里没有商店图标（ZDSERVER-* / StoreLogo*）"
    exit 1
}
Copy-Item $iconFiles.FullName $assetsDir -Force
Write-Note "图标 $($iconFiles.Count) 个"

# 清单引用的基础图标（不带 scale / targetsize 后缀）必须存在。
$requiredAssets = @(
    'StoreLogo.png',
    'ZDSERVER-Square44x44Logo.png',
    'ZDSERVER-Square71x71Logo.png',
    'ZDSERVER-Square150x150Logo.png',
    'ZDSERVER-Square310x310Logo.png',
    'ZDSERVER-Wide310x150Logo.png'
)
$missingAssets = $requiredAssets | Where-Object { -not (Test-Path (Join-Path $assetsDir $_)) }
if ($missingAssets) {
    Write-Err "缺少清单引用的图标: $($missingAssets -join ', ')"
    exit 1
}
Write-OK 'Assets 就绪'

# 语言资源：清单里的 DisplayName 写的是 ms-resource:AppDisplayName，
# 中文系统显示「涵涵轻控」，其它语言回落 HanDeck。resw 由下面的 makepri 编进 resources.pri。
$resourcesSrc = Join-Path $msixDir 'Resources'
$resourcesDir = Join-Path $buildDir 'Resources'

if (-not (Test-Path $resourcesSrc)) {
    Write-Err "缺少语言资源目录: $resourcesSrc"
    exit 1
}
if (Test-Path $resourcesDir) { Remove-Item -LiteralPath $resourcesDir -Recurse -Force }
New-Item -ItemType Directory -Force -Path $resourcesDir | Out-Null
Copy-Item (Join-Path $resourcesSrc '*') $resourcesDir -Recurse -Force
$reswFiles = @(Get-ChildItem $resourcesDir -Recurse -File -Filter '*.resw')
if (-not $reswFiles) {
    Write-Err "$resourcesSrc 里没有 .resw（显示名会解析不出来）"
    exit 1
}
Write-OK "语言资源 $($reswFiles.Count) 份"

$manifestOut = Join-Path $buildDir 'AppxManifest.xml'
Write-PackageManifest -TemplatePath $manifestTpl -OutputPath $manifestOut `
    -Name $effectiveName -PublisherValue $effectivePublisher -Version4 $ver4
Write-OK "AppxManifest.xml 已生成（Version $ver4）"

# ------------------------------------------------------------
#  6/9 resources.pri
# ------------------------------------------------------------

Write-Step '6/9' '生成 resources.pri...'

if (-not (Test-Path $priConfig)) {
    Write-Err "找不到 priconfig 模板: $priConfig"
    exit 1
}

# 清除旧版构建留下的分片，本次只生成一个包含所有图标尺寸的 resources.pri。
Get-ChildItem $buildDir -Filter 'resources*.pri' -File -ErrorAction SilentlyContinue | Remove-Item -Force

$priOutput = Join-Path $buildDir 'resources.pri'
$priLog    = Join-Path $msixDir "handeck-makepri-$PID.log"
$resourceList = Join-Path $buildDir 'Assets.resfiles'
# makepri 只索引清单里列出的文件：图标各尺寸 + 两份语言 resw，其余文件一概不进 resources.pri。
$resourceEntries = @($iconFiles | ForEach-Object { "Assets\$($_.Name)" })
foreach ($resw in (Get-ChildItem $resourcesDir -Recurse -File -Filter '*.resw')) {
    $resourceEntries += $resw.FullName.Substring($buildDir.Length).TrimStart('\')
}
$resourceEntries | Set-Content -LiteralPath $resourceList -Encoding utf8

# makepri 的控制台输出是 UTF-16：不切 OutputEncoding 读回来就是一串带空格的乱码。
$prevOutEncoding = [Console]::OutputEncoding
try {
    [Console]::OutputEncoding = [System.Text.Encoding]::Unicode
    & $makepri new /pr $buildDir /cf $priConfig /of $priOutput /o 2>&1 |
        Out-File -FilePath $priLog -Encoding utf8
}
finally {
    [Console]::OutputEncoding = $prevOutEncoding
    Remove-Item -LiteralPath $resourceList -Force
}

if ($LASTEXITCODE -ne 0) {
    Write-Err "makepri 失败（退出码 $LASTEXITCODE）"
    Get-Content $priLog -Tail 40 -ErrorAction SilentlyContinue | ForEach-Object { Write-Note $_ }
    Write-Note "完整日志: $priLog"
    exit 1
}

$altFormLine = Get-Content $priLog -ErrorAction SilentlyContinue |
    Where-Object { $_ -match 'AlternateForm Qualifiers' } |
    Select-Object -First 1
if ($altFormLine) { Write-Note $altFormLine.Trim() }
Remove-Item $priLog -Force -ErrorAction SilentlyContinue
Write-OK "resources.pri $(Format-Size ((Get-Item $priOutput).Length))"

# ------------------------------------------------------------
#  7/9 打包
# ------------------------------------------------------------

Write-Step '7/9' '打包 MSIX...'

New-Item -ItemType Directory -Force -Path $packagesDir | Out-Null
$msixPath = Join-Path $packagesDir "HanDeck-$Version-win-x64.msix"
$pendingMsix = Join-Path $packagesDir "HanDeck-$Version-$PID.pending.msix"

# makeappx 会逐个文件刷日志，几百行没有阅读价值：吞进临时日志，失败才回吐。
$packLog = Join-Path $msixDir "handeck-makeappx-$PID.log"
& $makeappx pack /d $buildDir /p $pendingMsix /o 2>&1 | Out-File -FilePath $packLog -Encoding utf8
if ($LASTEXITCODE -ne 0) {
    Write-Err "makeappx 打包失败（退出码 $LASTEXITCODE）"
    Get-Content $packLog -Tail 40 -ErrorAction SilentlyContinue | ForEach-Object { Write-Note $_ }
    Write-Note "完整日志: $packLog"
    exit 1
}
Remove-Item $packLog -Force -ErrorAction SilentlyContinue
Write-OK "MSIX 打包完成（$(Format-Size ((Get-Item $pendingMsix).Length))）"

# ------------------------------------------------------------
#  8/9 签名
# ------------------------------------------------------------

Write-Step '8/9' '签名...'

# 没指定证书就自动走自签名，不再产出未签名包。
$autoSign    = (-not $PfxPath) -and (-not $CertificateThumbprint)
$thumbprint  = $CertificateThumbprint
$signingHint = ''

if ($autoSign) {
    # 同一 Publisher 下常常躺着好几张（不同产品各建过一张）。按到期时间取最晚的，
    # 避免捡到快过期的旧证书；选中哪张会打印出来。
    $cert = Get-ChildItem 'Cert:\CurrentUser\My' -CodeSigningCert -ErrorAction SilentlyContinue |
        Where-Object { $_.Subject -eq $effectivePublisher -and $_.HasPrivateKey } |
        Sort-Object NotAfter -Descending |
        Select-Object -First 1

    if (-not $cert) {
        Write-Note '创建自签名测试证书...'
        $cert = New-SelfSignedCertificate `
            -Type Custom `
            -Subject $effectivePublisher `
            -KeyUsage DigitalSignature `
            -FriendlyName 'HanDeck MSIX (test)' `
            -CertStoreLocation 'Cert:\CurrentUser\My' `
            -TextExtension @('2.5.29.37={text}1.3.6.1.5.5.7.3.3') `
            -NotAfter (Get-Date).AddYears(1)
    }
    else {
        $certLabel = if ($cert.FriendlyName) { $cert.FriendlyName } else { '(无友好名)' }
        Write-Note "复用已有证书: $certLabel $($cert.Thumbprint)，到期 $($cert.NotAfter.ToString('yyyy-MM-dd'))"
    }

    $thumbprint  = $cert.Thumbprint
    $cerPath     = Join-Path $packagesDir "HanDeck-test-$ver4.cer"
    Export-Certificate -Cert $cert -FilePath $cerPath -Type CERT -Force | Out-Null
    Write-OK "测试证书: $cerPath"
    $signingHint = $cerPath
}

$hasSigningInput = (-not $autoSign) -and ($PfxPath -ne '' -or $thumbprint -ne '')

if ($autoSign -or $hasSigningInput) {
    $signtool = Resolve-SdkTool 'signtool'
    if (-not $signtool) {
        throw '找不到 signtool.exe，签名失败'
    }
    else {
        $signArgs = @('sign', '/fd', 'SHA256', '/a')

        if ($PfxPath) {
            if (-not (Test-Path -LiteralPath $PfxPath)) {
                Write-Err "找不到 .pfx: $PfxPath"
                exit 1
            }
            $signArgs += @('/f', (Resolve-Path -LiteralPath $PfxPath).ProviderPath)

            $effectivePwd = if ($PfxPassword) { $PfxPassword } else { $env:MSIX_PFX_PASSWORD }
            if ($effectivePwd) { $signArgs += @('/p', $effectivePwd) }
        }
        else {
            $signArgs += @('/sha1', $thumbprint)
        }

        $signArgs += $pendingMsix
        & $signtool @signArgs
        if ($LASTEXITCODE -ne 0) {
            Write-Err "signtool 签名失败（退出码 $LASTEXITCODE）"
            Write-Note '证书 Subject 必须与清单 Publisher 完全一致，否则签名会被拒绝'
            exit 1
        }
        Write-OK '签名完成'
    }
}

Move-Item -LiteralPath $pendingMsix -Destination $msixPath -Force

# ------------------------------------------------------------
#  9/9 汇总
# ------------------------------------------------------------

Write-Step '9/9' '完成'

Write-Host ""
Write-Host "  ========================================" -ForegroundColor Green
Write-Host "   MSIX 已生成"                              -ForegroundColor Green
Write-Host "  ========================================" -ForegroundColor Green
Write-Host ""
Write-Host "  包文件: $msixPath" -ForegroundColor White
if ($signingHint) { Write-Host "  证书:   $signingHint" -ForegroundColor White }
Write-Host ""
Write-Host "  分发给测试人员：" -ForegroundColor Cyan
Write-Host "    1. 把 .cer 和 .msix 一起发给对方" -ForegroundColor White
Write-Host "    2. 对方双击 .cer → 安装到「受信任的根证书颁发机构」" -ForegroundColor White
Write-Host "    3. 然后双击 .msix 安装" -ForegroundColor White
Write-Host ""

# ------------------------------------------------------------
#  本机安装（询问）
# ------------------------------------------------------------

if ($NoInstallPrompt) {
    Write-Note '已跳过本机安装询问（-NoInstallPrompt）'
    exit 0
}

$installAnswer = Read-Host "  是否立即安装到本机？(y/N)"
if ($installAnswer -notmatch '^[yY]') {
    Write-Host "  已跳过安装" -ForegroundColor DarkGray
    exit 0
}

Write-Host ""
Write-Host "  [安装] 正在部署应用..." -ForegroundColor Cyan
Write-Host "  $('-' * 50)" -ForegroundColor DarkGray

try {
    # 本机安装前先把证书写进根存储，否则自签名包过不了信任链校验。
    if ($signingHint) {
        Import-Certificate -FilePath $signingHint -CertStoreLocation 'Cert:\CurrentUser\Root' | Out-Null
    }
    Add-AppxPackage -Path $msixPath -ErrorAction Stop
    Write-OK '已安装（签名包）'
    Write-Note '在开始菜单搜索 HanDeck 启动'
}
catch {
    Write-Err "安装失败: $_"
    Write-Note '签名包要求签名证书在「受信任的根证书颁发机构」里'
    Write-Note "手动安装: Add-AppxPackage -Path `"$msixPath`""
    exit 1
}
