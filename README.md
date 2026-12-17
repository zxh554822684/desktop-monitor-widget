# 桌面监控挂件 · Desktop Monitor Widget

一个常驻桌面右上角的半透明系统监控挂件：无边框圆角卡片，以 1 秒粒度实时显示 CPU、内存、网络、磁盘、显卡状态，以及**占用内存 / 显卡内存 / CPU 最高的进程**。

仓库包含两套实现，界面与交互一致，互不影响：

| 平台 | 实现 | 入口 |
| --- | --- | --- |
| Linux（原版） | Python 单文件，GTK3 + Cairo 手绘，数据直接读 `/proc` 与 `/sys` | `monitor_widget.py` / `run.sh` |
| Windows（新增） | Electron + SVG 复刻，Node 采样 + PowerShell 采集器 + `nvidia-smi` | `main.js` / `npm start` / `run.bat` |

---

## Windows 版

![Windows preview](preview-windows.png)

### 特性

- **CPU**：环形占用率、60 秒负载曲线、全部逻辑核心实时热力条（标出最高负载核心）；2×2 指标为 `核心`（物理核/线程）、`队列`（处理器等待队列）、`线程`（系统线程总数）、`进程`（进程数）。
- **内存**：已用 / 总量、百分比、可用内存；下方显示**提交**（Committed / Commit Limit，相当于 Linux 的 Swap 位置）；随负载变色（≥75% 琥珀，≥90% 红）。
- **网络**：自动选择承载默认路由的物理网卡（自动排除 VMware / Hyper-V / vEthernet / TAP / 蓝牙等虚拟网卡），实时下载 / 上传速度 + 过去 60 秒双色镜像曲线，右上角显示网卡名（如 `Wi-Fi 6 AX201`）。
- **磁盘**：C: 使用率、可用空间、磁盘型号（如 `YMTC 1 TB`）；下方一行显示实时**磁盘读写速度**与**磁盘忙碌**占比。
- **显卡**：NVIDIA 独显占用率、温度、功耗、显存 `已用 / 总量`（数据来自驱动自带的 `nvidia-smi`）；没有独显或没有 `nvidia-smi` 时该卡片显示 `--`。
- **进程 TOP**：列出占用最高的 4 个进程（按进程名聚合，`×N` 表示同名进程数），右上角三个小标签切换排行并记住选择：
  - **内存**：按进程工作集（Working Set）聚合；
  - **显卡**：按进程占用的 GPU 内存（Dedicated + Shared）聚合，来自 Windows GPU Process Memory 性能计数器；拿不到数据时该标签自动隐藏；
  - **CPU**：按两次采样的进程 CPU 时间差，折算成占整机百分比（24 线程归一）。
- **交互**：拖动移动并记忆位置、置顶 / 普通窗口切换、收起为迷你条（双击标题栏或 `⌃` 按钮）、右键菜单、开机自启、单实例。
- **自适应高度**：屏幕工作区较矮时进程列表自动减为 3 行 / 2 行，保证卡片不超出屏幕。
- **统一配色**：深色玻璃拟态卡片，≤75% 冷色（青 / 紫 / 绿），≥75% 琥珀，≥90% 红色。

### 与原版的数据差异（Windows 平台限制）

Windows 在不装内核驱动 / 非管理员的情况下拿不到部分 Linux 上现成的指标，这里不做假数据，直接换成真实可得的口径：

| 原版（Linux） | Windows 版 | 原因 |
| --- | --- | --- |
| CPU 温度 | 不显示（GPU 温度仍显示在显卡卡片） | `MSAcpi_ThermalZoneTemperature` 需要管理员 / 驱动，普通权限拒绝访问 |
| CPU 频率 | 换成「核心：16核24线程」 | Windows 只暴露固定标称频率，实时频率要读 MSR 驱动 |
| 负载（load1） | 换成「队列」= Processor Queue Length | Windows 没有 load average |
| Swap | 换成「提交」= Committed / Commit Limit | Windows 对应概念是页面文件 + 物理内存的提交上限 |
| I/O 等待 iowait | 换成「磁盘忙碌」= % Disk Time | Windows 无 iowait 计数器 |

### 环境要求

