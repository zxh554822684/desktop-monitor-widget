# Desktop Monitor Widget - Windows metrics collector
# Long-running helper: samples Windows performance data once a second and
# writes one compact JSON line per tick to stdout (read by the Electron main
# process). Uses only built-in Windows PowerShell cmdlets/.NET/WMI - no extra
# modules or administrator rights required.

param(
    [int]$IntervalMs = 1000,
    [int]$NicRefreshEvery = 15
)

$ErrorActionPreference = 'SilentlyContinue'
$ProgressPreference = 'SilentlyContinue'
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}

# --------------------------------------------------------------------------
#  Performance counters (created once, then NextValue() is cheap)
#  English counter names resolve fine on this machine (Perflib\009 list).
# --------------------------------------------------------------------------
$usePerf = $true
$pcThreads = $pcQueue = $pcAvail = $pcCommit = $pcCommitLimit = $null
$pcDiskRead = $pcDiskWrite = $pcDiskTime = $null
try {
    $pcThreads     = New-Object System.Diagnostics.PerformanceCounter('System', 'Threads', '', $true)
    $pcQueue       = New-Object System.Diagnostics.PerformanceCounter('System', 'Processor Queue Length', '', $true)
    $pcAvail       = New-Object System.Diagnostics.PerformanceCounter('Memory', 'Available MBytes', '', $true)
    $pcCommit      = New-Object System.Diagnostics.PerformanceCounter('Memory', 'Committed Bytes', '', $true)
    $pcCommitLimit = New-Object System.Diagnostics.PerformanceCounter('Memory', 'Commit Limit', '', $true)
    $pcDiskRead    = New-Object System.Diagnostics.PerformanceCounter('PhysicalDisk', 'Disk Read Bytes/sec', '_Total', $true)
    $pcDiskWrite   = New-Object System.Diagnostics.PerformanceCounter('PhysicalDisk', 'Disk Write Bytes/sec', '_Total', $true)
    $pcDiskTime    = New-Object System.Diagnostics.PerformanceCounter('PhysicalDisk', '% Disk Time', '_Total', $true)
    foreach ($c in @($pcThreads, $pcQueue, $pcAvail, $pcCommit, $pcCommitLimit, $pcDiskRead, $pcDiskWrite, $pcDiskTime)) {
        $null = $c.NextValue()
    }
} catch {
    $usePerf = $false
}

# --------------------------------------------------------------------------
#  Primary physical network adapter (default-route one if it is physical)
# --------------------------------------------------------------------------
$script:nicAlias = $null
$script:nicDesc = ''
$script:nicName = '--'
$script:nicIf = $null

function Resolve-Nic {
    $pick = $null
    $phys = @(Get-NetAdapter -Physical | Where-Object {
        $_.Status -eq 'Up' -and $_.InterfaceDescription -notmatch 'Bluetooth'
    })
    $routes = @(Get-NetRoute -AddressFamily IPv4 -DestinationPrefix '0.0.0.0/0' |
        Sort-Object { [int]$_.RouteMetric + [int]$_.InterfaceMetric })
    foreach ($r in $routes) {
        $m = $phys | Where-Object { $_.ifIndex -eq $r.InterfaceIndex } | Select-Object -First 1
        if ($m) { $pick = $m; break }
    }
    if (-not $pick -and $phys.Count -gt 0) {
        $pick = $phys | Where-Object { $_.LinkSpeed -ne '0 bps' } | Select-Object -First 1
    }
    if (-not $pick -and $phys.Count -gt 0) { $pick = $phys[0] }
    if ($pick) {
        $script:nicAlias = [string]$pick.Name
        $script:nicDesc = [string]$pick.InterfaceDescription
        $d = $script:nicDesc
        if ($d -match 'Wi-Fi 6E? AX(\d+)') { $script:nicName = "Wi-Fi 6 AX$($Matches[1])" }
        elseif ($d -match 'Realtek.*?([\d.]+)\s?GbE') { $script:nicName = "$($Matches[1])GbE" }
        elseif ($script:nicAlias -match '^[\x20-\x7E]+$') { $script:nicName = $script:nicAlias }
        else { $script:nicName = 'Ethernet' }
        $script:nicIf = $null
        foreach ($ni in [System.Net.NetworkInformation.NetworkInterface]::GetAllNetworkInterfaces()) {
            if ($ni.Name -eq $script:nicAlias -and $ni.Description -eq $script:nicDesc) {
                $script:nicIf = $ni
                break
            }
        }
    } else {
        $script:nicAlias = $null
        $script:nicIf = $null
        $script:nicName = '--'
    }
}

