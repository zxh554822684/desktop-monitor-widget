# Desktop Monitor Widget - Windows metrics collector
# Long-running helper: samples Windows performance data once a second and
# writes one compact JSON line per tick to stdout (read by the Electron main
# process). Uses only built-in Windows PowerShell cmdlets/.NET/WMI - no extra
# modules or administrator rights required.

param(
    [int]$IntervalMs = 1000,
    [int]$NicRefreshEvery = 15,
    [string]$GpuWatchFile = ''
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
#  Primary physical network adapter with a default gateway (pure .NET, fast)
# --------------------------------------------------------------------------
$script:nicIf = $null
$script:nicName = '--'
$VirtualNicPattern = 'VMware|Hyper-V|vEthernet|Virtual|TAP-|TAP |Bluetooth|Loopback|Pseudo|WAN Miniport|Npcap|Oray|GameViewer|ZeroTier|Tailscale|WireGuard|Wintun|Mihomo|Clash|Teredo|IP-HTTPS|6to4|Kernel Debug|Wi-Fi Direct|SSTP|IKEv2|L2TP|PPTP|PPPOE'

function Resolve-Nic {
    $best = $null
    foreach ($ni in [System.Net.NetworkInformation.NetworkInterface]::GetAllNetworkInterfaces()) {
        if ($ni.OperationalStatus -ne 'Up') { continue }
        $t = [string]$ni.NetworkInterfaceType
        if ($t -eq 'Loopback' -or $t -eq 'Tunnel' -or $t -eq 'Ppp') { continue }
        $d = [string]$ni.Description
        if ($d -match $VirtualNicPattern) { continue }
        if ($ni.Name -match '-0000$') { continue }
        $hasGw = $false
        try {
            foreach ($g in $ni.GetIPProperties().GatewayAddresses) {
                if ($g.Address -and $g.Address.ToString() -ne '0.0.0.0') { $hasGw = $true; break }
            }
        } catch {}
        $rank = 0
        if (-not $hasGw) { $rank += 10 }
        if ($t -ne 'Ethernet' -and $t -ne 'GigabitEthernet' -and $t -ne 'FastEthernet') { $rank += 1 }
        if (-not $best -or $rank -lt $best.rank) { $best = @{ ni = $ni; rank = $rank } }
    }
    if (-not $best) {
        $script:nicIf = $null
        $script:nicName = '--'
        return
    }
    $ni = $best.ni
    $script:nicIf = $ni
    $d = [string]$ni.Description
    if ($d -match 'Wi-Fi 6E? AX(\d+)') { $script:nicName = "Wi-Fi 6 AX$($Matches[1])" }
    elseif ($d -match 'Realtek.*?([\d.]+)\s?GbE') { $script:nicName = "$($Matches[1])GbE" }
    elseif ([string]$ni.Name -match '^[\x20-\x7E]+$') { $script:nicName = [string]$ni.Name }
    else { $script:nicName = 'Ethernet' }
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
    if ($tick -eq 0) { Resolve-Nic; Resolve-StaticInfo }
    elseif ((-not $script:nicIf) -or ($tick % $NicRefreshEvery) -eq 0) { Resolve-Nic }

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
    # The WMI GPU class is the most expensive query, so scan it every 4th tick,
    # or every tick while the widget's GPU ranking tab is open (sentinel file).
    $gpuJson = 'null'
    $watchGpu = $GpuWatchFile -and (Test-Path -LiteralPath $GpuWatchFile)
    if ($watchGpu -or (($tick % 4) -eq 0)) {
        $gsb = New-Object System.Text.StringBuilder 256
        $rawGpu = Get-CimInstance Win32_PerfFormattedData_GPUPerformanceCounters_GPUProcessMemory
        foreach ($g in $rawGpu) {
            if ($g.Name -match '^pid_(\d+)_') {
                $ded = [int64]$g.DedicatedUsage
                $shr = [int64]$g.SharedUsage
                if (($ded + $shr) -gt 1048576) {
                    if ($gsb.Length -gt 0) { [void]$gsb.Append(',') }
                    [void]$gsb.Append('[').Append([int]$Matches[1]).Append(',').Append($ded).Append(',').Append($shr).Append(']')
                }
            }
        }
        $gpuJson = '[' + $gsb.ToString() + ']'
    }

    # ---- process table: scanned every 2nd tick to halve its CPU cost ------
    $procsJson = 'null'
    if (($tick % 2) -eq 0) {
        $inv = [System.Globalization.CultureInfo]::InvariantCulture
        $psb = New-Object System.Text.StringBuilder 18000
        foreach ($p in [System.Diagnostics.Process]::GetProcesses()) {
            $ws = [int64]$p.WorkingSet64
            $cpu = 0.0
            if ($null -ne $p.CPU) { $cpu = [double]$p.CPU }
            $nm = [string]$p.ProcessName
            if ($nm.IndexOfAny([char[]]@('\', '"')) -ge 0) { $nm = $nm.Replace('\', '\\').Replace('"', '\"') }
            if ($psb.Length -gt 0) { [void]$psb.Append(',') }
            [void]$psb.Append('[').Append([int]$p.Id).Append(',"').Append($nm).Append('",').Append($ws).Append(',').Append([math]::Round($cpu, 3).ToString($inv)).Append(']')
        }
        $procsJson = '[' + $psb.ToString() + ']'
    }

    $sb = New-Object System.Text.StringBuilder 20000
    [void]$sb.Append('{"t":').Append([DateTimeOffset]::Now.ToUnixTimeMilliseconds())
    [void]$sb.Append(',"nic":"').Append($script:nicName).Append('","disk":"').Append($script:diskLabel).Append('"')
    [void]$sb.Append(',"ncore":').Append($script:nCore).Append(',"nthr":').Append($script:nThread)
    [void]$sb.Append(',"rx":').Append($rx).Append(',"tx":').Append($tx)
    [void]$sb.Append(',"thr":').Append($thr).Append(',"q":').Append($q)
    [void]$sb.Append(',"availMB":').Append($availMB).Append(',"commitB":').Append($commitB).Append(',"commitLimitB":').Append($commitLimitB)
    [void]$sb.Append(',"rd":').Append($rd).Append(',"wr":').Append($wr).Append(',"busy":').Append($busy)
    [void]$sb.Append(',"gpu":').Append($gpuJson).Append(',"procs":').Append($procsJson).Append('}')
    [Console]::Out.WriteLine($sb.ToString())
    [Console]::Out.Flush()

    $tick++
    $remain = $IntervalMs - [int]$sw.ElapsedMilliseconds
    if ($remain -gt 15) { Start-Sleep -Milliseconds $remain }
}
