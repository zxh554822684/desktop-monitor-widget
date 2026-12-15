# 桌面监控挂件 · Desktop Monitor Widget

一个常驻桌面右上角的半透明系统监控挂件：无边框圆角卡片，以 1 秒粒度实时显示 CPU、内存、网络、磁盘与显卡状态。使用 **GTK3 + Cairo** 手绘，数据全部直接读取 `/proc` 与 `/sys`，**不需要 psutil 等任何第三方 Python 包**。

![preview](preview.png)

## 特性

- **CPU**：环形占用率、温度（k10temp / coretemp）、平均频率、1 分钟负载、线程数；60 秒负载曲线；所有逻辑核心的实时热力条（标出当前最高负载核心）。
- **内存**：已用 / 总量、百分比、可用内存、Swap；随负载变色的进度条。
- **网络**：自动选择默认路由所在物理网卡，实时下载 / 上传速度 + 过去 60 秒双色镜像曲线（只有物理网卡计入，自动排除 docker / veth / tun / 代理网卡等避免重复计数）。
- **磁盘**：根分区使用率、可用空间、NVMe 温度；≥80% 变琥珀色，≥90% 变红。
- **显卡**：占用率、温度、功耗（AMD `amdgpu`）；核心频率。
  - **统一内存（APU / 核显）**：不显示虚假的「显存」数字——GPU 与 CPU 共用同一内存池，占用已包含在「内存」里；该位置显示 GPU 核心频率。
  - **独立显卡**：显示 `显存 已用 / 总量 GB`。
- **轻量**：单文件 Python，纯 `/proc` + `/sys` 读取，1 Hz 刷新，无后台守护进程。
- **交互**：拖动移动并记忆位置、置顶 / 贴桌面切换、收起为迷你条、右键菜单、开机自启。
- **统一配色**：深色玻璃拟态卡片，≤75% 冷色（青 / 紫 / 绿），≥75% 琥珀，≥90% 红色。

## 环境要求

- Linux 桌面（X11 + 合成器，已在 Ubuntu 24.04 GNOME/Unity 会话、3840×1080 实测；Wayland 未测试）
- Python 3 + PyGObject（GTK 3.0、Pango、PangoCairo）+ pycairo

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

## 配置与文件位置

- 配置（位置、置顶模式、是否收起）：`~/.config/desktop-monitor-widget/config.json`，删除后重启即恢复默认位置（主屏右上角）。
- 开机自启：`~/.config/autostart/desktop-monitor-widget.desktop`。
- 应用菜单入口：`~/.local/share/applications/desktop-monitor-widget.desktop`。
- 单实例锁：`~/.config/desktop-monitor-widget/instance.lock`。

## 说明与限制

- 运行时需要 `/usr/bin/python3` 中可用的 GTK3 / PangoCairo；脚本的 shebang 与 `run.sh` 均使用系统 Python。
- 透明圆角依赖桌面合成器（GNOME Shell / Mutter、KWin 等）；无合成器的环境会退化为不透明直角。
- 字体使用 `Noto Sans CJK SC`；未安装时 Pango 会回退到系统中文字体。
- 网络计数只统计物理网卡；如果默认路由走的是 VPN / 代理网卡，速度仍从承载它的物理网卡统计。
- 统一内存机型上 amdgpu 的 `vram_*` 只是 BIOS 划分出来的小窗口，GTT 也只是映射记账，都不能代表真实显存占用，因此不展示任何显存数字。

## English

A lightweight, frameless desktop resource monitor widget for Linux (GTK3 + Cairo, Python 3, no third-party packages). It sits in the top-right corner of your desktop and shows live CPU (ring gauge, 60s sparkline, per-core strip), memory/swap, network throughput (mirrored 60s chart), root disk usage + NVMe temperature, and GPU load/temperature/power/clock. Data comes straight from `/proc` and `/sys`.

- **Requirements**: `python3`, `python3-gi`, `python3-gi-cairo`, `gir1.2-gtk-3.0`, `fonts-noto-cjk` (Ubuntu/Debian), and a compositing X11 desktop.
- **Run**: `./run.sh`; install autostart + app entry with `./install.sh` (`--remove` to uninstall).
- **Interact**: drag to move (position is remembered), top-right buttons toggle always-on-top / pin-to-desktop, collapse into a slim pill, or quit; right-click for the menu (including autostart).
- **Unified memory**: on APUs / iGPUs the GPU shares the system RAM pool, so no standalone VRAM figure is shown (GPU memory is already part of the memory readout); the GPU tile displays the core clock instead. Discrete GPUs show `VRAM used / total`.

## License

[MIT](LICENSE)
