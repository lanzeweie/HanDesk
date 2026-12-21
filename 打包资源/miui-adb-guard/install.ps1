<#
.SYNOPSIS
    重装 MIUI ADB Guard 模块（重刷系统、模块丢失、或改了 service.sh 之后用）。

.DESCRIPTION
    把同目录的 module.prop + service.sh 打成 Magisk 模块 zip，推到手机上用
    `magisk --install-module` 安装。装完需要重启手机才会由 Magisk 自动拉起。

    装完之后手机侧的效果：
      - persist.security.adbinput = 1   （USB 调试（安全设置），input/tap 可用）
      - persist.security.adbinstall = 1 （USB 安装）
      - persist.adb.tcp.port = 5555     （无线调试固定端口）
      - 手机管家 XML：security_adb_install_enable=true、安装拦截弹窗关闭
      - service.sh 每 20 秒守护一次，被手动关掉会自动抢回

.PARAMETER Serial
    多设备时指定 adb 序列号；不传就用第一个在线设备。

.EXAMPLE
    .\install.ps1
    .\install.ps1 -Serial 7ed77eb7
#>

param(
    [string]$Serial = ''
)

$ErrorActionPreference = 'Stop'

$here = $PSScriptRoot
$zip  = Join-Path $env:TEMP 'miui_adb_guard.zip'
$staging = Join-Path $env:TEMP 'miui_adb_guard_pack'

# 只打这两个文件，别把 install.ps1 自己塞进去。
if (Test-Path $staging) { Remove-Item $staging -Recurse -Force }
New-Item -ItemType Directory -Force -Path $staging | Out-Null
Copy-Item (Join-Path $here 'module.prop') $staging -Force
Copy-Item (Join-Path $here 'service.sh') $staging -Force

if (Test-Path $zip) { Remove-Item $zip -Force }
Compress-Archive -Path (Join-Path $staging '*') -DestinationPath $zip
Write-Host "  模块包: $zip ($((Get-Item $zip).Length) 字节)"

if (-not $Serial) {
    $devices = (& adb devices) 2>$null | Where-Object { $_ -match '\bdevice\b' } | ForEach-Object { ($_ -split '\s+')[0] }
    if (-not $devices) {
        Write-Host '  没有在线设备，先跑 adb-wifi-connect.ps1' -ForegroundColor Yellow
        exit 1
    }
    $Serial = @($devices)[0]
}

# /sdcard 在锁屏（FBE 未解密）时不可写，统一走 /data/local/tmp。
$remote = '/data/local/tmp/miui_adb_guard.zip'
& adb -s $Serial push $zip $remote 2>&1 | Select-Object -Last 1
& adb -s $Serial shell "su -c 'magisk --install-module $remote'" 2>&1 | ForEach-Object { $_ }
& adb -s $Serial shell "su -c 'rm -f $remote'" 2>&1 | Out-Null

Write-Host ''
Write-Host '  装完了。重启手机生效：adb -s ' -NoNewline
Write-Host "$Serial reboot" -ForegroundColor Cyan
Write-Host '  重启后连回来：.\adb-wifi-connect.ps1' -ForegroundColor DarkGray
