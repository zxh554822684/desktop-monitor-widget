'use strict';
// Data sampler for the Windows port of the desktop monitor widget.
// Combines three sources:
//   - Node's os.cpus()/os.totalmem()/fs.statfs  -> CPU, per-core, disk usage
//   - collector.ps1 (long-running PowerShell)   -> memory commit, disk I/O,
//     threads, queue length, per-process memory/CPU, per-process GPU memory,
//     network adapter throughput
//   - nvidia-smi --loop=1 (long-running)        -> discrete GPU utilisation,
//     temperature, power, VRAM, core clock

const os = require('os');
const fs = require('fs');
const path = require('path');
const { spawn } = require('child_process');

const STEP = 1000;
const HIST_LEN = 60;
const GIB = 1024 * 1024 * 1024;

function nowMs() { return Date.now(); }

class Sampler {
  constructor(opts = {}) {
    this.onState = opts.onState || (() => {});
    this.getExcludePids = opts.getExcludePids || (() => []);
    this.procMode = opts.procMode || 'mem';
    this.collapsed = !!opts.collapsed;

    this.ncpu = os.cpus().length || 1;
    this.prevCpu = os.cpus().map(c => ({ ...c.times }));
    this.cpu_pct = 0;
    this.cores = new Array(this.ncpu).fill(0);
    this.ncore = 0;
    this.nthread = this.ncpu;
    this.hist_cpu = new Array(HIST_LEN).fill(0);
    this.hist_down = new Array(HIST_LEN).fill(0);
    this.hist_up = new Array(HIST_LEN).fill(0);
    this.net_scale = 64 * 1024;

    this.mem_total = os.totalmem() / GIB;
    this.mem_avail = os.freemem() / GIB;
    this.mem_used = this.mem_total - this.mem_avail;
    this.mem_pct = this.mem_total ? 100 * this.mem_used / this.mem_total : 0;
    this.commit_used = 0;
    this.commit_total = 0;

    this.disk_total = 0; this.disk_free = 0; this.disk_pct = 0;
    this.disk_read_bps = 0; this.disk_write_bps = 0; this.disk_busy_pct = 0;
    this.disk_label = '';
    this._diskInfo();

    this.threads = 0; this.queue = 0;
    this.net_down = 0; this.net_up = 0; this.iface = '--';

    this.gpu = null;       // { pct, memUsedMiB, memTotalMiB, temp, power, clkMhz }
    this.gpuName = '';
    this.gpuOk = false;

    this.proc_total = 0;
    this.top_mem = [];
    this.top_cpu = [];
    this.top_gpu = [];
    this.cpu_proc_ready = false;
    this.gpu_proc_ok = false;
    this.gpu_proc_ready = false;

    this._prevProcCpu = null;
    this._prevProcT = 0;
    this._prevNet = null;
    this._pidNames = new Map();
    this.collectorPid = null;
    this.ownPids = new Set();
    this.watchFile = opts.watchFile || '';

    this._started = false;
    this._stopped = false;
  }

  start() {
    if (this._started) return;
    this._started = true;
    this._syncWatch();
    this._startCollector();
    this._startNvidia();
    // first sample quickly, then settle into a 1 s cadence
    setTimeout(() => { if (!this._stopped) { this.tick(); this._startTicker(); } }, 350);
  }

  stop() {
    this._stopped = true;
    if (this._ticker) clearInterval(this._ticker);
    try { if (this._collector) this._collector.kill(); } catch (_) {}
    try { if (this._nvsmi) this._nvsmi.kill(); } catch (_) {}
    if (this.watchFile) { try { fs.rmSync(this.watchFile, { force: true }); } catch (_) {} }
  }

  setProcMode(mode) { this.procMode = mode; this._syncWatch(); }
  setCollapsed(v) { this.collapsed = !!v; }

  // sentinel file tells collector.ps1 to scan per-process GPU memory every tick
  // (only while the GPU ranking tab is actually open; otherwise every 4 ticks)
  _syncWatch() {
    if (!this.watchFile) return;
    try {
      if (this.procMode === 'gpu') fs.writeFileSync(this.watchFile, '1');
      else fs.rmSync(this.watchFile, { force: true });
    } catch (_) {}
  }

