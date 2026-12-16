'use strict';
/* 桌面监控挂件（Windows 版）— 渲染层
 * 复刻原 Linux/GTK 版的 SVG 界面布局，按 1 Hz 接收主进程推送的采样状态并刷新。 */

(() => {
  const $ = (id) => document.getElementById(id);
  const widget = window.widget;

  // ------------------------------------------------------------------ palette
  const CYAN = [0.133, 0.827, 0.933];
  const BLUE = [0.231, 0.510, 0.965];
  const TEAL = [0.176, 0.831, 0.749];
  const GREEN = [0.204, 0.827, 0.600];
  const VIOLET = [0.655, 0.545, 0.980];
  const INDIGO = [0.506, 0.549, 0.973];
  const AMBER = [0.984, 0.749, 0.141];
  const ORANGE = [0.984, 0.573, 0.235];
  const RED = [0.969, 0.443, 0.443];
  const RED_D = [0.937, 0.267, 0.267];
  const TEXT = [0.957, 0.969, 0.988];
  const TEXT2 = [0.850, 0.882, 0.930];

  const PAIRS = {
    cyanBlue: [CYAN, BLUE],
    violetIndigo: [VIOLET, INDIGO],
    greenTeal: [GREEN, TEAL],
    amberOrange: [AMBER, ORANGE],
    redRedD: [RED, RED_D],
  };

  const rgba = (c, a) => `rgba(${Math.round(c[0] * 255)},${Math.round(c[1] * 255)},${Math.round(c[2] * 255)},${a})`;
  const hex = (c) => '#' + c.map((v) => Math.round(v * 255).toString(16).padStart(2, '0')).join('');

  // inject horizontal + diagonal gradients for every colour pair
  (function injectGradients() {
    let defs = '';
    for (const [k, [c1, c2]] of Object.entries(PAIRS)) {
      defs += `<linearGradient id="g_${k}" x1="0" y1="0" x2="1" y2="0">` +
        `<stop offset="0" stop-color="${hex(c1)}"/><stop offset="1" stop-color="${hex(c2)}"/></linearGradient>`;
      defs += `<linearGradient id="gr_${k}" x1="0" y1="0" x2="1" y2="1">` +
        `<stop offset="0" stop-color="${hex(c1)}"/><stop offset="1" stop-color="${hex(c2)}"/></linearGradient>`;
    }
    $('defs').insertAdjacentHTML('beforeend', defs);
  })();

  function stateKey(kind, pct) {
    if (pct >= 90) return 'redRedD';
    const mid = kind === 'disk' ? 80 : 75;
    if (pct >= mid) return 'amberOrange';
    if (kind === 'cpu') return 'cyanBlue';
    if (kind === 'mem') return 'violetIndigo';
    return 'greenTeal';
  }
  function coreColor(v) {
    if (v >= 80) return RED;
    if (v >= 50) return AMBER;
    return [0.220, 0.741, 0.973];
  }

  // ------------------------------------------------------------------ format
  function fmtSpeed(bps) {
    bps = Math.max(0, bps);
    if (bps < 1024) return `${bps.toFixed(0)} B/s`;
    if (bps < 1024 ** 2) {
      const v = bps / 1024;
      return v < 100 ? `${v.toFixed(1)} KB/s` : `${v.toFixed(0)} KB/s`;
    }
    if (bps < 1024 ** 3) {
      const v = bps / 1024 ** 2;
      return v < 10 ? `${v.toFixed(2)} MB/s` : `${v.toFixed(1)} MB/s`;
    }
    return `${(bps / 1024 ** 3).toFixed(2)} GB/s`;
  }
  function fmtSpeedShort(bps) {
    bps = Math.max(0, bps);
    if (bps < 1024) return `${bps.toFixed(0)}B/s`;
    if (bps < 1024 ** 2) {
      const v = bps / 1024;
      return v >= 10 ? `${v.toFixed(0)}K/s` : `${v.toFixed(1)}K/s`;
    }
    if (bps < 1024 ** 3) {
      const v = bps / 1024 ** 2;
      return v < 100 ? `${v.toFixed(1)}M/s` : `${v.toFixed(0)}M/s`;
    }
    return `${(bps / 1024 ** 3).toFixed(2)}G/s`;
  }
  function fmtDisk(v) {
    if (v >= 1024 ** 4) return `${(v / 1024 ** 4).toFixed(2)} TB`;
    if (v >= 1024 ** 3) return `${(v / 1024 ** 3).toFixed(0)} GB`;
    return `${(v / 1024 ** 2).toFixed(0)} MB`;
  }
  function fmtProcMem(v) {
    if (v >= 1024 ** 3) return `${(v / 1024 ** 3).toFixed(2)} GB`;
    if (v >= 1024 ** 2) return `${(v / 1024 ** 2).toFixed(0)} MB`;
    return `${(v / 1024).toFixed(0)} KB`;
  }

  // ------------------------------------------------------------- text measure
  const FONT = '"Segoe UI", "Microsoft YaHei UI", "Microsoft YaHei", sans-serif';
  const mctx = document.createElement('canvas').getContext('2d');
  function measure(text, size, weight = 400) {
    mctx.font = `${weight} ${size}px ${FONT}`;
    return mctx.measureText(text).width;
  }
  function fitText(text, size, weight, maxW) {
    if (measure(text, size, weight) <= maxW) return text;
    let t = text;
    while (t.length > 1 && measure(t + '…', size, weight) > maxW) t = t.slice(0, -1);
    return t + '…';
  }
  function esc(s) {
    return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

  // ------------------------------------------------------------------ charts
  function curvePath(pts) {
    const n = pts.length;
    if (n === 0) return '';
    let d = `M${pts[0][0].toFixed(2)},${pts[0][1].toFixed(2)}`;
    for (let i = 0; i < n - 1; i++) {
      const p0 = i > 0 ? pts[i - 1] : pts[i];
      const p1 = pts[i];
      const p2 = pts[i + 1];
      const p3 = i + 2 < n ? pts[i + 2] : p2;
      const c1x = p1[0] + (p2[0] - p0[0]) / 6.0;
      const c1y = p1[1] + (p2[1] - p0[1]) / 6.0;
      const c2x = p2[0] - (p3[0] - p1[0]) / 6.0;
      const c2y = p2[1] - (p3[1] - p1[1]) / 6.0;
      d += `C${c1x.toFixed(2)},${c1y.toFixed(2)} ${c2x.toFixed(2)},${c2y.toFixed(2)} ${p2[0].toFixed(2)},${p2[1].toFixed(2)}`;
    }
    return d;
  }

  // ------------------------------------------------------------------- state
  let lastState = null;
  let uiState = { collapsed: false, mode: 'top', proc_mode: 'mem', proc_rows: 4 };
  let coreRects = [];
  let coreCount = 0;
  let chipEls = {};
  let chipSig = '';
  let memPctX = null;

  // ------------------------------------------------------------- per-core UI
  function buildCoreBars(n) {
    const g = $('coreBars');
    g.innerHTML = '';
    coreRects = [];
    coreCount = n;
    if (!n) return;
    const gap = 3.0;
    const bw = (304 - gap * (n - 1)) / n;
    let html = '';
    for (let i = 0; i < n; i++) {
      const bx = 18 + i * (bw + gap);
      html += `<rect x="${bx.toFixed(2)}" y="275" width="${bw.toFixed(2)}" height="15" rx="2.4" fill="rgba(255,255,255,0.065)"/>`;
      html += `<rect class="core-fg" x="${bx.toFixed(2)}" y="275" width="${bw.toFixed(2)}" height="0" rx="2.4" fill="none"/>`;
    }
    g.innerHTML = html;
    coreRects = Array.from(g.querySelectorAll('.core-fg'));
  }

  function updateCores(cores) {
    if (!cores || !cores.length) return;
    if (cores.length !== coreCount) buildCoreBars(cores.length);
    let imax = 0, vmax = cores[0];
    for (let i = 1; i < cores.length; i++) {
      if (cores[i] > vmax) { vmax = cores[i]; imax = i; }
    }
    $('coreCap').textContent = vmax >= 1.0 ? `最高 核心 ${imax + 1} · ${vmax.toFixed(0)}%` : '全部空闲';
    for (let i = 0; i < cores.length; i++) {
      const r = coreRects[i];
      if (!r) continue;
      const v = clamp(cores[i], 0, 100);
      const fh = 15 * v / 100;
      if (fh >= 1.2) {
        const c = coreColor(v);
        r.setAttribute('y', (275 + 15 - fh).toFixed(2));
        r.setAttribute('height', fh.toFixed(2));
        r.setAttribute('fill', hex(c));
        r.setAttribute('fill-opacity', (0.36 + 0.64 * Math.min(1, v / 45)).toFixed(3));
      } else {
        r.setAttribute('height', '0');
      }
    }
  }

  // ------------------------------------------------------------------- chips
  function rebuildChips(avail, active) {
    const g = $('chips');
    g.innerHTML = '';
    chipEls = {};
    const fsize = 10.0, padx = 8.5, gap = 5.0, chipH = 19.0, chipTop = 613.0;
    const widths = avail.map(([, lbl]) => measure(lbl, fsize, 500) + padx * 2);
    const total = widths.reduce((a, b) => a + b, 0) + gap * (avail.length - 1);
    let cx = 322 - total;
    for (let i = 0; i < avail.length; i++) {
      const [m, lbl] = avail[i];
      const wd = widths[i];
      const gg = document.createElementNS('http://www.w3.org/2000/svg', 'g');
      gg.setAttribute('class', 'chip clickable');
      gg.setAttribute('data-mode', m);
      gg.innerHTML =
        `<rect class="chip-bg" x="${cx.toFixed(2)}" y="${chipTop}" width="${wd.toFixed(2)}" height="${chipH}" rx="9.5"/>` +
        `<text class="chip-text" x="${(cx + wd / 2).toFixed(2)}" y="${chipTop + 13.5}" text-anchor="middle" font-size="${fsize}">${esc(lbl)}</text>`;
      gg.addEventListener('click', (e) => {
        e.stopPropagation();
        widget.action('chip', m);
      });
      g.appendChild(gg);
      chipEls[m] = gg;
      cx += wd + gap;
    }
    updateChips(active);
  }

  function updateChips(active) {
    for (const [m, el] of Object.entries(chipEls)) {
      const on = m === active;
      el.classList.toggle('active', on);
      const bg = el.querySelector('.chip-bg');
      if (on) {
        const grad = m === 'gpu' ? 'g_amberOrange' : m === 'cpu' ? 'g_cyanBlue' : 'g_violetIndigo';
        bg.setAttribute('fill', `url(#${grad})`);
      } else {
        bg.setAttribute('fill', 'rgba(255,255,255,0.065)');
      }
    }
  }

  // ---------------------------------------------------------------- proc rows
  function renderProcRows(s, mode, procRowsN) {
    const g = $('procRows');
    let rows, unit, grad;
    if (mode === 'gpu') {
      rows = s.top_gpu; unit = 'mem'; grad = 'g_amberOrange';
    } else if (mode === 'cpu') {
      rows = s.top_cpu; unit = 'pct'; grad = 'g_cyanBlue';
    } else {
      rows = s.top_mem; unit = 'mem'; grad = 'g_violetIndigo';
    }
    rows = (rows || []).slice(0, procRowsN);
    const top = 640.0, rowh = 27.0;

    if (!rows.length) {
      let msg;
      if (mode === 'cpu') msg = !s.cpu_proc_ready ? '正在采样 CPU 占用…' : 'CPU 几乎空闲';
      else if (mode === 'gpu') msg = '暂无进程占用显卡内存';
      else msg = '无法读取进程列表';
      g.innerHTML = `<text x="18" y="${top + 17}" font-size="10.5" font-weight="400" fill="rgba(209,218,233,0.45)">${esc(msg)}</text>`;
      return;
    }

    const vmax = Math.max(...rows.map((r) => r[1])) || 1;
    const c1 = mode === 'gpu' ? AMBER : mode === 'cpu' ? CYAN : VIOLET;
    let html = '';
    rows.forEach(([nm, v, cnt], i) => {
      const yi = top + i * rowh;
      const base = yi + 15.5;
      let val;
      if (unit === 'pct') val = v < 10 ? `${v.toFixed(1)}%` : `${Math.round(v)}%`;
      else val = fmtProcMem(v);
      const vw = measure(val, 11.5, 600);
      const suffix = cnt > 1 ? ` ×${cnt}` : '';
      const sw = suffix ? measure(suffix, 9.5, 400) : 0;
      const nameMax = Math.max(20, 304 - vw - 12 - sw);
      const nameS = fitText(nm, 11.5, 500, nameMax);
      const nw = measure(nameS, 11.5, 500);
      const nameFill = i === 0 ? rgba(TEXT, 0.93) : rgba(TEXT, 0.84);
      const nameWeight = i === 0 ? 600 : 500;
      html += `<text x="18" y="${base}" font-size="11.5" font-weight="${nameWeight}" fill="${nameFill}">${esc(nameS)}</text>`;
      if (suffix) {
        html += `<text x="${(18 + nw + 1).toFixed(2)}" y="${base}" font-size="9.5" font-weight="400" fill="rgba(209,218,233,0.42)">${esc(suffix)}</text>`;
      }
      const valFill = i === 0 ? rgba(c1, 0.96) : rgba(TEXT, 0.86);
      html += `<text x="322" y="${base}" text-anchor="end" font-size="11.5" font-weight="600" fill="${valFill}">${esc(val)}</text>`;
      const pct = 100 * v / vmax;
      const bw = pct > 0.1 ? Math.max(3.5, 304 * pct / 100) : 0;
      html += `<rect x="18" y="${yi + 20}" width="304" height="3.5" rx="1.75" fill="rgba(255,255,255,0.075)"/>`;
      if (bw > 0) {
        html += `<rect x="18" y="${yi + 20}" width="${bw.toFixed(2)}" height="3.5" rx="1.75" fill="url(#${grad})" opacity="${i === 0 ? 0.92 : 0.58}"/>`;
      }
    });
    g.innerHTML = html;
  }

  // ------------------------------------------------------------------ update
  function update(s) {
    lastState = s;
    const ui = s.ui || uiState;
    if (ui && (ui.proc_rows || ui.proc_mode || ui.mode !== undefined || ui.collapsed !== undefined)) {
      if (ui.proc_rows) uiState.proc_rows = ui.proc_rows;
      if (ui.proc_mode) uiState.proc_mode = ui.proc_mode;
      if (ui.mode) uiState.mode = ui.mode;
      if (ui.collapsed !== undefined) uiState.collapsed = !!ui.collapsed;
    }
    const effMode = (uiState.proc_mode === 'gpu' && !s.gpu_proc_ok) ? 'mem' : (uiState.proc_mode || 'mem');
    const procRowsN = uiState.proc_rows || 4;

    // ---------------- header ----------------
    $('clock').textContent = s.clock || '--:--';
    // breathing live dot, advanced once per second alongside the data
    const pulse = 0.5 + 0.5 * Math.sin(Date.now() / 1000 * 2.2);
    for (const dot of document.querySelectorAll('.dot-outer')) {
      dot.setAttribute('r', (6.0 + 1.0 * pulse).toFixed(2));
      dot.setAttribute('opacity', (0.13 + 0.08 * pulse).toFixed(3));
    }

    // ---------------- CPU hero ----------------
    const cpuKey = stateKey('cpu', s.cpu_pct);
    const cpuPair = PAIRS[cpuKey];
    const cpuPct = clamp(s.cpu_pct, 0, 100);
    $('cpuPct').textContent = `${Math.round(cpuPct)}%`;
    const ring = $('cpuRing');
    ring.setAttribute('stroke', `url(#gr_${cpuKey})`);
    ring.setAttribute('stroke-dasharray', cpuPct <= 0.2 ? '0 100' : `${cpuPct.toFixed(1)} 100`);

    $('mv0').textContent = s.ncore ? `${s.ncore}核${s.nthread}线程` : (s.nthread ? `${s.nthread} 线程` : '--');
    $('mv1').textContent = Number.isFinite(s.queue) ? String(s.queue) : '--';
    $('mv2').textContent = s.threads ? String(s.threads) : '--';
    $('mv3').textContent = s.proc_total ? String(s.proc_total) : '--';

    // ---------------- CPU sparkline ----------------
    $('cpuFillS0').setAttribute('stop-color', hex(cpuPair[0]));
    $('cpuFillS1').setAttribute('stop-color', hex(cpuPair[0]));
    $('cpuStrkS0').setAttribute('stop-color', hex(cpuPair[0]));
    $('cpuStrkS1').setAttribute('stop-color', hex(cpuPair[1]));
    const hv = s.hist_cpu || [];
    if (hv.length >= 2) {
      const n = hv.length;
      const pts = hv.map((v, i) => [18 + i * 304 / (n - 1), 202 + 46 - clamp(v, 0, 100) / 100 * 46]);
      const line = curvePath(pts);
      $('cpuLine').setAttribute('d', line);
      $('cpuFill').setAttribute('d', `${line}L322,248 L18,248 Z`);
      const e = pts[pts.length - 1];
      for (const id of ['cpuEndOuter', 'cpuEndInner']) {
        $(id).setAttribute('cx', e[0].toFixed(2));
        $(id).setAttribute('cy', e[1].toFixed(2));
      }
      $('cpuEndOuter').setAttribute('fill', rgba(cpuPair[0], 0.22));
    }

    // ---------------- per-core strip ----------------
    updateCores(s.cores);

    // ---------------- memory ----------------
    const memKey = stateKey('mem', s.mem_pct);
    if (memPctX === null) {
      memPctX = 18 + $('memTitle').getComputedTextLength() + 7;
      $('memPct').setAttribute('x', memPctX.toFixed(2));
    }
    $('memPct').textContent = `${Math.round(s.mem_pct)}%`;
    $('memPct').setAttribute('fill', s.mem_pct >= 75 ? rgba(PAIRS[memKey][0], 0.98) : rgba(VIOLET, 0.95));
    $('memUsed').textContent = (s.mem_used || 0).toFixed(1);
    $('memTotal').textContent = ` / ${(s.mem_total || 0).toFixed(1)} GB`;
    const memBarW = s.mem_pct > 0.1 ? Math.max(6, 304 * clamp(s.mem_pct, 0, 100) / 100) : 0;
    const memBar = $('memBar');
    memBar.setAttribute('width', memBarW.toFixed(2));
    memBar.setAttribute('fill', `url(#g_${memKey})`);
    $('commitText').textContent = `提交 ${(s.commit_used || 0).toFixed(1)} / ${(s.commit_total || 0).toFixed(1)} GB`;
    $('availText').textContent = `可用 ${(s.mem_avail || 0).toFixed(1)} GB`;

    // ---------------- network ----------------
    const iface = s.iface || '--';
    const chipW = measure(iface, 10, 500) + 18;
    const chipBg = $('ifaceChipBg');
    chipBg.setAttribute('x', (322 - chipW).toFixed(2));
    chipBg.setAttribute('width', chipW.toFixed(2));
    $('ifaceText').setAttribute('x', (322 - chipW / 2).toFixed(2));
    $('ifaceText').textContent = iface;

    const downS = fmtSpeed(s.net_down || 0);
    const downArrowW = measure('↓', 14.5, 700);
    $('downArrow').setAttribute('x', '18');
    $('downText').setAttribute('x', (18 + downArrowW + 4).toFixed(2));
    $('downText').textContent = downS;

    const upS = fmtSpeed(s.net_up || 0);
    const wVal = measure(upS, 12.5, 600);
    const wArr = measure('↑', 12, 700);
    const sx = 322 - wVal - wArr - 3;
    $('upArrow').setAttribute('x', sx.toFixed(2));
    $('upText').textContent = upS;

    const dn = s.hist_down || [], up = s.hist_up || [];
    if (dn.length >= 2) {
      const n = dn.length;
      const base = 458.0, half = 23.5;
      const scale = Math.max(s.net_scale || 1, 1);
      const dpts = dn.map((v, i) => [18 + i * 304 / (n - 1), base - Math.min(v / scale, 1) * half]);
      const upts = up.map((v, i) => [18 + i * 304 / (n - 1), base + Math.min(v / scale, 1) * half]);
      const dp = curvePath(dpts), upPath = curvePath(upts);
      $('netDownLine').setAttribute('d', dp);
      $('netDownFill').setAttribute('d', `${dp}L322,${base} L18,${base} Z`);
      $('netUpLine').setAttribute('d', upPath);
      $('netUpFill').setAttribute('d', `${upPath}L322,${base} L18,${base} Z`);
    }

    // ---------------- disk tile ----------------
    const dKey = stateKey('disk', s.disk_pct);
    const dPair = PAIRS[dKey];
    const bigCol = s.disk_pct >= 80 ? rgba(dPair[0], 0.98) : rgba(TEXT, 0.97);
    $('diskBig').textContent = `${Math.round(s.disk_pct)}%`;
    $('diskBig').setAttribute('fill', bigCol);
    $('diskTopRight').textContent = s.disk_label || '';
    setTileRight('diskRightMain', 154, 'diskBig', '可用 ' + fmtDisk(s.disk_free || 0));
    const diskBarW = s.disk_pct > 0.1 ? Math.max(5, 125 * clamp(s.disk_pct, 0, 100) / 100) : 0;
    $('diskBar').setAttribute('width', diskBarW.toFixed(2));
    $('diskBar').setAttribute('fill', `url(#g_${dKey})`);

    // ---------------- GPU tile ----------------
    const g = s.gpu || { ok: false };
    const gPct = (g.ok && g.pct != null) ? g.pct : null;
    const gKey = gPct == null ? 'greenTeal' : stateKey('cpu', gPct);
    const gPair = PAIRS[gKey];
    let topRight = '';
    if (g.ok && g.temp != null) {
      topRight = `${Math.round(g.temp)}°C`;
      if (g.power != null) topRight += ` · ${Math.round(g.power)} W`;
    }
    $('gpuTopRight').textContent = topRight;
    $('gpuBig').textContent = gPct != null ? `${Math.round(gPct)}%` : '--';
    $('gpuBig').setAttribute('fill', (gPct != null && gPct >= 75) ? rgba(gPair[0], 0.98) : rgba(TEXT, 0.97));
    let rightMain = '';
    if (g.ok && g.vram_used_gb != null && g.vram_total_gb != null) {
      rightMain = `显存 ${g.vram_used_gb.toFixed(1)} / ${g.vram_total_gb.toFixed(1)} GB`;
    } else if (g.ok && g.clk_ghz != null) {
      rightMain = `核心 ${g.clk_ghz.toFixed(2)} GHz`;
    }
    setTileRight('gpuRightMain', 311, 'gpuBig', rightMain);
    const gBarPct = gPct || 0;
    const gpuBarW = gBarPct > 0.1 ? Math.max(5, 125 * clamp(gBarPct, 0, 100) / 100) : 0;
    $('gpuBar').setAttribute('width', gpuBarW.toFixed(2));
    $('gpuBar').setAttribute('fill', `url(#g_${gKey})`);
    // native tooltip with the GPU model name
    let t = $('tileGpu').querySelector('title');
    if (!t) {
      t = document.createElementNS('http://www.w3.org/2000/svg', 'title');
      $('tileGpu').insertBefore(t, $('tileGpu').firstChild);
    }
    if (s.gpu_name) t.textContent = s.gpu_name;

    // ---------------- disk I/O ----------------
    const readS = '读 ' + fmtSpeed(s.disk_read_bps || 0);
    const writeS = '写 ' + fmtSpeed(s.disk_write_bps || 0);
    $('diskReadText').textContent = readS;
    $('diskWriteText').textContent = writeS;
    $('diskWriteText').setAttribute('x', (65 + measure(readS, 10.5, 600) + 9).toFixed(2));
    $('diskBusyText').textContent = `磁盘忙碌 ${Math.round(s.disk_busy_pct || 0)}%`;

    // ---------------- process TOP ----------------
    $('procTotal').textContent = `共 ${s.proc_total || 0} 个`;
    let procTotalX = 18 + measure('进程 TOP', 13, 600) + 8;
    $('procTotal').setAttribute('x', procTotalX.toFixed(2));

    const allModes = [['mem', '内存'], ['gpu', '显卡'], ['cpu', 'CPU']];
    const avail = allModes.filter(([m]) => m !== 'gpu' || s.gpu_proc_ok);
    const active = avail.some(([m]) => m === effMode) ? effMode : 'mem';
    const sig = avail.map(([m]) => m).join(',');
    if (sig !== chipSig) {
      chipSig = sig;
      rebuildChips(avail, active);
    } else {
      updateChips(active);
    }
    renderProcRows(s, active, procRowsN);

    // ---------------- mini bar ----------------
    updateMini(s);
  }

  function setTileRight(id, rightX, bigId, text) {
    const el = $(id);
    el.textContent = text || '';
    if (!text) return;
    const bigW = measure($(bigId).textContent, 19, 700);
    const avail = 125 - bigW - 9;
    let size = 10.5;
    while (size > 8.5 && measure(text, size, 400) > avail) size -= 0.25;
    el.setAttribute('font-size', size.toFixed(2));
  }

  // -------------------------------------------------------------------- mini
  function updateMini(s) {
    const cCpu = PAIRS[stateKey('cpu', s.cpu_pct)][0];
    const cMem = PAIRS[stateKey('mem', s.mem_pct)][0];
    let x = 35;

    x += measure('CPU', 9.5, 500) + 3;
    const cpuVal = `${Math.round(s.cpu_pct)}%`;
    const mc = $('mCpuVal');
    mc.textContent = cpuVal;
    mc.setAttribute('x', x.toFixed(2));
    mc.setAttribute('fill', s.cpu_pct >= 75 ? rgba(cCpu, 0.98) : rgba(TEXT, 0.96));
    x += measure(cpuVal, 13, 700) + 8;

    const ml = $('mMemLbl');
    ml.setAttribute('x', x.toFixed(2));
    x += measure('内存', 9.5, 500) + 3;
    const memVal = `${Math.round(s.mem_pct)}%`;
    const mv = $('mMemVal');
    mv.textContent = memVal;
    mv.setAttribute('x', x.toFixed(2));
    mv.setAttribute('fill', s.mem_pct >= 75 ? rgba(cMem, 0.98) : rgba(TEXT, 0.96));
    x += measure(memVal, 13, 700) + 9;

    $('mDownArr').setAttribute('x', x.toFixed(2));
    x += measure('↓', 10.5, 700) + 1;
    const dS = fmtSpeedShort(s.net_down || 0);
    const md = $('mDownVal');
    md.textContent = dS;
    md.setAttribute('x', x.toFixed(2));
    x += measure(dS, 10.5, 600) + 6;

    $('mUpArr').setAttribute('x', x.toFixed(2));
    x += measure('↑', 10.5, 700) + 1;
    const uS = fmtSpeedShort(s.net_up || 0);
    const mu = $('mUpVal');
    mu.textContent = uS;
    mu.setAttribute('x', x.toFixed(2));
  }

  // ------------------------------------------------------------------ layout
  function applyUi(ui) {
    if (!ui) return;
    uiState = {
      collapsed: ui.collapsed !== undefined ? !!ui.collapsed : uiState.collapsed,
      mode: ui.mode || uiState.mode,
      proc_mode: ui.proc_mode || uiState.proc_mode,
      proc_rows: ui.proc_rows || uiState.proc_rows,
    };
    const chFull = 640 + uiState.proc_rows * 27 + 12;
    const cardH = uiState.collapsed ? 56 : chFull;
    $('card').style.height = `${cardH}px`;
    const svg = $('scene');
    svg.setAttribute('height', cardH);
    svg.setAttribute('viewBox', `0 0 340 ${cardH}`);
    $('full').style.display = uiState.collapsed ? 'none' : '';
    $('mini').style.display = uiState.collapsed ? '' : 'none';
    $('collapseIco').setAttribute('transform',
      uiState.collapsed ? 'translate(286,28) scale(1,-1)' : 'translate(286,28)');
    $('btnPin').classList.toggle('active', uiState.mode === 'top');
    if (lastState) {
      // keep the cached snapshot's ui block in sync so the immediate re-render
      // reflects the new ui instead of the previous tick's values
      lastState.ui = {
        collapsed: uiState.collapsed, mode: uiState.mode,
        proc_mode: uiState.proc_mode, proc_rows: uiState.proc_rows,
      };
      update(lastState);
    }
  }

  // ------------------------------------------------------------------ events
  const isClickable = (t) => !!(t && t.closest && t.closest('.clickable'));

  let dragging = false;
  let rafId = 0;

  document.addEventListener('mousedown', (e) => {
    if (e.button !== 0) return;
    if (isClickable(e.target)) return;
    dragging = true;
    widget.action('drag-begin');
    e.preventDefault();
  });
  window.addEventListener('mousemove', () => {
    if (!dragging || rafId) return;
    rafId = requestAnimationFrame(() => {
      rafId = 0;
      if (dragging) widget.action('drag-move');
    });
  });
  window.addEventListener('mouseup', (e) => {
    if (e.button !== 0 || !dragging) return;
    dragging = false;
    if (rafId) { cancelAnimationFrame(rafId); rafId = 0; }
    widget.action('drag-end');
  });

  document.addEventListener('dblclick', (e) => {
    if (isClickable(e.target)) return;
    if (e.clientX >= 13 && e.clientX <= 353 && e.clientY >= 13 && e.clientY <= 13 + 46) {
      widget.action('button', 'collapse');
    }
  });

  document.addEventListener('contextmenu', (e) => {
    e.preventDefault();
    widget.menu();
  });

  $('btnClose').addEventListener('click', (e) => { e.stopPropagation(); widget.action('button', 'close'); });
  $('btnCollapse').addEventListener('click', (e) => { e.stopPropagation(); widget.action('button', 'collapse'); });
  $('btnPin').addEventListener('click', (e) => { e.stopPropagation(); widget.action('button', 'pin'); });

  // -------------------------------------------------------------------- boot
  widget.onState(update);
  widget.onUi(applyUi);
  widget.ready();
})();