- Windows 10 / 11 x64
- [Node.js](https://nodejs.org/) 18 及以上（已在 Node 22 + Windows 11 测试）
- 可选：NVIDIA 显卡驱动（自带 `nvidia-smi` 即可显示显卡数据，无需管理员权限）
- 不需要管理员权限，不需要安装 Python 或任何全局包

### 快速开始

```bash
git clone git@github.com:zxh554822684/desktop-monitor-widget.git
cd desktop-monitor-widget
npm install
npm start
```

也可以直接双击 `run.bat`：首次会自动安装依赖并下载 Electron 运行时，然后用无控制台方式启动挂件。

> 如果网络下载 Electron 二进制失败，`run.bat` 会自动改用 npmmirror 镜像重试；手动执行：
> ```bat
> set ELECTRON_MIRROR=https://npmmirror.com/mirrors/electron/
> node node_modules\electron\install.js
> ```

开机自启：右键卡片 → 勾选「开机自动启动」（写入 `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`，无需管理员）。

### 操作

| 操作 | 效果 |
| --- | --- |
| 按住卡片空白处拖动 | 移动挂件，位置自动记忆 |
| 右上角图钉按钮 | 置顶显示（浮在所有窗口上方） ↔ 普通窗口（不置顶） |
| 右上角 `⌃` / `⌄` 按钮，或双击标题栏 | 展开 ↔ 收起为迷你条（只保留 CPU / 内存 / 网速） |
| 右上角 `×` 按钮 | 退出挂件 |
| 进程 TOP 右侧 `内存` / `显卡` / `CPU` 标签 | 切换进程排行指标（选择会记住） |
| 右键菜单 | 置顶 / 普通窗口、收起为迷你条、开机自动启动、退出 |

### 数据来源（Windows）

| 指标 | 来源 |
| --- | --- |
| CPU 占用 / 每核 | Node `os.cpus()` 两次采样时间差 |
| 核心 / 线程（硬件） | `Win32_Processor`：NumberOfCores / NumberOfLogicalProcessors |
| 内存 / 提交 | 性能计数器 `Memory\Available MBytes`、`Committed Bytes`、`Commit Limit` |
| 系统线程 / 等待队列 | 性能计数器 `System\Threads`、`System\Processor Queue Length` |
| 磁盘读写速度 / 忙碌 | 性能计数器 `PhysicalDisk(_Total)\Disk Read Bytes/sec`、`Disk Write Bytes/sec`、`% Disk Time` |
| 磁盘空间 / 型号 | `fs.statfsSync('C:')`、`Win32_DiskDrive` |
| 网络速率 | .NET `NetworkInterface.GetIPStatistics()`（只取默认路由所在物理网卡） |
| 显卡占用 / 温度 / 功耗 / 显存 / 频率 | `nvidia-smi --query-gpu=... --loop=1` |
| 进程内存 / CPU | `Get-Process`（WorkingSet64；CPU 时间为两次采样差） |
| 进程 GPU 内存 | `Win32_PerfFormattedData_GPUPerformanceCounters_GPUProcessMemory`（DedicatedUsage + SharedUsage） |

### 资源占用（本机实测，i7-14650HX 24 线程 / Win11）

这是个常驻挂件，所以专门针对占用做过优化（关闭硬件加速 + 进程内 GPU、去掉常驻 CSS 动画、采集器隔拍扫描、手写 JSON、渲染层只在数据变化时重绘）：

| 部分 | 私有内存 | CPU（占单核） |
| --- | --- | --- |
| Electron（3 个进程：Browser / Utility / Tab） | 约 100 MB | 0–1.7%（1 Hz 软件合成，随截图/交互波动） |
| `collector.ps1`（Windows PowerShell 5.1） | 约 85–125 MB | 约 2.8–3.5% |
| `nvidia-smi --loop=1` | 约 22 MB | ≈ 0 |
| **合计** | **约 210–250 MB** | **约 4–5%（占单核）= 整机 24 线程的 0.17–0.2%** |

刷新节奏：CPU / 内存 / 网络 / 磁盘 1 秒；进程 TOP 2 秒；每进程 GPU 内存 4 秒（切到「显卡」排行标签时自动恢复 1 秒）。工作集随系统内存压力浮动（常见 350–450 MB，大部分为可回收的共享页）。初版曾因常驻呼吸灯动画让 GPU 进程持续以 ~22% 单核合成透明窗口（整个挂件约 33% 单核 / 整机 1.4%），现已修复。

### 配置与文件位置（Windows）

- 配置（位置、是否置顶、是否收起、进程排行指标 `proc_mode`）：`%APPDATA%\desktop-monitor-widget\config.json`，删除后重启恢复默认（主屏右上角）。
- 开机自启：注册表 `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` 下的 `DesktopMonitorWidget` 值。
- 单实例：Electron 单实例锁，重复启动会直接退出。
- 进程 TOP 不包含挂件自身的 Electron 进程、采集脚本与 `nvidia-smi`。

### 源码结构（Windows 版）

```
main.js               Electron 主进程：透明窗口、拖动、右键菜单、开机自启、配置读写
preload.js            预加载脚本（contextIsolation，仅暴露必要 IPC）
sampler.js            采样聚合：os.cpus() + collector.ps1 + nvidia-smi，合并成 1Hz 状态
collector.ps1         常驻 PowerShell 采集器：每秒输出一行 JSON（进程、内存、磁盘、网络、GPU 进程内存）
renderer/index.html   界面 SVG 骨架
renderer/style.css    卡片样式、按钮 / 标签悬停态、呼吸灯动画
renderer/renderer.js  渲染逻辑：曲线路径、环形进度、核心热力条、进程行、迷你条
run.bat               一键安装依赖并启动
```

Linux 版独立运行，使用 `monitor_widget.py`、`run.sh` 和 `install.sh`，无需 Electron。

---

## Linux 版（原版）

![preview](preview.png)

使用 **Python 单文件 + GTK3 + Cairo** 手绘，数据全部直接读取 `/proc` 与 `/sys`，**不需要 psutil 等任何第三方 Python 包**。

### 特性

- **CPU**：环形占用率、温度（k10temp / coretemp）、平均频率、1 分钟负载、线程数；60 秒负载曲线；所有逻辑核心的实时热力条（标出当前最高负载核心）。
- **内存**：已用 / 总量、百分比、可用内存、Swap；随负载变色的进度条。
- **网络**：自动选择默认路由所在物理网卡，实时下载 / 上传速度 + 过去 60 秒双色镜像曲线（只有物理网卡计入，自动排除 docker / veth / tun / 代理网卡等避免重复计数）。
- **磁盘**：根分区使用率、可用空间、NVMe 温度；≥80% 变琥珀色，≥90% 变红。下方一行显示实时**磁盘读写速度**与 **I/O 等待占比**（来自 `/proc/diskstats` 与 `/proc/stat` 的 iowait）。
- **显卡**：占用率、温度、功耗（AMD `amdgpu`）；核心频率。
  - **统一内存（APU / 核显）**：不显示虚假的「显存」数字——GPU 与 CPU 共用同一内存池，占用已包含在「内存」里；该位置显示 GPU 核心频率。
  - **独立显卡**：显示 `显存 已用 / 总量 GB`。
- **进程 TOP**：列出当前占用最高的 4 个进程（按进程名聚合，`×N` 表示同名进程数），右上角三个小标签可切换排行指标并记住选择：
  - **内存**：按进程常驻内存（RSS）聚合；
  - **显卡**：按进程占用的 GPU 内存聚合，数据来自 `/proc/<pid>/fdinfo` 的 DRM 字段（`drm-memory-vram` + `drm-memory-gtt`，统一内存机型上两者都来自系统内存，所以合并计算）；显卡驱动没有暴露 per-process 数据时该标签自动隐藏；
  - **CPU**：按两次采样的 CPU 时间差计算占整机百分比。
- **轻量**：主要指标每秒刷新。只采集当前显示的排行，内存排行每 2 秒更新，CPU 排行每秒更新。切到显卡排行时立即查找 GPU 客户端，之后每秒更新已知客户端的占用，每 5 秒查找新增客户端。收起时暂停进程排行、频率和温度等传感器采集，磁盘空间 / 磁盘 I/O / 负载也一并暂停（展开后磁盘 I/O 重新基线化，不会把收起期间的量平均进来）。NVMe 温度是 admin 命令（约 2ms/次）且变化缓慢，改为每 5 秒采集、展开时强制刷新。
- **显卡标签**：首次展开时检测驱动是否提供进程数据，未检测到时约每分钟重试一次。
- **自适应高度**：屏幕工作区较矮时进程列表自动减为 3 行 / 2 行，保证卡片不超出屏幕。
- **交互**：拖动移动并记忆位置、置顶 / 贴桌面切换、收起为迷你条、右键菜单、开机自启。
- **统一配色**：深色玻璃拟态卡片，≤75% 冷色（青 / 紫 / 绿），≥75% 琥珀，≥90% 红色。

### 环境要求

- Linux 桌面（X11 + 合成器，已在 Ubuntu 24.04 GNOME/Unity 会话、3840×1080 实测；Wayland 会话通过 XWayland 运行，见下）
- Python 3 + PyGObject（GTK 3.0、Pango、PangoCairo）+ pycairo

Ubuntu / Debian：

```bash
sudo apt install python3 python3-gi python3-gi-cairo gir1.2-gtk-3.0 fonts-noto-cjk
```

> 如果你的系统缺少 `python3-gi-cairo` 且不想安装，也可以把对应版本的 `_gi_cairo*.so` 放到项目的 `vendor/` 目录，脚本会自动加载它。

### 本机适配（NVIDIA GB10 / ARM64 / Wayland）

相对上游的修改：

- **Wayland 会话**：`run.sh` 强制 `GDK_BACKEND=x11`，让挂件走 XWayland——GTK3 在原生 Wayland 下无法自主定位窗口，也无法置顶/贴桌面。已在 Ubuntu 26.04 GNOME (Wayland) 实测：定位、拖动、置顶、收起、右键菜单均正常。
- **NVIDIA 显卡**：无 `amdgpu` sysfs 时通过 ctypes 调用 NVML（`libnvidia-ml.so.1`，仍是零第三方包）读取占用率 / 温度 / 功耗 / SM 频率。GB10 为统一内存，NVML 显存查询不可用，按 APU 逻辑不显示显存、改显示核心频率；独立 NVIDIA 显卡则正常显示显存。
- **CPU 温度**：ARM64（Grace）无 k10temp/coretemp，回退到 ACPI 热区 `acpitz`。
- **网络计数**：虚拟网卡排除列表新增 `Mihomo` / `mihomo`，避免代理流量重复计数。
- **进程 TOP → 显卡**：NVIDIA 驱动的 fdinfo 没有任何 `drm-` 字段（上游的 DRM fdinfo 扫描会一无所获），改为通过 NVML 的 compute/graphics running-processes 查询 per-process GPU 内存（同一 pid 出现在两个列表时取最大值去重）；CUDA 进程不打开 `/dev/dri` fd，也只有 NVML 能看到。
- **磁盘卡片双挂载点**：自动发现根分区之外最大的物理挂载点（本机 `/data`，同一块 NVMe 上的 2.9T 分区），磁盘卡片改为双行显示两个挂载点的使用率与可用空间；没有第二挂载点时保持上游单行样式。

### 快速开始

```bash
git clone git@github.com:zxh554822684/desktop-monitor-widget.git
cd desktop-monitor-widget
./run.sh
```

安装开机自启和应用菜单入口：

```bash
./install.sh           # 写入 ~/.config/autostart 与 ~/.local/share/applications
./install.sh --remove  # 卸载上述入口（不会删除仓库文件）
```

也可以直接运行：`/usr/bin/python3 monitor_widget.py`。

### 操作

| 操作 | 效果 |
| --- | --- |
| 按住卡片空白处拖动 | 移动挂件，位置自动记忆 |
| 右上角图钉按钮 | 置顶显示（浮在所有窗口上方） ↔ 贴于桌面（沉到所有窗口下方） |
| 右上角 `⌃` / `⌄` 按钮，或双击标题栏 | 展开 ↔ 收起为迷你条（只保留 CPU / 内存 / 网速） |
| 右上角 `×` 按钮 | 退出挂件 |
| 进程 TOP 右侧 `内存` / `显卡` / `CPU` 标签 | 切换进程排行指标（选择会记住） |
| 右键菜单 | 置顶 / 贴桌面、收起为迷你条、开机自动启动、退出 |

### 数据来源（Linux）

| 指标 | 来源 |
| --- | --- |
| CPU 占用 / 每核 | `/proc/stat` |
| CPU 频率 | `/sys/devices/system/cpu/cpu*/cpufreq/scaling_cur_freq`，回退 `/proc/cpuinfo` |
| 温度 / 功耗 | `/sys/class/hwmon/hwmon*`（`k10temp`、`coretemp`、`amdgpu`、`nvme`） |
| 内存 / Swap | `/proc/meminfo`（`MemAvailable` 口径） |
| 网络速率 | `/proc/net/dev` + `/proc/net/route` |
| 磁盘 | `statvfs("/")` |
| 显卡占用 / 频率 | `/sys/class/drm/card*/device/gpu_busy_percent`、`hwmon/freq1_input` |
| 显存（仅独显） | `mem_info_vram_used` / `mem_info_vram_total` |
| 进程内存 / CPU | `/proc/<pid>/stat`（按进程名聚合） |
| 进程 GPU 内存 | `/proc/<pid>/fdinfo/*`（进程打开的 `/dev/dri/*` fd 中的 `drm-memory-vram` / `drm-memory-gtt`，按 DRM client 去重） |
| 磁盘读写速度 | `/proc/diskstats`（自动挑选根分区所在的物理磁盘） |
| I/O 等待 | `/proc/stat` 的 `iowait` 计数 |

### 配置与文件位置（Linux）

- 配置（位置、置顶模式、是否收起、进程排行指标 `proc_mode`）：`~/.config/desktop-monitor-widget/config.json`，删除后重启即恢复默认位置（主屏右上角）。
- 开机自启：`~/.config/autostart/desktop-monitor-widget.desktop`。
- 应用菜单入口：`~/.local/share/applications/desktop-monitor-widget.desktop`。
- 单实例锁：`~/.config/desktop-monitor-widget/instance.lock`。

### 说明与限制

- 运行时需要 `/usr/bin/python3` 中可用的 GTK3 / PangoCairo；脚本的 shebang 与 `run.sh` 均使用系统 Python。
- 透明圆角依赖桌面合成器（GNOME Shell / Mutter、KWin 等）；无合成器的环境会退化为不透明直角。
- 字体使用 `Noto Sans CJK SC`；未安装时 Pango 会回退到系统中文字体。
- 网络计数只统计物理网卡；如果默认路由走的是 VPN / 代理网卡，速度仍从承载它的物理网卡统计。
- 统一内存机型上 amdgpu 的 `vram_*` 只是 BIOS 划分出来的小窗口，GTT 也只是映射记账，都不能代表真实显存占用，因此显卡汇总卡片不展示任何显存数字；但「进程 TOP → 显卡」里的 per-process `drm-memory-vram + drm-memory-gtt` 能近似反映各进程让 GPU 占用的内存（这些页同样来自系统内存，已包含在内存总量里）。
- 进程列表只包含当前用户有权限读取的进程（`/proc/<pid>` 可见的那些），root 进程不可见。
- 进程内存按 RSS 汇总；同名多进程（如多标签页浏览器）相加时会重复计算共享库等共享页，数值偏上限，适合用来找「谁在吃内存」。

## English

A frameless, semi-transparent desktop system monitor widget that sits in the top-right corner of your desktop showing live CPU, memory, network, disk, GPU and the **top processes by memory / GPU memory / CPU**. Two implementations live in this repo with the same look and interactions:

- **Linux (original)**: single-file Python, GTK3 + Cairo, reads `/proc` and `/sys` directly, zero third-party packages. Run `./run.sh`; install autostart + app entry with `./install.sh` (`--remove` to uninstall). Requires `python3`, `python3-gi`, `python3-gi-cairo`, `gir1.2-gtk-3.0`, `fonts-noto-cjk` and a compositing X11 desktop.
- **Windows (new)**: Electron + SVG replica. Requires Windows 10/11 and Node.js 18+. Run `npm install` then `npm start` (or double-click `run.bat`). GPU data comes from `nvidia-smi` (optional, shipped with NVIDIA drivers); per-process GPU memory comes from the Windows GPU Process Memory performance counters; everything else is sampled by Node + a long-running PowerShell collector (`collector.ps1`), no admin rights needed. Tuned to stay idle-friendly: ~210–250 MB private memory in total, ~0.17–0.2% of a 24-thread CPU (1 Hz core metrics, process table every 2 s, per-process GPU memory every 4 s — back to 1 s while the GPU ranking tab is open; software rendering + in-process GPU so no dedicated GPU process, and no always-on animations).

**Windows differences from Linux**: CPU temperature is not shown (Windows does not expose it without a kernel driver / admin rights; GPU temperature is still shown); the CPU frequency tile is replaced by core/thread counts (`核心`); `负载` becomes `队列` (Processor Queue Length); `Swap` becomes `提交` (Committed / Commit Limit); `I/O 等待` becomes `磁盘忙碌` (% Disk Time). Config is stored at `%APPDATA%\desktop-monitor-widget\config.json`; autostart uses the `HKCU\...\Run` registry key.

## License

[MIT](LICENSE)