  // ------------------------------------------------------------------ disk
  _diskInfo() {
    try {
      const st = fs.statfsSync('C:');
      const total = st.bsize * st.blocks;
      const free = st.bsize * st.bavail;
      this.disk_total = total;
      this.disk_free = free;
      this.disk_pct = total ? 100 * (total - free) / total : 0;
    } catch (_) {}
  }

  // -------------------------------------------------------------- collector
  _startCollector() {
    const script = path.join(__dirname, 'collector.ps1');
    const args = ['-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', script];
    if (this.watchFile) args.push('-GpuWatchFile', this.watchFile);
    const ps = spawn('powershell.exe', args,
      { windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] }
    );
    this._collector = ps;
    this.collectorPid = ps.pid;
    let buf = '';
    ps.stdout.setEncoding('utf8');
    ps.stdout.on('data', chunk => {
      buf += chunk;
      let idx;
      while ((idx = buf.indexOf('\n')) >= 0) {
        const line = buf.slice(0, idx).trim();
        buf = buf.slice(idx + 1);
        if (!line) continue;
        try { this._onCollector(JSON.parse(line)); } catch (_) {}
      }
    });
    ps.stderr.on('data', () => {});
    ps.on('exit', () => {
      this.collectorPid = null;
      if (!this._stopped) setTimeout(() => { if (!this._stopped) this._startCollector(); }, 3000);
    });
    ps.on('error', () => {});
  }

  _onCollector(o) {
    const t = Number(o.t) || nowMs();

    // network throughput from cumulative adapter bytes
    if (this._prevNet && t > this._prevNet.t) {
      const dt = (t - this._prevNet.t) / 1000;
      const drx = o.rx - this._prevNet.rx;
      const dtx = o.tx - this._prevNet.tx;
      if (drx >= 0 && dtx >= 0 && dt > 0.05 && dt < 10) {
        this.net_down = drx / dt;
        this.net_up = dtx / dt;
      }
    }
    this._prevNet = { t, rx: o.rx, tx: o.tx };
    if (o.nic) this.iface = o.nic;
    if (o.disk) this.disk_label = o.disk;
    if (o.ncore > 0) this.ncore = o.ncore;
    if (o.nthr > 0) this.nthread = o.nthr;

    if (typeof o.thr === 'number') this.threads = o.thr;
    if (typeof o.q === 'number') this.queue = o.q;
    if (typeof o.availMB === 'number' && o.availMB >= 0) {
      this.mem_avail = Math.min(this.mem_total, o.availMB / 1024);
      this.mem_used = Math.max(0, this.mem_total - this.mem_avail);
      this.mem_pct = this.mem_total ? 100 * this.mem_used / this.mem_total : 0;
    }
    if (o.commitB >= 0) this.commit_used = o.commitB / GIB;
    if (o.commitLimitB > 0) this.commit_total = o.commitLimitB / GIB;
    if (typeof o.rd === 'number') this.disk_read_bps = Math.max(0, o.rd);
    if (typeof o.wr === 'number') this.disk_write_bps = Math.max(0, o.wr);
    if (typeof o.busy === 'number') this.disk_busy_pct = Math.max(0, Math.min(100, o.busy));

    // refresh set of own pids (main + renderer + gpu + utility, plus helper)
    this.ownPids = new Set(this.getExcludePids());
    if (this.collectorPid) this.ownPids.add(this.collectorPid);
    if (this._nvsmi && this._nvsmi.pid) this.ownPids.add(this._nvsmi.pid);

    const toRows = (groups, n) => Array.from(groups.entries())
      .map(([nm, v]) => [nm, v[0], v[1]])
      .sort((a, b) => b[1] - a[1])
      .slice(0, n);

    // Process table is only present on every 2nd collector tick (null
    // otherwise); keep the previous snapshot so the CPU% delta window spans
    // the 2 s between scans.
    let names = null;
    if (Array.isArray(o.procs)) {
      const procs = o.procs;
      const dt = this._prevProcT ? (t - this._prevProcT) / 1000 : 0;
      const prev = this._prevProcCpu;
      names = new Map();
      const pidName = this._pidNames;
      const memGroups = new Map(); // name -> [sum, count]
      const cpuGroups = new Map(); // name -> [sum, count]
      let total = 0;

      for (const row of procs) {
        const pid = row[0], name = row[1], ws = row[2], cpu = row[3];
        if (this.ownPids.has(pid)) continue;
        total++;
        names.set(pid, name);
        pidName.set(pid, name);
        if (ws > 0) {
          let g = memGroups.get(name);
          if (!g) { g = [0, 0]; memGroups.set(name, g); }
          g[0] += ws; g[1] += 1;
        }
        if (prev && dt > 0.05 && dt < 30) {
          const p = prev.get(pid);
          if (p !== undefined) {
            const d = cpu - p;
            if (d > 0) {
              const pct = 100 * d / dt / this.ncpu;
              if (pct >= 0.05) {
                let g = cpuGroups.get(name);
                if (!g) { g = [0, 0]; cpuGroups.set(name, g); }
                g[0] += pct; g[1] += 1;
              }
            }
          }
        }
      }
      this.proc_total = total;

      // keep the previous CPU snapshot (including own pids so they don't skew)
      const snap = new Map();
      for (const row of procs) snap.set(row[0], row[3]);
      if (prev && dt > 0.05 && dt < 30) this.cpu_proc_ready = true;
      this._prevProcCpu = snap;
      this._prevProcT = t;

      this.top_mem = toRows(memGroups, 4);
      this.top_cpu = toRows(cpuGroups, 4);
    }

    // per-process GPU memory: [pid, dedicatedBytes, sharedBytes]; null on
    // ticks where the collector skipped the expensive WMI scan
    if (Array.isArray(o.gpu)) {
      const gpuRows = o.gpu;
      const gpuGroups = new Map();
      let gpuValid = 0;
      for (const row of gpuRows) {
        const pid = row[0], ded = row[1], shr = row[2];
        if (this.ownPids.has(pid)) continue;
        let name = (names && names.get(pid)) || this._pidNames.get(pid);
        if (!name) continue;
        const val = ded + shr;
        if (val <= 0) continue;
        gpuValid++;
        let g = gpuGroups.get(name);
        if (!g) { g = [0, 0]; gpuGroups.set(name, g); }
        g[0] += val; g[1] += 1;
      }
      if (gpuRows.length) {
        this.top_gpu = toRows(gpuGroups, 4);
        this.gpu_proc_ok = gpuValid > 0;
        this.gpu_proc_ready = true;
      }
    }
    // prune pidNames that are no longer alive occasionally
    if (this._pidNames.size > 2000) this._pidNames = new Map(names || this._pidNames);
  }

  // ------------------------------------------------------------- nvidia-smi
  _startNvidia() {
    if (process.platform !== 'win32') return;
    let proc;
    try {
      proc = spawn(
        'nvidia-smi',
        [
          '--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw,clocks.current.graphics',
          '--format=csv,noheader,nounits',
          '--loop=1',
        ],
        { windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] }
      );
    } catch (_) { return; }
    this._nvsmi = proc;
    let buf = '';
    proc.stdout.setEncoding('utf8');
    proc.stdout.on('data', chunk => {
      buf += chunk;
      let idx;
      while ((idx = buf.indexOf('\n')) >= 0) {
        const line = buf.slice(0, idx).trim();
        buf = buf.slice(idx + 1);
        if (!line) continue;
        const f = line.split(',').map(s => s.trim());
        if (f.length < 7) continue;
        const num = s => {
          if (!s || /n\/a/i.test(s)) return null;
          const v = parseFloat(s);
          return Number.isFinite(v) ? v : null;
        };
        const pct = num(f[1]);
        const memUsed = num(f[2]);
        const memTotal = num(f[3]);
        if (pct === null && memUsed === null) continue;
        this.gpu = {
          pct,
          memUsedMiB: memUsed,
          memTotalMiB: memTotal,
          temp: num(f[4]),
          power: num(f[5]),
          clkMhz: num(f[6]),
        };
        if (f[0]) this.gpuName = f[0].replace(/^NVIDIA\s+(GeForce\s+)?/i, '');
        this.gpuOk = true;
      }
    });
    proc.stderr.on('data', () => {});
    proc.on('error', () => { this.gpuOk = false; });
    proc.on('exit', () => {
      if (this._nvsmi === proc) this._nvsmi = null;
      if (!this._stopped) setTimeout(() => { if (!this._stopped) this._startNvidia(); }, 5000);
    });
  }

  // ------------------------------------------------------------------ tick
  _startTicker() {
    if (this._ticker) clearInterval(this._ticker);
    this._ticker = setInterval(() => this.tick(), STEP);
  }

  tick() {
    if (this._stopped) return;
    // ---- CPU (os.cpus deltas) ----
    const cur = os.cpus();
    let totalD = 0, idleD = 0;
    const cores = [];
    for (let i = 0; i < cur.length; i++) {
      const c = cur[i];
      const p = this.prevCpu[i] || c.times;
      const dUser = c.times.user - p.user;
      const dNice = c.times.nice - p.nice;
      const dSys = c.times.sys - p.sys;
      const dIdle = c.times.idle - p.idle;
      const dIrq = c.times.irq - p.irq;
      const tot = dUser + dNice + dSys + dIdle + dIrq;
      const idle = dIdle;
      totalD += tot; idleD += idle;
      cores.push(tot > 0 ? 100 * (tot - idle) / tot : 0);
    }
    this.prevCpu = cur.map(c => ({ ...c.times }));
    this.cpu_pct = totalD > 0 ? Math.max(0, Math.min(100, 100 * (totalD - idleD) / totalD)) : 0;
    if (cores.length === this.ncpu) this.cores = cores;

    this._diskInfo();

    this.hist_cpu.shift(); this.hist_cpu.push(this.cpu_pct);
    this.hist_down.shift(); this.hist_down.push(this.net_down);
    this.hist_up.shift(); this.hist_up.push(this.net_up);
    const peak = Math.max(this.net_down, this.net_up);
    this.net_scale = Math.max(peak, this.net_scale * 0.985, 64 * 1024);

    const g = this.gpu;
    const state = {
      ts: Date.now(),
      clock: fmtClock(new Date()),
      cpu_pct: this.cpu_pct,
      cores: this.cores,
      ncore: this.ncore,
      nthread: this.nthread,
      queue: this.queue,
      threads: this.threads,
      proc_total: this.proc_total,
      mem_pct: this.mem_pct,
      mem_used: this.mem_used,
      mem_total: this.mem_total,
      mem_avail: this.mem_avail,
      commit_used: this.commit_used,
      commit_total: this.commit_total,
      disk_pct: this.disk_pct,
      disk_free: this.disk_free,
      disk_total: this.disk_total,
      disk_label: this.disk_label,
      disk_read_bps: this.disk_read_bps,
      disk_write_bps: this.disk_write_bps,
      disk_busy_pct: this.disk_busy_pct,
      net_down: this.net_down,
      net_up: this.net_up,
      iface: this.iface,
      net_scale: this.net_scale,
      hist_cpu: this.hist_cpu,
      hist_down: this.hist_down,
      hist_up: this.hist_up,
      gpu: g ? {
        ok: true,
        pct: g.pct,
        temp: g.temp,
        power: g.power,
        vram_used_gb: g.memUsedMiB != null ? g.memUsedMiB / 1024 : null,
        vram_total_gb: g.memTotalMiB != null ? g.memTotalMiB / 1024 : null,
        clk_ghz: g.clkMhz != null ? g.clkMhz / 1000 : null,
      } : { ok: false },
      gpu_name: this.gpuName,
      gpu_proc_ok: this.gpu_proc_ok,
      gpu_proc_ready: this.gpu_proc_ready,
      top_mem: this.top_mem,
      top_cpu: this.top_cpu,
      top_gpu: this.top_gpu,
      cpu_proc_ready: this.cpu_proc_ready,
      ui: {
        proc_mode: this.procMode,
        collapsed: this.collapsed,
      },
    };
    try { this.onState(state); } catch (err) { console.error('onState failed:', err); }
  }
}

function fmtClock(d) {
  const hh = String(d.getHours()).padStart(2, '0');
  const mm = String(d.getMinutes()).padStart(2, '0');
  return `${hh}:${mm}`;
}

module.exports = { Sampler, STEP };
