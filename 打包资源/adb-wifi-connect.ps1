<#
.SYNOPSIS
    连上 Android 手机（USB / 无线都行），无线优先走固定的 5555 端口。

.DESCRIPTION
    手机的 adbd 被 MIUI ADB Guard 模块固定在 TCP 5555，所以正常情况下一条命令
    就能连上，不用管端口变不变。获取 IP 的优先级：

      1. -Ip 参数
      2. 上次成功连接的 IP（缓存文件）
      3. mDNS 广播的地址（_adb-tls-connect / _adb 服务）
      4. 当前 USB 设备的 wlan 地址

    拿到 IP 后先试 <ip>:5555，失败再试 mDNS 报出来的原始地址（随机端口兜底）。
    连接成功会把 IP 写回缓存，下次直接命中。

.PARAMETER Ip
    手机局域网 IP，例如 192.168.0.100。

.PARAMETER Serial
    有多台设备时只处理匹配这段文字的（mDNS 名字或 IP 片段）。

.PARAMETER Reconnect
    已经连着也强制断开重连。

.EXAMPLE
    .\adb-wifi-connect.ps1
    .\adb-wifi-connect.ps1 -Ip 192.168.0.100
    .\adb-wifi-connect.ps1 -Reconnect
#>

param(
    [string]$Ip = '',
    [string]$Serial = '',
    [switch]$Reconnect
)

$ErrorActionPreference = 'Stop'

$cacheDir  = Join-Path $env:LOCALAPPDATA 'HanDeckTools'
$cacheFile = Join-Path $cacheDir 'adb_last_ip.txt'
$fixedPort = 5555

function Get-DeviceList {
    $rows = @()
    foreach ($line in (& adb devices) 2>$null) {
        if ($line -match '^(\S+)\s+(\w+)$') {
            $rows += [pscustomobject]@{ Serial = $Matches[1]; State = $Matches[2] }
        }
    }
    return $rows
}

function Get-MdnsEntries {
    $entries = @()
    foreach ($line in (& adb mdns services) 2>$null) {
        if ($line -match '_adb[-\w.]*\._tcp\s+(\d{1,3}(?:\.\d{1,3}){3}):(\d+)') {
            $entries += [pscustomobject]@{ Ip = $Matches[1]; Port = [int]$Matches[2]; Endpoint = "$($Matches[1]):$($Matches[2])" }
        }
    }
    return $entries
}

function Get-UsbDeviceIp {
    param([string[]]$Serials)
    foreach ($serial in $Serials) {
        $route = (& adb -s $serial shell 'ip route' 2>$null) -join "`n"
        if ($route -match 'src\s+(\d{1,3}(?:\.\d{1,3}){3})') { return $Matches[1] }
    }
    return $null
}

# 手机换了 IP（DHCP）时，缓存和 mDNS 都会失效，最后靠扫本网段的 5555 端口兜底。
function Get-LanScanIps {
    $local = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
        Where-Object { $_.IPAddress -notmatch '^(127\.|169\.254\.)' -and $_.PrefixLength -le 24 } |
        Select-Object -First 1
    if (-not $local) { return @() }

    $prefix = ($local.IPAddress -split '\.')[0..2] -join '.'
    $self = $local.IPAddress

    $found = 1..254 | ForEach-Object -Parallel {
        $ip = "$using:prefix.$_"
        if ($ip -eq $using:self) { return }
        $client = New-Object System.Net.Sockets.TcpClient
        try {
            $task = $client.ConnectAsync($ip, 5555)
            if ($task.Wait(250) -and $client.Connected) { $ip }
        }
        catch { }
        finally { $client.Dispose() }
    } -ThrottleLimit 64

    return @($found | Where-Object { $_ })
}


function Save-Cache { param([string]$Value)
    if (-not $Value) { return }
    New-Item -ItemType Directory -Force -Path $cacheDir | Out-Null
    Set-Content -Path $cacheFile -Value $Value -Encoding utf8
}

function Read-Cache {
    if (Test-Path $cacheFile) {
        $v = (Get-Content $cacheFile -Raw -ErrorAction SilentlyContinue).Trim()
        if ($v) { return $v }
    }
    return $null
}

# adb server 没起来 mDNS 是空的
& adb start-server 2>&1 | Out-Null
Start-Sleep -Milliseconds 300

$devices = Get-DeviceList
$usbSerials = @($devices | Where-Object { $_.State -eq 'device' -and $_.Serial -notmatch ':\d+$' } | ForEach-Object { $_.Serial })
$tcpDevices = @($devices | Where-Object { $_.State -eq 'device' -and $_.Serial -match ':\d+$' })