# System disk model label + CPU core/thread counts, resolved once on the first tick
$script:diskLabel = ''
$script:nCore = 0
$script:nThread = 0
function Resolve-StaticInfo {
    $dd = Get-CimInstance Win32_DiskDrive | Sort-Object { [int64]$_.Size } -Descending | Select-Object -First 1
    if ($dd) {
        $model = [string]$dd.Model
        $brand = ($model -split '\s+')[0]
        $size = [double]$dd.Size
        $tb = $size / 1TB
        if ($tb -ge 0.9) {
            $script:diskLabel = "$brand $([math]::Round($tb)) TB"
        } elseif ($size -ge 1GB) {
            $script:diskLabel = "$brand $([math]::Round($size / 1GB)) GB"
        } else {
            $script:diskLabel = $model
        }
    }
    $cpu = Get-CimInstance Win32_Processor | Sort-Object NumberOfLogicalProcessors -Descending | Select-Object -First 1
    if ($cpu) {
        $script:nCore = [int]$cpu.NumberOfCores
        $script:nThread = [int]$cpu.NumberOfLogicalProcessors
    }
}

$tick = 0
while ($true) {
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    if (-not $script:diskLabel -and $tick -eq 0) { Resolve-StaticInfo }
    if (-not $script:nicAlias -or ($tick % $NicRefreshEvery) -eq 0) { Resolve-Nic }

    # ---- network cumulative bytes (.NET, ~1 ms) --------------------------
    $rx = [int64]0
    $tx = [int64]0
    if ($script:nicIf) {
        try {
            $st = $script:nicIf.GetIPStatistics()
            $rx = [int64]$st.BytesReceived
            $tx = [int64]$st.BytesSent
        } catch {}
    }

    # ---- system / memory / disk ------------------------------------------
    if ($usePerf) {
        $thr = [int]$pcThreads.NextValue()
        $q = [int]$pcQueue.NextValue()
        $availMB = [int64]$pcAvail.NextValue()
        $commitB = [int64]$pcCommit.NextValue()
        $commitLimitB = [int64]$pcCommitLimit.NextValue()
        $rd = [int64]$pcDiskRead.NextValue()
        $wr = [int64]$pcDiskWrite.NextValue()
        $busy = [int][math]::Min(100.0, [double]$pcDiskTime.NextValue())
    } else {
        $sys = Get-CimInstance Win32_PerfFormattedData_PerfOS_System
        $mem = Get-CimInstance Win32_PerfFormattedData_PerfOS_Memory
        $dsk = Get-CimInstance Win32_PerfFormattedData_PerfDisk_PhysicalDisk -Filter "Name='_Total'"
        $thr = [int]$sys.Threads
        $q = [int]$sys.ProcessorQueueLength
        $availMB = [int64]$mem.AvailableMBytes
        $commitB = [int64]$mem.CommittedBytes
        $commitLimitB = [int64]$mem.CommitLimit
        $rd = [int64]$dsk.DiskReadBytesPersec
        $wr = [int64]$dsk.DiskWriteBytesPersec
        $busy = [math]::Min(100, [int]$dsk.PercentDiskTime)
    }

    # ---- per-process GPU memory (dedicated + shared), keyed by pid --------
    $gpu = New-Object System.Collections.ArrayList
    $rawGpu = Get-CimInstance Win32_PerfFormattedData_GPUPerformanceCounters_GPUProcessMemory
    foreach ($g in $rawGpu) {
        if ($g.Name -match '^pid_(\d+)_') {
            $gpid = [int]$Matches[1]
            $ded = [int64]$g.DedicatedUsage
            $shr = [int64]$g.SharedUsage
            if (($ded + $shr) -gt 1048576) {
                [void]$gpu.Add(@($gpid, $ded, $shr))
            }
        }
    }

    # ---- process table ----------------------------------------------------
    $procs = New-Object System.Collections.ArrayList
    foreach ($p in (Get-Process)) {
        $ws = [int64]$p.WorkingSet64
        $cpu = 0.0
        if ($null -ne $p.CPU) { $cpu = [double]$p.CPU }
        [void]$procs.Add(@([int]$p.Id, [string]$p.ProcessName, $ws, [math]::Round($cpu, 3)))
    }

    $o = [ordered]@{
        t            = [DateTimeOffset]::Now.ToUnixTimeMilliseconds()
        nic          = $script:nicName
        disk         = $script:diskLabel
        ncore        = $script:nCore
        nthr         = $script:nThread
        rx           = $rx
        tx           = $tx
        thr          = $thr
        q            = $q
        availMB      = $availMB
        commitB      = $commitB
        commitLimitB = $commitLimitB
        rd           = $rd
        wr           = $wr
        busy         = $busy
        gpu          = @($gpu)
        procs        = @($procs)
    }
    $json = $o | ConvertTo-Json -Compress -Depth 5
    [Console]::Out.WriteLine($json)
    [Console]::Out.Flush()

    $tick++
    $remain = $IntervalMs - [int]$sw.ElapsedMilliseconds
    if ($remain -gt 15) { Start-Sleep -Milliseconds $remain }
}
