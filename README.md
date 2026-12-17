# 桌面监控挂件 · Desktop Monitor Widget

一个常驻桌面右上角的半透明系统监控挂件：无边框圆角卡片，以 1 秒粒度实时显示 CPU、内存、网络、磁盘、显卡状态，以及**占用内存 / 显卡内存 / CPU 最高的进程**。使用 **GTK3 + Cairo** 手绘，数据全部直接读取 `/proc` 与 `/sys`，**不需要 psutil 等任何第三方 Python 包**。

![preview](preview.png)

## 特性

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
- **轻量**：单文件 Python，纯 `/proc` + `/sys` 读取，1 Hz 刷新，无后台守护进程。进程表扫描约 25ms/次，GPU fdinfo 扫描较重（约 60ms），因此非显卡视图下每 5 秒扫一次、切到显卡视图时每秒扫一次。
- **自适应高度**：屏幕工作区较矮时进程列表自动减为 3 行 / 2 行，保证卡片不超出屏幕。
- **交互**：拖动移动并记忆位置、置顶 / 贴桌面切换、收起为迷你条、右键菜单、开机自启。
- **统一配色**：深色玻璃拟态卡片，≤75% 冷色（青 / 紫 / 绿），≥75% 琥珀，≥90% 红色。

## 环境要求

- Linux 桌面（X11 + 合成器，已在 Ubuntu 24.04 GNOME/Unity 会话、3840×1080 实测；Wayland 会话通过 XWayland 运行，见下）
- Python 3 + PyGObject（GTK 3.0、Pango、PangoCairo）+ pycairo

## 本机适配（NVIDIA GB10 / ARM64 / Wayland）

相对上游的修改：

- **Wayland 会话**：`run.sh` 强制 `GDK_BACKEND=x11`，让挂件走 XWayland——GTK3 在原生 Wayland 下无法自主定位窗口，也无法置顶/贴桌面。已在 Ubuntu 26.04 GNOME (Wayland) 实测：定位、拖动、置顶、收起、右键菜单均正常。
- **NVIDIA 显卡**：无 `amdgpu` sysfs 时通过 ctypes 调用 NVML（`libnvidia-ml.so.1`，仍是零第三方包）读取占用率 / 温度 / 功耗 / SM 频率。GB10 为统一内存，NVML 显存查询不可用，按 APU 逻辑不显示显存、改显示核心频率；独立 NVIDIA 显卡则正常显示显存。
- **CPU 温度**：ARM64（Grace）无 k10temp/coretemp，回退到 ACPI 热区 `acpitz`。
- **网络计数**：虚拟网卡排除列表新增 `Mihomo` / `mihomo`，避免代理流量重复计数。
- **进程 TOP → 显卡**：NVIDIA 驱动的 fdinfo 没有任何 `drm-` 字段（上游的 DRM fdinfo 扫描会一无所获），改为通过 NVML 的 compute/graphics running-processes 查询 per-process GPU 内存（同一 pid 出现在两个列表时取最大值去重）；CUDA 进程不打开 `/dev/dri` fd，也只有 NVML 能看到。
- **磁盘卡片双挂载点**：自动发现根分区之外最大的物理挂载点（本机 `/data`，同一块 NVMe 上的 2.9T 分区），磁盘卡片改为双行显示两个挂载点的使用率与可用空间；没有第二挂载点时保持上游单行样式。

Ubuntu / Debian：

```bash
sudo apt install python3 python3-gi python3-gi-cairo gir1.2-gtk-3.0 fonts-noto-cjk
```

> 如果你的系统缺少 `python3-gi-cairo` 且不想安装，也可以把对应版本的 `_gi_cairo*.so` 放到项目的 `vendor/` 目录，脚本会自动加载它。

## 快速开始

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

## 操作

| 操作 | 效果 |
| --- | --- |
| 按住卡片空白处拖动 | 移动挂件，位置自动记忆 |
| 右上角图钉按钮 | 置顶显示（浮在所有窗口上方） ↔ 贴于桌面（沉到所有窗口下方） |
| 右上角 `⌃` / `⌄` 按钮，或双击标题栏 | 展开 ↔ 收起为迷你条（只保留 CPU / 内存 / 网速） |
| 右上角 `×` 按钮 | 退出挂件 |
| 进程 TOP 右侧 `内存` / `显卡` / `CPU` 标签 | 切换进程排行指标（选择会记住） |
| 右键菜单 | 置顶 / 贴桌面、收起为迷你条、开机自动启动、退出 |