# 已经有可用连接：USB 在就顺手把无线 5555 也拉起来，拔线后不用再跑一次
if (-not $Reconnect -and ($devices | Where-Object { $_.State -eq 'device' })) {
    $active = ($devices | Where-Object { $_.State -eq 'device' } | ForEach-Object { $_.Serial }) -join ', '
    Write-Host "  [已连接] $active" -ForegroundColor Green

    $tcpUp = $devices | Where-Object { $_.State -eq 'device' -and $_.Serial -match ':\d+$' }
    if ($tcpUp) {
        Save-Cache ($tcpUp[0].Serial -replace ':\d+$', '')
    }
    else {
        $usbIp = Get-UsbDeviceIp -Serials $usbSerials
        if ($usbIp) {
            $r = (& adb connect "${usbIp}:$fixedPort") 2>&1
            if ($r -match 'connected to') {
                Write-Host "  [已连上] ${usbIp}:$fixedPort" -ForegroundColor Green
                Save-Cache $usbIp
            }
        }
    }
    exit 0
}

$mdns = @()
for ($i = 0; $i -lt 5; $i++) {
    $mdns = Get-MdnsEntries
    if ($mdns.Count -gt 0) { break }
    Start-Sleep -Seconds 2
}

# IP 候选按优先级拼：参数 → mDNS（最新）→ 缓存 → USB
$candidates = New-Object System.Collections.Generic.List[string]
if ($Ip) { $candidates.Add($Ip) }
foreach ($m in $mdns) { if (-not $candidates.Contains($m.Ip)) { $candidates.Add($m.Ip) } }
$cached = Read-Cache
if ($cached -and -not $candidates.Contains($cached)) { $candidates.Add($cached) }
$usbIp = Get-UsbDeviceIp -Serials $usbSerials
if ($usbIp -and -not $candidates.Contains($usbIp)) { $candidates.Add($usbIp) }

if ($Serial) {
    $candidates = @($candidates | Where-Object { $_ -like "*$Serial*" })
    $mdns = @($mdns | Where-Object { $_.Endpoint -like "*$Serial*" -or $_.Ip -like "*$Serial*" })
}

$connected = $false

# 1) 固定端口
foreach ($candidate in $candidates) {
    $target = "${candidate}:$fixedPort"
    $state = ($devices | Where-Object { $_.Serial -eq $target }).State
    if ($state -eq 'device' -and -not $Reconnect) {
        Write-Host "  [已连接] $target" -ForegroundColor Green
        Save-Cache $candidate
        $connected = $true
        break
    }
    if ($Reconnect -and $state) { & adb disconnect $target 2>&1 | Out-Null }
    $result = (& adb connect $target) 2>&1
    if ($result -match 'connected to') {
        Write-Host "  [已连上] $target" -ForegroundColor Green
        Save-Cache $candidate
        $connected = $true
        break
    }
    Write-Host "  [未通] $target - $result" -ForegroundColor DarkGray
}

# 1.5) 手机换了 IP、mDNS 又没开时的兜底：扫本网段 5555
if (-not $connected) {
    Write-Host '  缓存和 mDNS 都没命中，扫描本网段 5555...' -ForegroundColor DarkGray
    foreach ($scanIp in (Get-LanScanIps)) {
        $target = "${scanIp}:$fixedPort"
        $result = (& adb connect $target) 2>&1
        if ($result -match 'connected to') {
            Write-Host "  [已连上] $target" -ForegroundColor Green
            Save-Cache $scanIp
            $connected = $true
            break
        }
    }
}

# 2) mDNS 原始地址（随机端口兜底）
if (-not $connected) {
    foreach ($m in $mdns) {
        $state = ($devices | Where-Object { $_.Serial -eq $m.Endpoint }).State
        if ($state -eq 'device' -and -not $Reconnect) {
            Write-Host "  [已连接] $($m.Endpoint)" -ForegroundColor Green
            Save-Cache $m.Ip
            $connected = $true
            break
        }
        $result = (& adb connect $m.Endpoint) 2>&1
        if ($result -match 'connected to') {
            Write-Host "  [已连上] $($m.Endpoint)（随机端口）" -ForegroundColor Green
            Save-Cache $m.Ip
            $connected = $true
            break
        }
    }
}

if (-not $connected) {
    Write-Host '  没连上。检查：手机和电脑在同一 WLAN、手机没被 AP 隔离、' -ForegroundColor Yellow
    Write-Host '  USB 插着的话用 -Ip 指定地址，或先 adb -s <usb> shell ip route 看一下 wlan IP。' -ForegroundColor DarkGray
    exit 1
}

Start-Sleep -Milliseconds 800
Get-DeviceList | Where-Object { $_.State -eq 'device' } | ForEach-Object { "  $($_.Serial)`t$($_.State)" }
