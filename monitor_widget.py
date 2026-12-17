#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""桌面监控挂件 (Desktop Monitor Widget)

A frameless, semi-transparent GTK3 + Cairo desktop widget that keeps a live
view of CPU / memory / network / disk / GPU on the desktop. Data is read
straight from /proc and /sys, so it needs no third-party runtime packages.

Requirements (Ubuntu / Debian):
    sudo apt install python3 python3-gi python3-gi-cairo gir1.2-gtk-3.0 fonts-noto-cjk

Run:
    ./run.sh            # or: /usr/bin/python3 monitor_widget.py

License: MIT
"""
import os
import sys
import glob
import json
import time
import math
import fcntl
import importlib.util
from collections import deque

BASE_DIR = os.path.dirname(os.path.realpath(__file__))

# --- PyGObject cairo bridge (python3-gi-cairo is not installed system-wide) ---
import gi  # noqa: E402

try:
    import gi._gi_cairo  # noqa: F401
except Exception:
    _so = sorted(glob.glob(os.path.join(BASE_DIR, "vendor", "_gi_cairo*.so")))
    if _so:
        _spec = importlib.util.spec_from_file_location("gi._gi_cairo", _so[0])
        _mod = importlib.util.module_from_spec(_spec)
        sys.modules["gi._gi_cairo"] = _mod
        _spec.loader.exec_module(_mod)
gi.require_foreign("cairo")
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")

import cairo  # noqa: E402
from gi.repository import Gtk, Gdk, GLib, Pango, PangoCairo  # noqa: E402

# --------------------------------------------------------------------------- #
#  Paths & constants
# --------------------------------------------------------------------------- #
CONFIG_DIR = os.path.expanduser("~/.config/desktop-monitor-widget")
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")
LOCK_PATH = os.path.join(CONFIG_DIR, "instance.lock")
AUTOSTART_PATH = os.path.expanduser("~/.config/autostart/desktop-monitor-widget.desktop")
RUN_SH = os.path.join(BASE_DIR, "run.sh")

FONT_UI = "Noto Sans CJK SC"

# palette
TEXT = (0.957, 0.969, 0.988)
TEXT2 = (0.850, 0.882, 0.930)
TEXT3 = (0.820, 0.855, 0.915)

CYAN = (0.133, 0.827, 0.933)      # 22D3EE
BLUE = (0.231, 0.510, 0.965)      # 3B82F6
TEAL = (0.176, 0.831, 0.749)      # 2DD4BF
GREEN = (0.204, 0.827, 0.600)     # 34D399
VIOLET = (0.655, 0.545, 0.980)    # A78BFA
INDIGO = (0.506, 0.549, 0.973)    # 818CF8
AMBER = (0.984, 0.749, 0.141)     # FBBF24
ORANGE = (0.984, 0.573, 0.235)    # FB923C
RED = (0.969, 0.443, 0.443)       # F87171
RED_D = (0.937, 0.267, 0.267)     # EF4444

VIRT_NET_PREFIXES = (
    "lo", "docker", "br-", "veth", "virbr", "tun", "tap", "wg", "zt",
    "tailscale", "FlClash", "Mihomo", "mihomo", "cni", "flannel", "kube",
    "dummy", "sit", "ip6tnl",
)

PAGE_SIZE = os.sysconf("SC_PAGE_SIZE")
CLK_TCK = os.sysconf("SC_CLK_TCK")


def rgba(c, a):
    return (c[0], c[1], c[2], a)


def _read_text(path, default=""):
    try:
        with open(path, "r") as f:
            return f.read().strip()
    except Exception:
        return default


def _read_int(path, default=None):
    t = _read_text(path, "")
    try:
        return int(float(t))
    except Exception:
        return default


def _fmt_speed(bps):
    bps = max(0.0, bps)
    if bps < 1024:
        return "%.0f B/s" % bps
    if bps < 1024 ** 2:
        v = bps / 1024.0
        return ("%.1f KB/s" % v) if v < 100 else ("%.0f KB/s" % v)
    if bps < 1024 ** 3:
        v = bps / 1024.0 ** 2
        return ("%.2f MB/s" % v) if v < 10 else ("%.1f MB/s" % v)
    return "%.2f GB/s" % (bps / 1024.0 ** 3)


def _fmt_speed_short(bps):
    bps = max(0.0, bps)
    if bps < 1024:
        return "%.0fB/s" % bps
    if bps < 1024 ** 2:
        v = bps / 1024.0
        return ("%.0fK/s" % v) if v >= 10 else ("%.1fK/s" % v)
    if bps < 1024 ** 3:
        v = bps / 1024.0 ** 2
        return ("%.1fM/s" % v) if v < 100 else ("%.0fM/s" % v)
    return "%.2fG/s" % (bps / 1024.0 ** 3)


def _fmt_disk(v):
    if v >= 1024 ** 4:
        return "%.2f TB" % (v / 1024.0 ** 4)
    if v >= 1024 ** 3:
        return "%.0f GB" % (v / 1024.0 ** 3)
    return "%.0f MB" % (v / 1024.0 ** 2)


def _fmt_proc_mem(v):
    """Compact memory figure for the process list (bytes)."""
    if v >= 1024 ** 3:
        return "%.2f GB" % (v / 1024.0 ** 3)
    if v >= 1024 ** 2:
        return "%.0f MB" % (v / 1024.0 ** 2)
    return "%.0f KB" % (v / 1024.0)


def _proc_colors(mode):
    if mode == "gpu":
        return AMBER, ORANGE
    if mode == "cpu":
        return CYAN, BLUE
    return VIOLET, INDIGO


def _fit_text(cr, text, size, weight, max_w):
    if _text_w(cr, text, size, weight) <= max_w:
        return text
    t = text
    while len(t) > 1 and _text_w(cr, t + "…", size, weight) > max_w:
        t = t[:-1]
    return t + "…"


def _core_color(v):
    if v >= 80:
        return RED
    if v >= 50:
        return AMBER
    return (0.220, 0.741, 0.973)  # 38BDF8


def _state_colors(kind, pct):
    """Return gradient colour pair for a metric, shifting to warm colours under load."""
    if pct >= 90:
        return RED, RED_D
    mid = 80 if kind == "disk" else 75
    if pct >= mid:
        return AMBER, ORANGE
    if kind == "cpu":
        return CYAN, BLUE
    if kind == "mem":
        return VIOLET, INDIGO
    return GREEN, TEAL


# --------------------------------------------------------------------------- #
#  System sampler (pure /proc + /sys)
# --------------------------------------------------------------------------- #
class Sampler:
    def __init__(self):
        self.cpu_ticks = self._cpu_ticks()
        self.ncpu = len(self.cpu_ticks) or 1
        self.freq_paths = sorted(glob.glob("/sys/devices/system/cpu/cpu*/cpufreq/scaling_cur_freq"))
        self._resolve_paths()
        self.nvml = NvmlGpu() if self.p_gpu_busy is None else None
        self.net_prev = self._net_bytes()
        self._last_net_time = time.monotonic()
        self.hist_cpu = deque([0.0] * 60, maxlen=60)
        self.hist_down = deque([0.0] * 60, maxlen=60)
        self.hist_up = deque([0.0] * 60, maxlen=60)
        self.cores = [0.0] * self.ncpu
        self.cpu_pct = 0.0
        self.freq_ghz = None
        self.cpu_temp = None
        self.gpu_temp = None
        self.gpu_power = None
        self.disk_temp = None
        self.gpu_pct = None
        self.gpu_clk_ghz = None
        # unified memory (APU / iGPU): GPU and CPU share one RAM pool, so
        # there is no separate VRAM figure worth showing; memory is already
        # accounted for in the 内存 section. Only discrete GPUs get gpu_mem.
        self.gpu_unified = False
        self.gpu_mem = None
        self.mem_total = self.mem_used = self.mem_avail = 0.0
        self.mem_pct = 0.0
        self.swap_total = self.swap_used = 0.0
        self.disk_total = self.disk_free = 0.0
        self.disk_pct = 0.0
        self.disk2_mount = self._pick_data_mount()
        self.disk2_total = self.disk2_free = 0.0
        self.disk2_pct = 0.0
        self.load1 = 0.0
        self.threads = 0
        self.net_down = self.net_up = 0.0
        self.iface = "--"

        # disk I/O + iowait
        self.disk_dev = self._pick_disk()
        self.disk_read_bps = 0.0
        self.disk_write_bps = 0.0
        self.iowait_pct = 0.0
        self._prev_disk = self._disk_sectors()
        self._last_io_t = time.monotonic()

        # process list: top consumers grouped by process name
        self.proc_total = 0
        self.top_mem = []      # [(name, bytes, count), ...] descending
        self.top_cpu = []      # [(name, pct, count), ...] descending
        self.top_gpu = []      # [(name, bytes, count), ...] descending
        self.gpu_proc_ok = False
        self.cpu_proc_ready = False
        self._gpu_fds = {}
        self._next_gpu_scan = 0.0
        self._next_mem_scan = 0.0
        self._next_disk_temp = 0.0
        self._proc_mode = None
        self._prev_proc_cpu = {}
        self._last_proc_t = time.monotonic()

    # -- discovery ---------------------------------------------------------- #
    def _resolve_paths(self):
        self.p_cpu_temp = None
        self.p_gpu_temp = None
        self.p_gpu_power = None
        self.p_gpu_clk = None
        self.p_disk_temp = None
        for d in glob.glob("/sys/class/hwmon/hwmon*"):
            name = _read_text(os.path.join(d, "name"))
            if name in ("k10temp", "coretemp", "zenpower"):
                p = os.path.join(d, "temp1_input")
                if os.path.exists(p):
                    self.p_cpu_temp = p
            elif name == "acpitz" and self.p_cpu_temp is None:
                # ARM64 (e.g. Grace) has no k10temp/coretemp; ACPI thermal
                # zone is the only CPU/SoC temperature source.
                p = os.path.join(d, "temp1_input")
                if os.path.exists(p):
                    self.p_cpu_temp = p
            elif name == "amdgpu":
                p = os.path.join(d, "temp1_input")
                if os.path.exists(p):
                    self.p_gpu_temp = p
                for cand in ("power1_average", "power1_input"):
                    p = os.path.join(d, cand)
                    if os.path.exists(p):
                        self.p_gpu_power = p
                        break
                p = os.path.join(d, "freq1_input")
                if os.path.exists(p):
                    self.p_gpu_clk = p
            elif name == "nvme":
                p = os.path.join(d, "temp1_input")
                if os.path.exists(p):
                    self.p_disk_temp = p
        self.p_gpu_busy = None
        self.p_vram_used = None
        self.p_vram_total = None
        self.p_gtt_total = None
        for card in sorted(glob.glob("/sys/class/drm/card[0-9]*")):
            dev = os.path.join(card, "device")
            busy = os.path.join(dev, "gpu_busy_percent")
            if os.path.exists(busy):
                self.p_gpu_busy = busy
                vu = os.path.join(dev, "mem_info_vram_used")
                vt = os.path.join(dev, "mem_info_vram_total")
                if os.path.exists(vu) and os.path.exists(vt):
                    self.p_vram_used, self.p_vram_total = vu, vt
                gt = os.path.join(dev, "mem_info_gtt_total")
                if os.path.exists(gt):
                    self.p_gtt_total = gt
                break

    @staticmethod
    def _cpu_ticks():
        out = []
        try:
            with open("/proc/stat") as f:
                for line in f:
                    if not line.startswith("cpu"):
                        continue
                    parts = line.split()
                    if parts[0] == "cpu":
                        continue
                    out.append([int(x) for x in parts[1:9]])
        except Exception:
            pass
        return out

    @staticmethod
    def _net_bytes():
        out = {}
        try:
            with open("/proc/net/dev") as f:
                for line in f:
                    if ":" not in line:
                        continue
                    name, rest = line.split(":", 1)
                    name = name.strip()
                    if name.startswith(VIRT_NET_PREFIXES):
                        continue
                    fld = rest.split()
                    if len(fld) >= 9:
                        out[name] = (int(fld[0]), int(fld[8]))
        except Exception:
            pass
        return out

    def _primary_iface(self, nb):
        try:
            with open("/proc/net/route") as f:
                for line in f.read().splitlines()[1:]:
                    fld = line.split()
                    if len(fld) >= 4 and fld[1] == "00000000" and (int(fld[3], 16) & 1):
                        if fld[0] in nb:
                            return fld[0]
        except Exception:
            pass
        if nb:
            return max(nb, key=lambda k: nb[k][0] + nb[k][1])
        return "--"

    # -- disk I/O ----------------------------------------------------------- #
    @staticmethod
    def _pick_disk():
        best = None
        try:
            with open("/proc/diskstats") as f:
                for line in f:
                    parts = line.split()
                    if len(parts) < 10:
                        continue
                    name = parts[2]
                    if name.startswith(("loop", "ram", "sr", "fd", "dm-", "md", "zram")):
                        continue
                    if not name.startswith(("nvme", "sd", "vd", "mmcblk", "xvd", "hd")):
                        continue
                    if name.startswith("nvme"):
                        if "p" in name[:-1]:
                            continue
                    elif name.startswith("mmcblk"):
                        if "p" in name:
                            continue
                    elif name[-1].isdigit():
                        continue
                    total = int(parts[5]) + int(parts[9])
                    if best is None or total > best[1]:
                        best = (name, total)
        except Exception:
            pass
        return best[0] if best else None

    def _disk_sectors(self):
        if not self.disk_dev:
            return None
        try:
            with open("/proc/diskstats") as f:
                for line in f:
                    parts = line.split()
                    if len(parts) >= 10 and parts[2] == self.disk_dev:
                        return (int(parts[5]), int(parts[9]))
        except Exception:
            pass
        return None

    @staticmethod
    def _pick_data_mount():
        """Largest physical mount other than / (e.g. a separate /data volume)."""
        best = None
        seen = set()
        try:
            with open("/proc/mounts") as f:
                for line in f:
                    fld = line.split()
                    if len(fld) < 3:
                        continue
                    dev, mp, fs = fld[0], fld[1], fld[2]
                    mp = mp.replace("\\040", " ").replace("\\011", "\t").replace("\\134", "\\")
                    if not dev.startswith("/dev/") or dev.startswith("/dev/loop"):
                        continue
                    if fs not in ("ext2", "ext3", "ext4", "xfs", "btrfs", "f2fs",
                                  "vfat", "exfat", "ntfs", "ntfs3"):
                        continue
                    if mp == "/" or dev in seen:
                        continue
                    seen.add(dev)
                    try:
                        sv = os.statvfs(mp)
                        total = sv.f_blocks * sv.f_frsize
                    except Exception:
                        continue
                    if total > 0 and (best is None or total > best[1]):
                        best = (mp, total)
        except Exception:
            pass
        return best[0] if best else None

    # -- processes ---------------------------------------------------------- #
    @staticmethod
    def _drm_bytes(v):
        """Parse DRM fdinfo memory values such as '2048 KiB' / '2 MiB'."""
        sp = v.split()
        if not sp:
            return 0
        try:
            num = float(sp[0])
        except Exception:
            return 0
        unit = sp[1].lower() if len(sp) > 1 else "b"
        mult = {"b": 1, "kib": 1024, "mib": 1024 ** 2, "gib": 1024 ** 3}.get(unit)
        return int(num * mult) if mult else 0

    @staticmethod
    def _group(data, names, n=4):
        grp = {}
        for p, v in data.items():
            nm = names.get(p, "?") or "?"
            g = grp.get(nm)
            if g is None:
                grp[nm] = [v, 1]
            else:
                g[0] += v
                g[1] += 1
        rows = sorted(grp.items(), key=lambda kv: -kv[1][0])[:n]
        return [(nm, v, c) for nm, (v, c) in rows]

    @staticmethod
    def _drm_fds(pid):
        path = "/proc/%s/fd" % pid
        try:
            for fd in os.listdir(path):
                try:
                    if os.readlink(path + "/" + fd).startswith("/dev/dri/"):
                        yield fd
                except OSError:
                    continue
        except OSError:
            return

    def _scan_gpu(self, pids, discover):
        # Re-read live values every second. Cache only descriptor numbers,
        # never open files or memory totals. Closed/reused fds can disappear.
        gpu, names, found = {}, {}, {}
        for pid in pids:
            fds = self._drm_fds(pid) if discover else self._gpu_fds.get(pid, ())
            clients = {}
            for fd in fds:
                try:
                    with open("/proc/%s/fdinfo/%s" % (pid, fd)) as f:
                        info = {}
                        for line in f:
                            if line.startswith("drm-"):
                                key, _, value = line.partition(":")
                                info[key.strip()] = value.strip()
                except (OSError, UnicodeError):
                    continue
                if "drm-driver" not in info:
                    continue
                found.setdefault(pid, []).append(fd)
                cid = info.get("drm-client-id", fd)
                vram = self._drm_bytes(info.get("drm-memory-vram", info.get("drm-total-vram", "0")))
                gtt = self._drm_bytes(info.get("drm-memory-gtt", info.get("drm-total-gtt", "0")))
                # Multiple descriptors can refer to the same client.
                old = clients.get(cid, (0, 0))
                clients[cid] = max(old[0], vram), max(old[1], gtt)
            if clients:
                names[pid] = _read_text("/proc/%s/comm" % pid, "?")
                gpu[pid] = sum(v + g for v, g in clients.values())
        self._gpu_fds = found
        self.gpu_proc_ok = bool(found)
        self.top_gpu = self._group(gpu, names)

    def _scan_gpu_nvml(self):
        # NVIDIA's fdinfo has no drm- keys, and CUDA clients never open
        # /dev/dri — NVML's running-process lists are the only source.
        procs = self.nvml.read_procs()
        self.gpu_proc_ok = procs is not None
        procs = procs or {}
        names = {p: _read_text("/proc/%s/comm" % p, "?") for p in procs}
        self.top_gpu = self._group(procs, names)

    def update_processes(self, mode):
        """Sample the visible ranking. None means the widget is collapsed."""
        now = time.monotonic()
        changed = mode != self._proc_mode
        self._proc_mode = mode
        if changed:
            self._prev_proc_cpu.clear()
            self.cpu_proc_ready = False
            self.top_cpu = []
        if mode is None or (mode == "mem" and not changed and now < self._next_mem_scan):
            return
        try:
            pids = [p for p in os.listdir("/proc") if p.isdigit()]
        except OSError:
            return
        self.proc_total = len(pids)

        # Probe for the GPU tab at startup, retry on unsupported systems.
        # Only rediscover clients frequently while the GPU tab is visible.
        if mode == "gpu" or (not self.gpu_proc_ok and now >= self._next_gpu_scan):
            discover = changed or now >= self._next_gpu_scan
            if self.nvml is not None and self.nvml.lib is not None:
                self._scan_gpu_nvml()
            else:
                self._scan_gpu(pids, discover)
            if discover:
                self._next_gpu_scan = now + (5 if mode == "gpu" else 60)
            if mode == "gpu" and self.gpu_proc_ok:
                return

        cpu = mode == "cpu"
        dt = max(0.05, now - self._last_proc_t)
        self._last_proc_t = now
        names, values, ticks = {}, {}, {}
        for pid in pids:
            try:
                # Linux stat fields 14/15 (CPU), 22 (start time), 24 (RSS).
                # comm can itself contain spaces and closing parentheses.
                with open("/proc/%s/stat" % pid, "rb", buffering=0) as f:
                    data = f.read(4096)
                end = data.rindex(b")")
                fields = data[end + 2:].split(None, 22)
                if cpu:
                    key = (pid, fields[19])
                    ticks[key] = int(fields[11]) + int(fields[12])
                    prev = self._prev_proc_cpu.get(key)
                    if prev is None:
                        continue
                    value = 100.0 * (ticks[key] - prev) / CLK_TCK / dt / self.ncpu
                    if value < 0.05:
                        continue
                else:
                    value = int(fields[21]) * PAGE_SIZE
                    if value <= 0:
                        continue
                names[pid] = data[data.index(b"(") + 1:end].decode("utf-8", "replace").strip()
                values[pid] = value
            except (OSError, ValueError, IndexError):
                continue
        if cpu:
            self.cpu_proc_ready = bool(self._prev_proc_cpu)
            self._prev_proc_cpu = ticks
            self.top_cpu = self._group(values, names)
        else:
            self.top_mem = self._group(values, names)
            self._next_mem_scan = now + 2.0

    # -- sampling ----------------------------------------------------------- #
    def update_sensors(self, force=False):
        # frequency
        fr = [x for x in (_read_int(p) for p in self.freq_paths) if x]
        if fr:
            self.freq_ghz = sum(fr) / len(fr) / 1e6
        else:
            try:
                mhzs = [float(l.split(":")[1]) for l in open("/proc/cpuinfo") if l.startswith("cpu MHz")]
                self.freq_ghz = (sum(mhzs) / len(mhzs) / 1000.0) if mhzs else None
            except Exception:
                self.freq_ghz = None

        # sensors
        t = _read_int(self.p_cpu_temp) if self.p_cpu_temp else None
        self.cpu_temp = t / 1000.0 if t else None
        t = _read_int(self.p_gpu_temp) if self.p_gpu_temp else None
        self.gpu_temp = t / 1000.0 if t else None
        pw = _read_int(self.p_gpu_power) if self.p_gpu_power else None
        self.gpu_power = pw / 1e6 if pw else None
        # NVMe temp is an admin command (~2 ms per read) and drifts slowly;
        # poll it every 5 s instead of every tick.
        now = time.monotonic()
        if force or now >= self._next_disk_temp:
            t = _read_int(self.p_disk_temp) if self.p_disk_temp else None
            self.disk_temp = t / 1000.0 if t else None
            self._next_disk_temp = now + 5.0
        b = _read_int(self.p_gpu_busy) if self.p_gpu_busy else None
        self.gpu_pct = float(b) if b is not None else None
        c = _read_int(self.p_gpu_clk) if self.p_gpu_clk else None
        self.gpu_clk_ghz = c / 1e9 if c else None
        self.gpu_unified = False
        self.gpu_mem = None
        if self.p_vram_used and self.p_vram_total:
            vu = _read_int(self.p_vram_used)
            vt = _read_int(self.p_vram_total)
            gt = (_read_int(self.p_gtt_total) or 0) if self.p_gtt_total else 0
            # APU / iGPU (e.g. Ryzen AI Max with unified memory): the 512MB
            # "vram" is only a BIOS carve-out of system RAM and GTT is just a
            # mapping window — neither is a meaningful separate VRAM usage,
            # GPU allocations live in the same pool as the 内存 section.
            if vt and gt > (1 << 30) and vt <= (2 << 30):
                self.gpu_unified = True
            elif vu is not None and vt:
                self.gpu_mem = (vu, vt)

        if self.nvml is not None and self.nvml.lib is not None:
            pct, temp, power, clk, mem = self.nvml.read()
            self.gpu_pct = pct
            self.gpu_temp = temp
            self.gpu_power = power
            self.gpu_clk_ghz = clk
            self.gpu_unified = self.nvml.unified
            self.gpu_mem = mem

    def update(self, proc_mode="mem"):
        # CPU
        cur = self._cpu_ticks()
        total_d = idle_d = iow_d = 0
        cores = []
        for c, p in zip(cur, self.cpu_ticks):
            d = [max(0, a - b) for a, b in zip(c, p)]
            tot = sum(d)
            idl = d[3] + d[4]
            total_d += tot
            idle_d += idl
            iow_d += d[4]
            cores.append(100.0 * (tot - idl) / tot if tot > 0 else 0.0)
        self.cpu_ticks = cur
        self.cpu_pct = 100.0 * (total_d - idle_d) / total_d if total_d > 0 else 0.0
        self.iowait_pct = 100.0 * iow_d / total_d if total_d > 0 else 0.0
        if len(cores) == self.ncpu:
            self.cores = cores
        self.hist_cpu.append(self.cpu_pct)

        if proc_mode is not None:
            self.update_sensors()

        # memory
        mi = {}
        try:
            with open("/proc/meminfo") as f:
                for line in f:
                    k, v = line.split(":", 1)
                    parts = v.split()
                    if parts:
                        mi[k] = int(parts[0])
        except Exception:
            pass
        kb2gb = 1.0 / (1024.0 * 1024.0)
        total = mi.get("MemTotal", 0)
        avail = mi.get("MemAvailable", mi.get("MemFree", 0))
        self.mem_total = total * kb2gb
        self.mem_avail = avail * kb2gb
        self.mem_used = (total - avail) * kb2gb
        self.mem_pct = 100.0 * (total - avail) / total if total else 0.0
        st = mi.get("SwapTotal", 0)
        sf = mi.get("SwapFree", 0)
        self.swap_total = st * kb2gb
        self.swap_used = (st - sf) * kb2gb

        # disk space and load are hidden on the collapsed pill — skip them
        if proc_mode is not None:
            # disk
            try:
                sv = os.statvfs("/")
                dt = sv.f_blocks * sv.f_frsize
                df = sv.f_bavail * sv.f_frsize
                self.disk_total = dt
                self.disk_free = df
                self.disk_pct = 100.0 * (dt - df) / dt if dt else 0.0
            except Exception:
                pass
            if self.disk2_mount:
                try:
                    sv = os.statvfs(self.disk2_mount)
                    dt = sv.f_blocks * sv.f_frsize
                    df = sv.f_bavail * sv.f_frsize
                    self.disk2_total = dt
                    self.disk2_free = df
                    self.disk2_pct = 100.0 * (dt - df) / dt if dt else 0.0
                except Exception:
                    self.disk2_mount = None

            # load / threads
            la = _read_text("/proc/loadavg", "0 0 0 0/0 0").split()
            try:
                self.load1 = float(la[0]) if la else 0.0
            except Exception:
                self.load1 = 0.0
            try:
                self.threads = int(la[3].split("/")[1])
            except Exception:
                self.threads = 0

        # network
        nb = self._net_bytes()
        down = up = 0
        for name, (rx, tx) in nb.items():
            if name in self.net_prev:
                prx, ptx = self.net_prev[name]
                down += max(0, rx - prx)
                up += max(0, tx - ptx)
        now = time.monotonic()
        dt_s = max(0.05, now - self._last_net_time)
        self._last_net_time = now
        self.net_prev = nb
        self.net_down = down / dt_s
        self.net_up = up / dt_s
        self.hist_down.append(self.net_down)
        self.hist_up.append(self.net_up)
        self.iface = self._primary_iface(nb)

        # disk I/O throughput (hidden on the collapsed pill)
        if proc_mode is not None:
            now2 = time.monotonic()
            cur_disk = self._disk_sectors()
            if cur_disk and self._prev_disk:
                dt2 = max(0.05, now2 - self._last_io_t)
                self.disk_read_bps = max(0, cur_disk[0] - self._prev_disk[0]) * 512.0 / dt2
                self.disk_write_bps = max(0, cur_disk[1] - self._prev_disk[1]) * 512.0 / dt2
            self._prev_disk = cur_disk
            self._last_io_t = now2
        else:
            # re-baseline on expand so the first rate isn't averaged over the pause
            self._prev_disk = None

        # process table
        self.update_processes(proc_mode)


# --------------------------------------------------------------------------- #
#  NVIDIA GPU via NVML (ctypes, stdlib only; used when amdgpu sysfs is absent)
# --------------------------------------------------------------------------- #
class NvmlGpu:
    def __init__(self):
        import ctypes
        self._ct = ctypes
        self.lib = None
        self.handle = None
        self.unified = False

        class Util(ctypes.Structure):
            _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]

        class Mem(ctypes.Structure):
            _fields_ = [("total", ctypes.c_ulonglong),
                        ("free", ctypes.c_ulonglong),
                        ("used", ctypes.c_ulonglong)]

        class ProcInfo(ctypes.Structure):
            _fields_ = [("pid", ctypes.c_uint),
                        ("used", ctypes.c_ulonglong),
                        ("gpu_inst", ctypes.c_uint),
                        ("compute_inst", ctypes.c_uint)]

        self._Util, self._Mem, self._ProcInfo = Util, Mem, ProcInfo
        try:
            lib = ctypes.CDLL("libnvidia-ml.so.1")
            if lib.nvmlInit_v2() != 0:
                return
            h = ctypes.c_void_p()
            if lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(h)) != 0:
                lib.nvmlShutdown()
                return
        except Exception:
            return
        self.lib, self.handle = lib, h
        # Unified-memory SoCs (e.g. Grace-Blackwell GB10) do not support
        # memory info queries; treat them like APUs — no separate VRAM.
        m = Mem()
        self.unified = (lib.nvmlDeviceGetMemoryInfo(h, ctypes.byref(m)) != 0
                        or m.total == 0)

    def read(self):
        """Return (pct, temp_c, power_w, clk_ghz, (used, total) or None)."""
        ct, lib, h = self._ct, self.lib, self.handle
        pct = temp = power = clk = mem = None
        u = self._Util()
        if lib.nvmlDeviceGetUtilizationRates(h, ct.byref(u)) == 0:
            pct = float(u.gpu)
        t = ct.c_uint()
        if lib.nvmlDeviceGetTemperature(h, 0, ct.byref(t)) == 0:  # NVML_TEMPERATURE_GPU
            temp = float(t.value)
        p = ct.c_uint()
        if lib.nvmlDeviceGetPowerUsage(h, ct.byref(p)) == 0:
            power = p.value / 1000.0
        c = ct.c_uint()
        if lib.nvmlDeviceGetClockInfo(h, 1, ct.byref(c)) == 0:  # NVML_CLOCK_SM
            clk = c.value / 1000.0
        if not self.unified:
            m = self._Mem()
            if lib.nvmlDeviceGetMemoryInfo(h, ct.byref(m)) == 0 and m.total:
                mem = (m.used, m.total)
        return pct, temp, power, clk, mem

    def read_procs(self):
        """{pid_str: gpu_bytes} from compute+graphics process lists; None if unsupported."""
        ct, lib, h = self._ct, self.lib, self.handle
        out = {}
        ok = False
        try:
            fns = (lib.nvmlDeviceGetComputeRunningProcesses_v2,
                   lib.nvmlDeviceGetGraphicsRunningProcesses_v2)
        except AttributeError:
            return None
        for fn in fns:
            n = ct.c_uint(0)
            r = fn(h, ct.byref(n), None)
            if r not in (0, 7):  # 7 = NVML_ERROR_INSUFFICIENT_SIZE (sizing call)
                continue
            ok = True
            if n.value == 0:
                continue
            arr = (self._ProcInfo * n.value)()
            if fn(h, ct.byref(n), arr) != 0:
                continue
            for i in range(n.value):
                e = arr[i]
                if e.used != (1 << 64) - 1:  # NVML_VALUE_NOT_AVAILABLE
                    p = str(e.pid)
                    # same pid can appear in both lists — count its memory once
                    out[p] = max(out.get(p, 0), e.used)
        return out if ok else None

    def close(self):
        if self.lib is not None:
            try:
                self.lib.nvmlShutdown()
            except Exception:
                pass
            self.lib = None


# --------------------------------------------------------------------------- #
#  Config helpers
# --------------------------------------------------------------------------- #
def load_config():
    try:
        with open(CONFIG_PATH, "r") as f:
            cfg = json.load(f)
        if isinstance(cfg, dict):
            return cfg
    except Exception:
        pass
    return {}


def save_config(cfg):
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        tmp = CONFIG_PATH + ".tmp"
        with open(tmp, "w") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        os.replace(tmp, CONFIG_PATH)
    except Exception as exc:
        print("save config failed:", exc, file=sys.stderr)


# --------------------------------------------------------------------------- #
#  Cairo drawing helpers
# --------------------------------------------------------------------------- #
def _rrect(cr, x, y, w, h, r):
    r = max(0.0, min(r, w / 2.0, h / 2.0))
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2.0, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2.0)
    cr.arc(x + r, y + h - r, r, math.pi / 2.0, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
    cr.close_path()


def _make_layout(cr, s, size, weight, family=None):
    layout = PangoCairo.create_layout(cr)
    desc = Pango.FontDescription()
    desc.set_family(family or FONT_UI)
    desc.set_absolute_size(size * Pango.SCALE)
    desc.set_weight(weight)
    layout.set_font_description(desc)
    layout.set_text(s, -1)
    return layout


def _text(cr, s, x, base, size, color, weight=400, anchor="l", family=None):
    """Draw text with its baseline at `base`. Returns logical width."""
    layout = _make_layout(cr, s, size, weight, family)
    _ink, logical = layout.get_pixel_extents()
    w = logical.width
    if anchor == "r":
        x -= w
    elif anchor == "c":
        x -= w / 2.0
    baseline = layout.get_baseline() / float(Pango.SCALE)
    cr.save()
    cr.set_source_rgba(*color)
    cr.move_to(x, base - baseline)
    PangoCairo.show_layout(cr, layout)
    cr.restore()
    return w


def _text_w(cr, s, size, weight=400, family=None):
    layout = _make_layout(cr, s, size, weight, family)
    _ink, logical = layout.get_pixel_extents()
    return logical.width


# --------------------------------------------------------------------------- #
#  Widget
# --------------------------------------------------------------------------- #
class MonitorWidget(Gtk.Window):
    M = 13           # transparent margin around the card (holds the shadow)
    CW = 340         # card width
    CH_FULL = 760    # expanded card height
    CH_MINI = 56     # collapsed pill height
    PAD = 18
    IW = 304         # inner width = CW - 2 * PAD
    STEP = 1000      # refresh interval (ms)

    def __init__(self):
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.set_decorated(False)
        self.set_app_paintable(True)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_accept_focus(False)
        self.set_type_hint(Gdk.WindowTypeHint.UTILITY)
        screen = self.get_screen()
        vis = screen.get_rgba_visual()
        if vis is not None:
            self.set_visual(vis)
        self.set_title("桌面监控挂件")

        cfg = load_config()
        self.cfg = cfg
        self.mode = cfg.get("mode", "top")
        if self.mode not in ("top", "desktop"):
            self.mode = "top"
        self.collapsed = bool(cfg.get("collapsed", False))
        pm = cfg.get("proc_mode", "mem")
        self.proc_mode = pm if pm in ("mem", "gpu", "cpu") else "mem"
        self.chip_rects = {}
        # shrink the process list on short screens so the card still fits
        wa_h = 1080
        try:
            disp = Gdk.Display.get_default()
            mon = disp.get_primary_monitor() or disp.get_monitor(0)
            wa_h = mon.get_workarea().height
        except Exception:
            pass
        self.proc_rows = 4 if wa_h >= 880 else (3 if wa_h >= 810 else 2)
        self.ch_full = 640 + self.proc_rows * 27 + 12
        self.card_h = self.CH_MINI if self.collapsed else self.ch_full

        self.sampler = Sampler()
        self.net_scale = 64.0 * 1024.0
        self.hover_btn = None
        self.pressed_btn = None
        self.dragging = False
        self.drag_off = (0.0, 0.0)
        self.drag_f = [0.0, 0.0]
        self.buttons = {}
        self._cursor_hand = False

        self._compute_position(cfg)
        self.set_default_size(self.M * 2 + self.CW, self.M * 2 + self.card_h)

        self.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
            | Gdk.EventMask.LEAVE_NOTIFY_MASK
        )
        self.connect("draw", self.on_draw)
        self.connect("button-press-event", self.on_press)
        self.connect("button-release-event", self.on_release)
        self.connect("motion-notify-event", self.on_motion)
        self.connect("leave-notify-event", self.on_leave)
        self.connect("destroy", self.on_destroy)

        try:
            prov = Gtk.CssProvider()
            prov.load_from_data(
                b"""
                menu {
                    background-color: rgb(28, 31, 45);
                    border: 1px solid rgba(255, 255, 255, 0.13);
                    border-radius: 10px;
                    padding: 6px;
                }
                menuitem {
                    color: #EEF1F8;
                    padding: 7px 14px;
                    border-radius: 6px;
                    min-height: 18px;
                }
                menuitem:hover {
                    background-color: rgba(255, 255, 255, 0.10);
                }
                menuitem:disabled {
                    color: rgba(255, 255, 255, 0.35);
                }
                menuitem radio, menuitem check {
                    color: #22D3EE;
                    background: none;
                    border: none;
                    box-shadow: none;
                }
                menu separator {
                    margin: 5px 6px;
                    min-height: 1px;
                    background-color: rgba(255, 255, 255, 0.09);
                }
                """
            )
            Gtk.StyleContext.add_provider_for_screen(
                screen, prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )
        except Exception:
            pass

    # -- window placement / state ------------------------------------------ #
    def _monitor(self):
        disp = Gdk.Display.get_default()
        mon = None
        try:
            mon = disp.get_monitor_at_window(self.get_window())
        except Exception:
            pass
        if mon is None:
            try:
                mon = disp.get_primary_monitor()
            except Exception:
                mon = None
        if mon is None:
            mon = disp.get_monitor(0)
        return mon

    def _compute_position(self, cfg):
        disp = Gdk.Display.get_default()
        mon = disp.get_primary_monitor() or disp.get_monitor(0)
        geo = mon.get_geometry()
        wa = mon.get_workarea()
        win_w = self.M * 2 + self.CW
        win_h = self.M * 2 + self.card_h
        x = cfg.get("x")
        y = cfg.get("y")
        if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
            # default spot: top-right corner of the work area, just below the
            # top bar; drag the widget anywhere and the position is remembered
            x = wa.x + wa.width - win_w - 24
            y = wa.y + 16
        x = int(x)
        y = int(y)
        # keep the widget reachable if the screen layout changed
        x = max(geo.x - win_w + 120, min(x, geo.x + geo.width - 120))
        y = max(geo.y, min(y, geo.y + geo.height - 70))
        self.win_x, self.win_y = x, y

    def apply_mode(self):
        if self.mode == "top":
            self.set_keep_above(True)
            self.set_keep_below(False)
        else:
            self.set_keep_above(False)
            self.set_keep_below(True)

    def save_state(self):
        self.cfg.update(
            {
                "x": int(self.win_x),
                "y": int(self.win_y),
                "mode": self.mode,
                "collapsed": self.collapsed,
                "proc_mode": self.proc_mode,
            }
        )
        save_config(self.cfg)

    def toggle_mode(self):
        self.mode = "desktop" if self.mode == "top" else "top"
        self.apply_mode()
        self.save_state()
        self.queue_draw()

    def toggle_collapse(self):
        self.collapsed = not self.collapsed
        self.card_h = self.CH_MINI if self.collapsed else self.ch_full
        self.resize(self.M * 2 + self.CW, self.M * 2 + self.card_h)
        if not self.collapsed:
            self.sampler.update_sensors(force=True)
        self.sampler.update_processes(None if self.collapsed else self.proc_mode)
        self.save_state()
        self.queue_draw()

    # -- autostart ---------------------------------------------------------- #
    def is_autostart(self):
        return os.path.exists(AUTOSTART_PATH)

    def set_autostart(self, enable):
        try:
            if enable:
                os.makedirs(os.path.dirname(AUTOSTART_PATH), exist_ok=True)
                content = (
                    "[Desktop Entry]\n"
                    "Type=Application\n"
                    "Name=桌面监控挂件\n"
                    "Comment=在桌面显示 CPU / 内存 / 网络 / 磁盘 / 显卡状态\n"
                    "Exec=%s\n"
                    "Terminal=false\n"
                    "X-GNOME-Autostart-enabled=true\n"
                    "NoDisplay=true\n" % RUN_SH
                )
                with open(AUTOSTART_PATH, "w") as f:
                    f.write(content)
            else:
                if os.path.exists(AUTOSTART_PATH):
                    os.remove(AUTOSTART_PATH)
        except Exception as exc:
            print("autostart update failed:", exc, file=sys.stderr)

    # -- timers ------------------------------------------------------------- #
    def tick(self):
        try:
            self.sampler.update(None if self.collapsed else self.proc_mode)
            s = self.sampler
            peak = max(s.net_down, s.net_up)
            self.net_scale = max(peak, self.net_scale * 0.985, 64.0 * 1024.0)
            self.queue_draw()
        except Exception as exc:  # keep the widget alive on unexpected data
            print("tick error:", exc, file=sys.stderr)
        return True

    # -- button geometry ---------------------------------------------------- #
    def _btn_rects(self):
        b = 24
        return {
            "close": (self.CW - self.PAD - b + 2, 16, b, b),
            "collapse": (self.CW - self.PAD - b * 2, 16, b, b),
            "pin": (self.CW - self.PAD - b * 3 - 2, 16, b, b),
        }

    def _hit_button(self, x, y):
        for name, (bx, by, bw, bh) in self.buttons.items():
            if bx <= x <= bx + bw and by <= y <= by + bh:
                return name
        for name, (bx, by, bw, bh) in self.chip_rects.items():
            if bx <= x <= bx + bw and by <= y <= by + bh:
                return name
        return None

    # -- events ------------------------------------------------------------- #
    def on_press(self, _widget, event):
        if event.type == Gdk.EventType._2BUTTON_PRESS and event.button == 1:
            if event.y < self.M + 46 and not self._hit_button(event.x, event.y):
                self.toggle_collapse()
                return True
        if event.button == 3:
            self.show_menu(event)
            return True
        if event.button != 1:
            return False
        btn = self._hit_button(event.x, event.y)
        if btn:
            self.pressed_btn = btn
            self.queue_draw()
            return True
        self.dragging = True
        self.drag_off = (event.x_root - self.win_x, event.y_root - self.win_y)
        self.drag_f = [self.win_x, self.win_y]
        return True

    def on_motion(self, _widget, event):
        btn = self._hit_button(event.x, event.y)
        if btn != self.hover_btn:
            self.hover_btn = btn
            self._update_cursor()
            self.queue_draw()
        if self.dragging:
            fx = event.x_root - self.drag_off[0]
            fy = event.y_root - self.drag_off[1]
            nx, ny = int(round(fx)), int(round(fy))
            if (nx, ny) != (self.win_x, self.win_y):
                self.win_x, self.win_y = nx, ny
                self.move(nx, ny)
        return True

    def on_release(self, _widget, event):
        if event.button != 1:
            return False
        if self.dragging:
            self.dragging = False
            self.save_state()
            return True
        if self.pressed_btn:
            btn = self.pressed_btn
            self.pressed_btn = None
            if self._hit_button(event.x, event.y) == btn:
                self.activate_button(btn)
            self.queue_draw()
            return True
        return False

    def on_leave(self, _widget, _event):
        if self.hover_btn is not None:
            self.hover_btn = None
            self._update_cursor()
            self.queue_draw()
        return False

    def on_destroy(self, _widget):
        Gtk.main_quit()

    def _update_cursor(self):
        win = self.get_window()
        if win is None:
            return
        want = self.hover_btn is not None
        if want == self._cursor_hand:
            return
        self._cursor_hand = want
        try:
            if want:
                cur = Gdk.Cursor.new_from_name(self.get_display(), "pointer")
            else:
                cur = None
            win.set_cursor(cur)
        except Exception:
            pass

    def activate_button(self, name):
        if name == "close":
            self.save_state()
            Gtk.main_quit()
        elif name == "collapse":
            self.toggle_collapse()
        elif name == "pin":
            self.toggle_mode()
        elif name.startswith("chip:"):
            mode = name[5:]
            if mode in ("mem", "gpu", "cpu") and mode != self.proc_mode:
                if mode == "gpu" and not self.sampler.gpu_proc_ok:
                    return
                self.proc_mode = mode
                self.save_state()
                self.queue_draw()
                self.sampler.update_processes(mode)

    # -- context menu ------------------------------------------------------- #
    def show_menu(self, event):
        menu = Gtk.Menu()

        top_item = Gtk.RadioMenuItem(label="置顶显示（浮在其他窗口上方）")
        desk_item = Gtk.RadioMenuItem.new_with_label_from_widget(top_item, "贴于桌面（留在所有窗口下方）")
        top_item.set_active(self.mode == "top")
        desk_item.set_active(self.mode == "desktop")

        def _on_top(item):
            if item.get_active() and self.mode != "top":
                self.mode = "top"
                self.apply_mode()
                self.save_state()
                self.queue_draw()

        def _on_desk(item):
            if item.get_active() and self.mode != "desktop":
                self.mode = "desktop"
                self.apply_mode()
                self.save_state()
                self.queue_draw()

        top_item.connect("toggled", _on_top)
        desk_item.connect("toggled", _on_desk)
        menu.append(top_item)
        menu.append(desk_item)
        menu.append(Gtk.SeparatorMenuItem())

        col_item = Gtk.CheckMenuItem(label="收起为迷你条")
        col_item.set_active(self.collapsed)
        col_item.connect("toggled", lambda it: self.toggle_collapse() if it.get_active() != self.collapsed else None)
        menu.append(col_item)

        auto_item = Gtk.CheckMenuItem(label="开机自动启动")
        auto_item.set_active(self.is_autostart())
        auto_item.connect("toggled", lambda it: self.set_autostart(it.get_active()))
        menu.append(auto_item)
        menu.append(Gtk.SeparatorMenuItem())

        quit_item = Gtk.MenuItem(label="退出挂件")
        quit_item.connect("activate", lambda _it: self.activate_button("close"))
        menu.append(quit_item)

        menu.show_all()
        menu.attach_to_widget(self, None)
        try:
            menu.popup_at_pointer(event)
        except Exception:
            menu.popup(None, None, None, None, event.button, event.time)

    # -- drawing ------------------------------------------------------------ #
    def on_draw(self, _widget, cr):
        cr.set_operator(cairo.OPERATOR_CLEAR)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        M, CW, CH = self.M, self.CW, self.card_h

        # soft shadow in the transparent margin
        for d in range(M, 0, -1):
            _rrect(cr, M - d, M - d, CW + 2 * d, CH + 2 * d, 20 + d)
            cr.set_source_rgba(0.0, 0.0, 0.0, 0.032 * (1.0 - d / float(M)))
            cr.fill()

        cr.save()
        cr.translate(M, M)

        # card background
        g = cairo.LinearGradient(0, 0, 0, CH)
        g.add_color_stop_rgba(0.0, 0.110, 0.124, 0.176, 0.945)
        g.add_color_stop_rgba(1.0, 0.050, 0.058, 0.086, 0.955)
        _rrect(cr, 0, 0, CW, CH, 18)
        cr.set_source(g)
        cr.fill()

        # top sheen
        cr.save()
        _rrect(cr, 0, 0, CW, CH, 18)
        cr.clip()
        sg = cairo.LinearGradient(0, 0, 0, 120)
        sg.add_color_stop_rgba(0.0, 1, 1, 1, 0.070)
        sg.add_color_stop_rgba(1.0, 1, 1, 1, 0.0)
        cr.rectangle(0, 0, CW, 120)
        cr.set_source(sg)
        cr.fill()
        cr.restore()

        # border
        bg = cairo.LinearGradient(0, 0, 0, CH)
        bg.add_color_stop_rgba(0.0, 1, 1, 1, 0.18)
        bg.add_color_stop_rgba(0.35, 1, 1, 1, 0.075)
        bg.add_color_stop_rgba(1.0, 1, 1, 1, 0.05)
        _rrect(cr, 0.5, 0.5, CW - 1, CH - 1, 17.5)
        cr.set_line_width(1.0)
        cr.set_source(bg)
        cr.stroke()

        self.buttons = {}
        for name, (x, y, w, h) in self._btn_rects().items():
            self.buttons[name] = (x + M, y + M, w, h)
        self.chip_rects = {}

        if self.collapsed:
            self._draw_mini(cr)
        else:
            self._draw_full(cr)
        cr.restore()
        return False

    # -- shared pieces ------------------------------------------------------ #
    def _draw_live_dot(self, cr, cx, cy):
        t = time.time()
        pulse = 0.5 + 0.5 * math.sin(t * 2.2)
        cr.arc(cx, cy, 6.0 + 1.0 * pulse, 0, 2 * math.pi)
        cr.set_source_rgba(GREEN[0], GREEN[1], GREEN[2], 0.13 + 0.08 * pulse)
        cr.fill()
        cr.arc(cx, cy, 3.1, 0, 2 * math.pi)
        cr.set_source_rgba(GREEN[0], GREEN[1], GREEN[2], 0.98)
        cr.fill()

    def _draw_buttons(self, cr):
        rects = self._btn_rects()
        for name, (x, y, w, h) in rects.items():
            hovered = self.hover_btn == name
            active = self.pressed_btn == name
            cx, cy = x + w / 2.0, y + h / 2.0
            if hovered or active:
                _rrect(cr, x, y, w, h, 8)
                if name == "close":
                    cr.set_source_rgba(0.969, 0.443, 0.443, 0.22 if hovered else 0.14)
                else:
                    cr.set_source_rgba(1, 1, 1, 0.10 if hovered else 0.06)
                cr.fill()

            if name == "close":
                col = rgba((1.0, 0.70, 0.70), 0.98) if hovered else rgba(TEXT2, 0.62)
                cr.set_line_width(1.6)
                cr.set_line_cap(cairo.LINE_CAP_ROUND)
                cr.move_to(cx - 4.2, cy - 4.2)
                cr.line_to(cx + 4.2, cy + 4.2)
                cr.move_to(cx + 4.2, cy - 4.2)
                cr.line_to(cx - 4.2, cy + 4.2)
                cr.set_source_rgba(*col)
                cr.stroke()
            elif name == "collapse":
                col = rgba(TEXT, 0.96) if hovered else rgba(TEXT2, 0.62)
                sy = 1.0 if not self.collapsed else -1.0
                cr.set_line_width(1.7)
                cr.set_line_cap(cairo.LINE_CAP_ROUND)
                cr.set_line_join(cairo.LINE_JOIN_ROUND)
                cr.move_to(cx - 4.4, cy + 2.2 * sy)
                cr.line_to(cx, cy - 2.2 * sy)
                cr.line_to(cx + 4.4, cy + 2.2 * sy)
                cr.set_source_rgba(*col)
                cr.stroke()
            elif name == "pin":
                on_top = self.mode == "top"
                if on_top:
                    col = rgba(CYAN, 1.0) if hovered else rgba(CYAN, 0.88)
                else:
                    col = rgba(TEXT, 0.94) if hovered else rgba(TEXT2, 0.58)
                self._draw_pin(cr, cx, cy, col, filled=on_top)

    def _draw_pin(self, cr, cx, cy, col, filled=True):
        cr.save()
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        # needle + cap
        cr.set_line_width(1.6)
        cr.move_to(cx, cy + 1.0)
        cr.line_to(cx, cy + 5.6)
        cr.move_to(cx - 4.6, cy - 4.4)
        cr.line_to(cx + 4.6, cy - 4.4)
        cr.set_source_rgba(*col)
        cr.stroke()
        # body
        cr.move_to(cx - 3.0, cy - 3.3)
        cr.line_to(cx + 3.0, cy - 3.3)
        cr.line_to(cx + 2.0, cy + 1.4)
        cr.line_to(cx - 2.0, cy + 1.4)
        cr.close_path()
        if filled:
            cr.set_source_rgba(*col)
            cr.fill()
        else:
            cr.set_line_width(1.3)
            cr.set_source_rgba(*col)
            cr.stroke()
        cr.restore()

    def _draw_ring(self, cr, cx, cy, r, th, pct, c1, c2):
        cr.set_line_width(th)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.arc(cx, cy, r, 0, 2 * math.pi)
        cr.set_source_rgba(1, 1, 1, 0.065)
        cr.stroke()
        pct = max(0.0, min(100.0, pct))
        if pct <= 0.2:
            return
        a0 = -math.pi / 2.0
        a1 = a0 + 2 * math.pi * pct / 100.0
        g = cairo.LinearGradient(cx - r, cy - r, cx + r, cy + r)
        g.add_color_stop_rgb(0, *c1)
        g.add_color_stop_rgb(1, *c2)
        cr.arc(cx, cy, r, a0, a1)
        cr.set_source(g)
        cr.stroke()

    @staticmethod
    def _curve(cr, pts):
        n = len(pts)
        cr.move_to(pts[0][0], pts[0][1])
        for i in range(n - 1):
            p0 = pts[i - 1] if i > 0 else pts[i]
            p1 = pts[i]
            p2 = pts[i + 1]
            p3 = pts[i + 2] if i + 2 < n else p2
            c1x = p1[0] + (p2[0] - p0[0]) / 6.0
            c1y = p1[1] + (p2[1] - p0[1]) / 6.0
            c2x = p2[0] - (p3[0] - p1[0]) / 6.0
            c2y = p2[1] - (p3[1] - p1[1]) / 6.0
            cr.curve_to(c1x, c1y, c2x, c2y, p2[0], p2[1])

    def _draw_cpu_chart(self, cr, x, y, w, h, vals, c1, c2):
        n = len(vals)
        if n < 2:
            return
        pts = [
            (x + i * w / float(n - 1), y + h - (min(max(v, 0.0), 100.0) / 100.0) * h)
            for i, v in enumerate(vals)
        ]
        # fill
        self._curve(cr, pts)
        cr.line_to(x + w, y + h)
        cr.line_to(x, y + h)
        cr.close_path()
        g = cairo.LinearGradient(0, y, 0, y + h)
        g.add_color_stop_rgba(0.0, c1[0], c1[1], c1[2], 0.30)
        g.add_color_stop_rgba(1.0, c1[0], c1[1], c1[2], 0.02)
        cr.set_source(g)
        cr.fill()
        # stroke
        lg = cairo.LinearGradient(x, 0, x + w, 0)
        lg.add_color_stop_rgb(0, *c1)
        lg.add_color_stop_rgb(1, *c2)
        self._curve(cr, pts)
        cr.set_line_width(1.7)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_source(lg)
        cr.stroke()
        # baseline
        cr.move_to(x, y + h + 0.5)
        cr.line_to(x + w, y + h + 0.5)
        cr.set_line_width(1.0)
        cr.set_source_rgba(1, 1, 1, 0.07)
        cr.stroke()
        # end dot
        ex, ey = pts[-1]
        cr.arc(ex, ey, 4.8, 0, 2 * math.pi)
        cr.set_source_rgba(c1[0], c1[1], c1[2], 0.22)
        cr.fill()
        cr.arc(ex, ey, 2.2, 0, 2 * math.pi)
        cr.set_source_rgb(0.96, 0.98, 1.0)
        cr.fill()

    def _draw_net_chart(self, cr, x, y, w, h, downs, ups, scale):
        n = len(downs)
        if n < 2:
            return
        base = y + h / 2.0
        half = h / 2.0 - 1.5
        dpts = [
            (x + i * w / float(n - 1), base - min(v / scale, 1.0) * half)
            for i, v in enumerate(downs)
        ]
        upts = [
            (x + i * w / float(n - 1), base + min(v / scale, 1.0) * half)
            for i, v in enumerate(ups)
        ]
        # download (up)
        self._curve(cr, dpts)
        cr.line_to(x + w, base)
        cr.line_to(x, base)
        cr.close_path()
        g = cairo.LinearGradient(0, base - half, 0, base)
        g.add_color_stop_rgba(0.0, TEAL[0], TEAL[1], TEAL[2], 0.40)
        g.add_color_stop_rgba(1.0, TEAL[0], TEAL[1], TEAL[2], 0.03)
        cr.set_source(g)
        cr.fill()
        self._curve(cr, dpts)
        cr.set_line_width(1.6)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        cr.set_source_rgb(*TEAL)
        cr.stroke()
        # upload (down)
        self._curve(cr, upts)
        cr.line_to(x + w, base)
        cr.line_to(x, base)
        cr.close_path()
        g = cairo.LinearGradient(0, base, 0, base + half)
        g.add_color_stop_rgba(0.0, ORANGE[0], ORANGE[1], ORANGE[2], 0.03)
        g.add_color_stop_rgba(1.0, ORANGE[0], ORANGE[1], ORANGE[2], 0.38)
        cr.set_source(g)
        cr.fill()
        self._curve(cr, upts)
        cr.set_line_width(1.6)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        cr.set_source_rgb(*ORANGE)
        cr.stroke()
        # baseline
        cr.move_to(x, base + 0.5)
        cr.line_to(x + w, base + 0.5)
        cr.set_line_width(1.0)
        cr.set_source_rgba(1, 1, 1, 0.09)
        cr.stroke()

    def _bar(self, cr, x, y, w, h, pct, c1, c2, alpha=1.0):
        _rrect(cr, x, y, w, h, h / 2.0)
        cr.set_source_rgba(1, 1, 1, 0.075)
        cr.fill()
        pct = min(max(pct, 0.0), 100.0)
        if pct <= 0.1:
            return
        fw = max(h, w * pct / 100.0)
        g = cairo.LinearGradient(x, 0, x + w, 0)
        g.add_color_stop_rgba(0, c1[0], c1[1], c1[2], alpha)
        g.add_color_stop_rgba(1, c2[0], c2[1], c2[2], alpha)
        _rrect(cr, x, y, fw, h, h / 2.0)
        cr.set_source(g)
        cr.fill()

    # -- collapsed pill ----------------------------------------------------- #
    def _draw_mini(self, cr):
        s = self.sampler
        base = 33
        self._draw_live_dot(cr, 24, 28)
        x = 35
        sec = rgba(TEXT2, 0.58)
        bright = rgba(TEXT, 0.96)
        c_cpu, _ = _state_colors("cpu", s.cpu_pct)
        c_mem, _ = _state_colors("mem", s.mem_pct)

        w = _text(cr, "CPU", x, base, 9.5, sec, 500)
        x += w + 3
        w = _text(cr, "%.0f%%" % s.cpu_pct, x, base, 13.0, rgba(c_cpu, 0.98) if s.cpu_pct >= 75 else bright, 700)
        x += w + 8
        w = _text(cr, "内存", x, base, 9.5, sec, 500)
        x += w + 3
        w = _text(cr, "%.0f%%" % s.mem_pct, x, base, 13.0, rgba(c_mem, 0.98) if s.mem_pct >= 75 else bright, 700)
        x += w + 9
        w = _text(cr, "↓", x, base, 10.5, rgba(TEAL, 0.95), 700)
        x += w + 1
        w = _text(cr, _fmt_speed_short(s.net_down), x, base, 10.5, rgba(TEAL, 0.95), 600)
        x += w + 6
        w = _text(cr, "↑", x, base, 10.5, rgba(ORANGE, 0.95), 700)
        x += w + 1
        w = _text(cr, _fmt_speed_short(s.net_up), x, base, 10.5, rgba(ORANGE, 0.95), 600)

        self._draw_buttons(cr)

    # -- full card ---------------------------------------------------------- #
    def _draw_full(self, cr):
        s = self.sampler
        PAD, IW, CW = self.PAD, self.IW, self.CW
        RX = CW - PAD  # inner right edge = 322

        # ---------- header ----------
        self._draw_live_dot(cr, PAD + 5, 28)
        _text(cr, "系统监控", PAD + 17, 33, 14.5, rgba(TEXT, 0.97), 600)
        _text(cr, time.strftime("%H:%M"), 240, 32.5, 12.0, rgba(TEXT2, 0.62), 500, "r")
        self._draw_buttons(cr)

        # header divider
        dg = cairo.LinearGradient(PAD, 0, RX, 0)
        dg.add_color_stop_rgba(0.0, 1, 1, 1, 0.02)
        dg.add_color_stop_rgba(0.5, 1, 1, 1, 0.09)
        dg.add_color_stop_rgba(1.0, 1, 1, 1, 0.02)
        cr.rectangle(PAD, 50, IW, 1)
        cr.set_source(dg)
        cr.fill()

        # ---------- CPU hero ----------
        cpu_c1, cpu_c2 = _state_colors("cpu", s.cpu_pct)
        rcx, rcy, rr, rth = PAD + 46, 126, 41.0, 8.0
        self._draw_ring(cr, rcx, rcy, rr, rth, s.cpu_pct, cpu_c1, cpu_c2)
        pct_str = "%.0f%%" % s.cpu_pct
        _text(cr, pct_str, rcx, 125.5, 23.0, rgba(TEXT, 0.98), 700, "c")
        _text(cr, "CPU", rcx, 144.5, 9.0, rgba(TEXT3, 0.48), 600, "c")

        # CPU metrics 2 x 2
        metrics = [
            ("温度", ("%.0f°C" % s.cpu_temp) if s.cpu_temp is not None else "--"),
            ("频率", ("%.2f GHz" % s.freq_ghz) if s.freq_ghz else "--"),
            ("负载", "%.2f" % s.load1),
            ("线程", str(s.threads) if s.threads else "--"),
        ]
        mx = (136, 236)
        my = ((95, 116), (136, 157))
        for i, (label, val) in enumerate(metrics):
            col = i % 2
            row = i // 2
            _text(cr, label, mx[col], my[row][0], 10.0, rgba(TEXT3, 0.46), 500)
            _text(cr, val, mx[col], my[row][1], 13.5, rgba(TEXT, 0.96), 600)

        # CPU sparkline
        _text(cr, "CPU 负载", PAD, 191, 10.5, rgba(TEXT2, 0.66), 500)
        _text(cr, "过去 60 秒", RX, 191, 10.0, rgba(TEXT3, 0.40), 400, "r")
        self._draw_cpu_chart(cr, PAD, 202, IW, 46, s.hist_cpu, cpu_c1, cpu_c2)

        # per-core strip
        cores = s.cores
        if cores:
            imax = max(range(len(cores)), key=lambda i: cores[i])
            vmax = cores[imax]
            _text(cr, "各核心", PAD, 267, 10.0, rgba(TEXT3, 0.46), 500)
            cap = ("最高 核心 %d · %.0f%%" % (imax + 1, vmax)) if vmax >= 1.0 else "全部空闲"
            _text(cr, cap, RX, 267, 10.0, rgba(TEXT3, 0.42), 400, "r")
            n = len(cores)
            gap = 3.0
            bw = (IW - gap * (n - 1)) / float(n)
            by, bh = 275.0, 15.0
            for i, v in enumerate(cores):
                bx = PAD + i * (bw + gap)
                _rrect(cr, bx, by, bw, bh, 2.4)
                cr.set_source_rgba(1, 1, 1, 0.065)
                cr.fill()
                fh = bh * min(max(v, 0.0), 100.0) / 100.0
                if fh >= 1.2:
                    c = _core_color(v)
                    a = 0.36 + 0.64 * min(1.0, v / 45.0)
                    _rrect(cr, bx, by + bh - fh, bw, fh, 2.4)
                    cr.set_source_rgba(c[0], c[1], c[2], a)
                    cr.fill()

        # divider
        cr.rectangle(PAD, 304, IW, 1)
        cr.set_source_rgba(1, 1, 1, 0.06)
        cr.fill()

        # ---------- memory ----------
        mem_c1, mem_c2 = _state_colors("mem", s.mem_pct)
        w = _text(cr, "内存", PAD, 326, 13.0, rgba(TEXT, 0.95), 600)
        _text(cr, "%.0f%%" % s.mem_pct, PAD + w + 7, 326, 13.0, rgba(mem_c1, 0.98) if s.mem_pct >= 75 else rgba(VIOLET, 0.95), 600)
        used_s = "%.1f" % s.mem_used
        total_s = " / %.1f GB" % s.mem_total
        w1 = _text_w(cr, used_s, 12.5, 600)
        w2 = _text_w(cr, total_s, 12.5, 400)
        sx = RX - w1 - w2
        _text(cr, used_s, sx, 326, 12.5, rgba(TEXT, 0.93), 600)
        _text(cr, total_s, sx + w1, 326, 12.5, rgba(TEXT2, 0.58), 400)

        self._bar(cr, PAD, 339, IW, 6, s.mem_pct, mem_c1, mem_c2)
        _text(cr, "交换 %.1f / %.1f GB" % (s.swap_used, s.swap_total), PAD, 362, 10.0, rgba(TEXT3, 0.42), 400)
        _text(cr, "可用 %.1f GB" % s.mem_avail, RX, 362, 10.0, rgba(TEXT3, 0.42), 400, "r")

        # ---------- network ----------
        _text(cr, "网络", PAD, 391, 13.0, rgba(TEXT, 0.95), 600)
        chip_s = s.iface
        chip_w = _text_w(cr, chip_s, 10.0, 500) + 18
        _rrect(cr, RX - chip_w, 377.5, chip_w, 19, 9.5)
        cr.set_source_rgba(1, 1, 1, 0.065)
        cr.fill_preserve()
        cr.set_line_width(1.0)
        cr.set_source_rgba(1, 1, 1, 0.055)
        cr.stroke()
        _text(cr, chip_s, RX - chip_w / 2.0, 391, 10.0, rgba(TEXT2, 0.70), 500, "c")

        # download speed
        x = PAD
        w = _text(cr, "↓", x, 420, 14.5, rgba(TEAL, 0.95), 700)
        x += w + 4
        _text(cr, _fmt_speed(s.net_down), x, 420, 16.0, rgba(TEAL, 0.98), 700)
        # upload speed (right aligned)
        up_s = _fmt_speed(s.net_up)
        w_val = _text_w(cr, up_s, 12.5, 600)
        w_arr = _text_w(cr, "↑", 12.0, 700)
        sx = RX - w_val - w_arr - 3
        _text(cr, "↑", sx, 420, 12.0, rgba(ORANGE, 0.95), 700)
        _text(cr, up_s, sx + w_arr + 3, 420, 12.5, rgba(ORANGE, 0.95), 600)

        self._draw_net_chart(cr, PAD, 433, IW, 50, s.hist_down, s.hist_up, self.net_scale)

        # divider
        cr.rectangle(PAD, 495, IW, 1)
        cr.set_source_rgba(1, 1, 1, 0.06)
        cr.fill()

        # ---------- footer tiles ----------
        tw = (IW - 10) / 2.0
        th = 66.0
        ty = 508.0
        # disk tile
        if s.disk2_mount:
            self._draw_disk2_tile(cr, PAD, ty, tw, th)
        else:
            d_c1, d_c2 = _state_colors("disk", s.disk_pct)
            warn = s.disk_pct >= 90
            big_col = rgba(d_c1, 0.98) if s.disk_pct >= 80 else rgba(TEXT, 0.97)
            self._draw_tile(
                cr, PAD, ty, tw, th,
                "磁盘 /",
                ("NVMe %.0f°C" % s.disk_temp) if s.disk_temp is not None else "",
                "%.0f%%" % s.disk_pct,
                "可用 " + _fmt_disk(s.disk_free),
                s.disk_pct, d_c1, d_c2, big_col,
            )
        # gpu tile
        gx = PAD + tw + 10
        g_pct = s.gpu_pct if s.gpu_pct is not None else 0.0
        g_c1, g_c2 = _state_colors("cpu", g_pct)
        if s.gpu_pct is None:
            g_c1, g_c2 = GREEN, TEAL
        g_right_top = ""
        if s.gpu_temp is not None:
            g_right_top = "%.0f°C" % s.gpu_temp
            if s.gpu_power is not None:
                g_right_top += " · %.0f W" % s.gpu_power
        g_right_main = ""
        if s.gpu_unified:
            # Same RAM pool as the 内存 section — no separate VRAM figure.
            # Show the GPU core clock here instead.
            if s.gpu_clk_ghz:
                g_right_main = "核心 %.2f GHz" % s.gpu_clk_ghz
        elif s.gpu_mem:
            g_used, g_total = s.gpu_mem
            g_right_main = "显存 %.1f / %.1f GB" % (g_used / 1024.0 ** 3, g_total / 1024.0 ** 3)
        g_big = ("%.0f%%" % s.gpu_pct) if s.gpu_pct is not None else "--"
        self._draw_tile(
            cr, gx, ty, tw, th,
            "显卡",
            g_right_top,
            g_big,
            g_right_main,
            g_pct, g_c1, g_c2,
            rgba(g_c1, 0.98) if g_pct >= 75 else rgba(TEXT, 0.97),
        )

        # ---------- disk I/O + process top list ----------
        self._draw_proc_section(cr)

    def _draw_proc_section(self, cr):
        s = self.sampler
        PAD, IW, CW, M = self.PAD, self.IW, self.CW, self.M
        RX = CW - PAD

        # disk throughput line
        _text(cr, "磁盘 I/O", PAD, 593, 10.0, rgba(TEXT3, 0.46), 500)
        x = PAD + 47
        w = _text(cr, "读 " + _fmt_speed(s.disk_read_bps), x, 593, 10.5, rgba(TEAL, 0.90), 600)
        x += w + 9
        _text(cr, "写 " + _fmt_speed(s.disk_write_bps), x, 593, 10.5, rgba(ORANGE, 0.90), 600)
        _text(cr, "I/O 等待 %.0f%%" % s.iowait_pct, RX, 593, 10.0, rgba(TEXT3, 0.42), 400, "r")

        # divider
        cr.rectangle(PAD, 605, IW, 1)
        cr.set_source_rgba(1, 1, 1, 0.06)
        cr.fill()

        # section title
        _text(cr, "进程 TOP", PAD, 628, 13.0, rgba(TEXT, 0.95), 600)
        tw_title = _text_w(cr, "进程 TOP", 13.0, 600)
        if s.proc_total:
            _text(cr, "共 %d 个" % s.proc_total, PAD + tw_title + 8, 629, 10.0, rgba(TEXT3, 0.42), 400)

        # metric chips
        modes = [("mem", "内存"), ("gpu", "显卡"), ("cpu", "CPU")]
        avail = [(m, lbl) for m, lbl in modes if m != "gpu" or s.gpu_proc_ok]
        cur = self.proc_mode
        if cur == "gpu" and not s.gpu_proc_ok:
            cur = "mem"
        if cur not in [m for m, _ in avail]:
            cur = "mem"
        fsize, padx, gap, chip_h, chip_top = 10.0, 8.5, 5.0, 19.0, 613.0
        widths = [_text_w(cr, lbl, fsize, 500) + padx * 2 for _, lbl in avail]
        total = sum(widths) + gap * (len(avail) - 1)
        cx = RX - total
        for (m, lbl), wd in zip(avail, widths):
            active = (m == cur)
            hovered = (self.hover_btn == "chip:" + m)
            _rrect(cr, cx, chip_top, wd, chip_h, 9.5)
            if active:
                c1, c2 = _proc_colors(m)
                g = cairo.LinearGradient(cx, 0, cx + wd, 0)
                g.add_color_stop_rgba(0, c1[0], c1[1], c1[2], 0.94)
                g.add_color_stop_rgba(1, c2[0], c2[1], c2[2], 0.94)
                cr.set_source(g)
                cr.fill()
            else:
                cr.set_source_rgba(1, 1, 1, 0.11 if hovered else 0.065)
                cr.fill_preserve()
                cr.set_line_width(1.0)
                cr.set_source_rgba(1, 1, 1, 0.06)
                cr.stroke()
            if active:
                _text(cr, lbl, cx + wd / 2.0, chip_top + 13.5, fsize, (0.055, 0.062, 0.095, 0.97), 700, "c")
            else:
                _text(cr, lbl, cx + wd / 2.0, chip_top + 13.5, fsize, rgba(TEXT2, 0.74 if hovered else 0.56), 500, "c")
            self.chip_rects["chip:" + m] = (cx + M, chip_top + M, wd, chip_h)
            cx += wd + gap

        # process rows
        if cur == "gpu":
            rows, unit, (c1, c2) = s.top_gpu, "mem", _proc_colors("gpu")
        elif cur == "cpu":
            rows, unit, (c1, c2) = s.top_cpu, "pct", _proc_colors("cpu")
        else:
            rows, unit, (c1, c2) = s.top_mem, "mem", _proc_colors("mem")

        rows = rows[: self.proc_rows]
        top, rowh = 640.0, 27.0
        if not rows:
            if cur == "cpu":
                msg = "正在采样 CPU 占用…" if not s.cpu_proc_ready else "CPU 几乎空闲"
            elif cur == "gpu":
                msg = "暂无进程占用显卡内存"
            else:
                msg = "无法读取进程列表"
            _text(cr, msg, PAD, top + 17, 10.5, rgba(TEXT3, 0.45), 400)
            return

        vmax = max(v for _, v, _ in rows) or 1.0
        for i, (nm, v, cnt) in enumerate(rows):
            yi = top + i * rowh
            base = yi + 15.5
            if unit == "pct":
                val = ("%.1f%%" % v) if v < 10 else ("%.0f%%" % v)
            else:
                val = _fmt_proc_mem(v)
            vw = _text_w(cr, val, 11.5, 600)
            suffix = (" ×%d" % cnt) if cnt > 1 else ""
            sw = _text_w(cr, suffix, 9.5, 400) if suffix else 0.0
            name_max = IW - vw - 12 - sw
            name_s = _fit_text(cr, nm, 11.5, 500, max(20.0, name_max))
            nw = _text(cr, name_s, PAD, base, 11.5, rgba(TEXT, 0.93 if i == 0 else 0.84), 600 if i == 0 else 500)
            if suffix:
                _text(cr, suffix, PAD + nw + 1, base, 9.5, rgba(TEXT3, 0.42), 400)
            _text(cr, val, RX, base, 11.5, rgba(c1, 0.96) if i == 0 else rgba(TEXT, 0.86), 600, "r")
            pct = 100.0 * v / vmax
            self._bar(cr, PAD, yi + 20.0, IW, 3.5, pct, c1, c2, alpha=0.92 if i == 0 else 0.58)

    def _draw_disk2_tile(self, cr, x, y, w, h):
        s = self.sampler
        _rrect(cr, x, y, w, h, 12)
        cr.set_source_rgba(1, 1, 1, 0.045)
        cr.fill()
        _rrect(cr, x + 0.5, y + 0.5, w - 1, h - 1, 11.5)
        cr.set_line_width(1.0)
        cr.set_source_rgba(1, 1, 1, 0.055)
        cr.stroke()
        _text(cr, "磁盘", x + 11, y + 19, 10.5, rgba(TEXT3, 0.55), 500)
        if s.disk_temp is not None:
            _text(cr, "NVMe %.0f°C" % s.disk_temp, x + w - 11, y + 19, 10.0, rgba(TEXT3, 0.48), 400, "r")
        rows = (("/", s.disk_pct, s.disk_free),
                (s.disk2_mount, s.disk2_pct, s.disk2_free))
        for i, (mp, pct, free) in enumerate(rows):
            base = y + 38 + i * 18
            c1, c2 = _state_colors("disk", pct)
            col = rgba(c1, 0.98) if pct >= 80 else rgba(TEXT, 0.93)
            lbl = _fit_text(cr, mp, 10.0, 500, 44.0)
            lw = _text(cr, lbl, x + 11, base, 10.0, rgba(TEXT2, 0.75), 500)
            _text(cr, "%.0f%%" % pct, x + 11 + lw + 5, base, 10.5, col, 600)
            _text(cr, "可用 " + _fmt_disk(free), x + w - 11, base, 9.5, rgba(TEXT3, 0.50), 400, "r")
            self._bar(cr, x + 11, base + 4, w - 22, 3.0, pct, c1, c2)

    def _draw_tile(self, cr, x, y, w, h, title, right_top, big, right_main, pct, c1, c2, big_color):
        _rrect(cr, x, y, w, h, 12)
        cr.set_source_rgba(1, 1, 1, 0.045)
        cr.fill()
        _rrect(cr, x + 0.5, y + 0.5, w - 1, h - 1, 11.5)
        cr.set_line_width(1.0)
        cr.set_source_rgba(1, 1, 1, 0.055)
        cr.stroke()

        _text(cr, title, x + 11, y + 21, 10.5, rgba(TEXT3, 0.55), 500)
        if right_top:
            _text(cr, right_top, x + w - 11, y + 21, 10.0, rgba(TEXT3, 0.48), 400, "r")
        big_w = _text(cr, big, x + 11, y + 46, 19.0, big_color, 700)
        if right_main:
            # keep a comfortable gap between the big value and the note on
            # the right, shrinking the note a touch when both are long
            size = 10.5
            avail = (w - 22) - big_w - 9
            while size > 8.5 and _text_w(cr, right_main, size, 400) > avail:
                size -= 0.25
            _text(cr, right_main, x + w - 11, y + 46, size, rgba(TEXT2, 0.60), 400, "r")

        bx, by, bw, bh = x + 11, y + 52, w - 22, 5.0
        _rrect(cr, bx, by, bw, bh, 2.5)
        cr.set_source_rgba(1, 1, 1, 0.08)
        cr.fill()
        pct = min(max(pct, 0.0), 100.0)
        if pct > 0.1:
            fw = max(bh, bw * pct / 100.0)
            g = cairo.LinearGradient(bx, 0, bx + bw, 0)
            g.add_color_stop_rgb(0, *c1)
            g.add_color_stop_rgb(1, *c2)
            _rrect(cr, bx, by, fw, bh, 2.5)
            cr.set_source(g)
            cr.fill()


# --------------------------------------------------------------------------- #
#  Entry point
# --------------------------------------------------------------------------- #
def main():
    os.makedirs(CONFIG_DIR, exist_ok=True)
    lock = open(LOCK_PATH, "w")
    if not os.environ.get("DMW_ALLOW_MULTI"):
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print("桌面监控挂件已在运行")
            return 0

    win = MonitorWidget()
    win.show_all()
    win.move(win.win_x, win.win_y)
    GLib.timeout_add(120, lambda: (win.apply_mode(), False)[1])
    GLib.timeout_add(300, lambda: (win.tick(), False)[1])
    GLib.timeout_add(MonitorWidget.STEP, win.tick)
    Gtk.main()
    if win.sampler.nvml is not None:
        win.sampler.nvml.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