## 数据来源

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
| 进程内存 / CPU | `/proc/<pid>/stat`、`/proc/<pid>/statm`（按进程名聚合） |
| 进程 GPU 内存 | `/proc/<pid>/fdinfo/*`（进程打开的 `/dev/dri/*` fd 中的 `drm-memory-vram` / `drm-memory-gtt`，按 DRM client 去重） |
| 磁盘读写速度 | `/proc/diskstats`（自动挑选根分区所在的物理磁盘） |
| I/O 等待 | `/proc/stat` 的 `iowait` 计数 |

## 配置与文件位置

- 配置（位置、置顶模式、是否收起、进程排行指标 `proc_mode`）：`~/.config/desktop-monitor-widget/config.json`，删除后重启即恢复默认位置（主屏右上角）。
- 开机自启：`~/.config/autostart/desktop-monitor-widget.desktop`。
- 应用菜单入口：`~/.local/share/applications/desktop-monitor-widget.desktop`。
- 单实例锁：`~/.config/desktop-monitor-widget/instance.lock`。

## 说明与限制

- 运行时需要 `/usr/bin/python3` 中可用的 GTK3 / PangoCairo；脚本的 shebang 与 `run.sh` 均使用系统 Python。
- 透明圆角依赖桌面合成器（GNOME Shell / Mutter、KWin 等）；无合成器的环境会退化为不透明直角。
- 字体使用 `Noto Sans CJK SC`；未安装时 Pango 会回退到系统中文字体。
- 网络计数只统计物理网卡；如果默认路由走的是 VPN / 代理网卡，速度仍从承载它的物理网卡统计。
- 统一内存机型上 amdgpu 的 `vram_*` 只是 BIOS 划分出来的小窗口，GTT 也只是映射记账，都不能代表真实显存占用，因此显卡汇总卡片不展示任何显存数字；但「进程 TOP → 显卡」里的 per-process `drm-memory-vram + drm-memory-gtt` 能近似反映各进程让 GPU 占用的内存（这些页同样来自系统内存，已包含在内存总量里）。
- 进程列表只包含当前用户有权限读取的进程（`/proc/<pid>` 可见的那些），root 进程不可见。
- 进程内存按 RSS 汇总；同名多进程（如多标签页浏览器）相加时会重复计算共享库等共享页，数值偏上限，适合用来找「谁在吃内存」。

## English

A lightweight, frameless desktop resource monitor widget for Linux (GTK3 + Cairo, Python 3, no third-party packages). It sits in the top-right corner of your desktop and shows live CPU (ring gauge, 60s sparkline, per-core strip), memory/swap, network throughput (mirrored 60s chart), root disk usage + NVMe temperature, disk read/write throughput + iowait, GPU load/temperature/power/clock, and a **top processes** panel (memory / GPU memory / CPU, switchable chips). Data comes straight from `/proc` and `/sys`; per-process GPU memory comes from DRM fdinfo (`/proc/<pid>/fdinfo`).

- **Requirements**: `python3`, `python3-gi`, `python3-gi-cairo`, `gir1.2-gtk-3.0`, `fonts-noto-cjk` (Ubuntu/Debian), and a compositing X11 desktop.
- **Run**: `./run.sh`; install autostart + app entry with `./install.sh` (`--remove` to uninstall).
- **Interact**: drag to move (position is remembered), top-right buttons toggle always-on-top / pin-to-desktop, collapse into a slim pill, or quit; click the 内存 / 显卡 / CPU chips beside 进程 TOP to switch the process ranking; right-click for the menu (including autostart).
- **Unified memory**: on APUs / iGPUs the GPU shares the system RAM pool, so no standalone VRAM figure is shown (GPU memory is already part of the memory readout); the GPU tile displays the core clock instead. Discrete GPUs show `VRAM used / total`.

## License

[MIT](LICENSE)
