'use strict';
// 桌面监控挂件（Windows 版）— Electron 主进程
// 负责：无边框透明窗口、置顶/位置记忆、右键菜单、开机自启、把采样数据推给渲染层。

const { app, BrowserWindow, ipcMain, screen, Menu } = require('electron');
const path = require('path');
const fs = require('fs');
const { spawnSync } = require('child_process');
const { Sampler } = require('./sampler');

const M = 13;            // 卡片外透明边距（给阴影留空间）
const CW = 340;          // 卡片宽
const CH_MINI = 56;      // 收起后的迷你条高度
const PROC_ROW_H = 27;
const RUN_KEY = 'HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run';
const RUN_NAME = 'DesktopMonitorWidget';

let win = null;
let sampler = null;
let cfg = {};
let procRows = 4;
let chFull = 760;
let mode = 'top';        // 'top' 置顶 | 'desktop' 不置顶（普通窗口）
let collapsed = false;
let procMode = 'mem';
let dragGrab = null;
let moveSaveTimer = null;
let ownPidTimer = null;
let lastState = null;

const CONFIG_DIR = app.getPath('userData');
const CONFIG_PATH = path.join(CONFIG_DIR, 'config.json');

// ------------------------------------------------------------------ config
function loadConfig() {
  try {
    const raw = fs.readFileSync(CONFIG_PATH, 'utf8');
    const c = JSON.parse(raw);
    if (c && typeof c === 'object') return c;
  } catch (_) {}
  return {};
}

function saveConfig() {
  try {
    fs.mkdirSync(CONFIG_DIR, { recursive: true });
    if (win && !win.isDestroyed()) {
      const [x, y] = win.getPosition();
      cfg.x = x; cfg.y = y;
    }
    cfg.mode = mode;
    cfg.collapsed = collapsed;
    cfg.proc_mode = procMode;
    const tmp = CONFIG_PATH + '.tmp';
    fs.writeFileSync(tmp, JSON.stringify(cfg, null, 2), 'utf8');
    fs.renameSync(tmp, CONFIG_PATH);
  } catch (err) {
    console.error('saveConfig failed:', err.message);
  }
}

function scheduleMoveSave() {
  if (moveSaveTimer) clearTimeout(moveSaveTimer);
  moveSaveTimer = setTimeout(() => { moveSaveTimer = null; saveConfig(); }, 450);
}

// ---------------------------------------------------------------- geometry
function computeLayout() {
  const display = screen.getPrimaryDisplay();
  const wa = display.workArea;
  const waH = wa.height;
  procRows = waH >= 880 ? 4 : waH >= 810 ? 3 : 2;
  chFull = 640 + procRows * PROC_ROW_H + 12;
}

function windowHeight() { return M * 2 + (collapsed ? CH_MINI : chFull); }

function defaultPosition() {
  const display = screen.getPrimaryDisplay();
  const wa = display.workArea;
  const w = M * 2 + CW;
  const h = windowHeight();
  return {
    x: wa.x + wa.width - w - 24,
    y: wa.y + 16,
  };
}

function clampPosition(x, y) {
  const display = screen.getDisplayNearestPoint({ x: Math.round(x), y: Math.round(y) });
  const b = display.bounds;
  const w = M * 2 + CW;
  const h = windowHeight();
  x = Math.max(b.x - w + 120, Math.min(Math.round(x), b.x + b.width - 120));
  y = Math.max(b.y, Math.min(Math.round(y), b.y + b.height - 70));
  return { x, y };
}

// ----------------------------------------------------------------- window
function createWindow() {
  computeLayout();
  const wa = screen.getPrimaryDisplay().workArea;
  let x = Number(cfg.x);
  let y = Number(cfg.y);
  if (!Number.isFinite(x) || !Number.isFinite(y)) {
    const p = defaultPosition();
    x = p.x; y = p.y;
  }
  // keep reachable if the old position falls outside every display
  const nearest = screen.getDisplayNearestPoint({ x: Math.round(x), y: Math.round(y) });
  if (!nearest || Math.abs(nearest.bounds.x - x) > 20000) {
    const p = defaultPosition();
    x = p.x; y = p.y;
  }
  ({ x, y } = clampPosition(x, y));

  win = new BrowserWindow({
    x, y,
    width: M * 2 + CW,
    height: windowHeight(),
    frame: false,
    transparent: true,
    backgroundColor: '#00000000',
    resizable: false,
    movable: true,
    minimizable: false,
    maximizable: false,
    fullscreenable: false,
    skipTaskbar: true,
    hasShadow: false,
    alwaysOnTop: mode === 'top',
    focusable: true,
    show: false,
    title: '桌面监控挂件',
    webPreferences: {
      // Renderer does no polling of its own: state is pushed over IPC once a
      // second and the scene only repaints when that data actually changes.
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      spellcheck: false,
    },
  });

  win.setMenuBarVisibility(false);
  win.loadFile(path.join(__dirname, 'renderer', 'index.html'));
  win.once('ready-to-show', () => {
    if (!win || win.isDestroyed()) return;
    win.showInactive();
    applyMode();
  });
  win.on('moved', () => scheduleMoveSave());
  win.on('closed', () => { win = null; });
  win.webContents.on('render-process-gone', () => {
    if (win && !win.isDestroyed()) win.destroy();
    app.quit();
  });
}

function applyMode() {
  if (!win || win.isDestroyed()) return;
  if (mode === 'top') {
    win.setAlwaysOnTop(true, 'floating');
  } else {
    win.setAlwaysOnTop(false);
    win.blur();
  }
}

function resizeForState() {
  if (!win || win.isDestroyed()) return;
  const [x, y] = win.getPosition();
  const height = windowHeight();
  win.setResizable(true);
  win.setBounds({ x, y, width: M * 2 + CW, height });
  win.setResizable(false);
}

function pushUi() {
  if (!win || win.isDestroyed()) return;
  win.webContents.send('ui', {
    collapsed, mode, proc_mode: procMode, proc_rows: procRows,
  });
}

// --------------------------------------------------------------- autostart
function autostartCommand() {
  const exe = process.execPath;
  const appDir = app.getAppPath();
  return `"${exe}" "${appDir}"`;
}

function isAutostart() {
  try {
    const r = spawnSync('reg', ['query', RUN_KEY, '/v', RUN_NAME], { windowsHide: true, encoding: 'utf8' });
    return r.status === 0;
  } catch (_) { return false; }
}

function setAutostart(enable) {
  try {
    if (enable) {
      spawnSync('reg', ['add', RUN_KEY, '/v', RUN_NAME, '/t', 'REG_SZ', '/d', autostartCommand(), '/f'], { windowsHide: true });
    } else {
      spawnSync('reg', ['delete', RUN_KEY, '/v', RUN_NAME, '/f'], { windowsHide: true });
    }
  } catch (_) {}
}

// ------------------------------------------------------------------ actions
function doAction(name, payload) {
  if (name === 'drag-begin') {
    const c = screen.getCursorScreenPoint();
    const [wx, wy] = win.getPosition();
    dragGrab = { dx: c.x - wx, dy: c.y - wy };
  } else if (name === 'drag-move') {
    if (!dragGrab || !win || win.isDestroyed()) return;
    const c = screen.getCursorScreenPoint();
    win.setPosition(Math.round(c.x - dragGrab.dx), Math.round(c.y - dragGrab.dy));
  } else if (name === 'drag-end') {
    dragGrab = null;
    if (win && !win.isDestroyed()) {
      const [x, y] = win.getPosition();
      const p = clampPosition(x, y);
      if (p.x !== x || p.y !== y) win.setPosition(p.x, p.y);
    }
    saveConfig();
  } else if (name === 'button') {
    if (payload === 'close') {
      saveConfig();
      app.quit();
    } else if (payload === 'collapse') {
      toggleCollapse();
    } else if (payload === 'pin') {
      mode = mode === 'top' ? 'desktop' : 'top';
      applyMode();
      saveConfig();
      pushUi();
    }
  } else if (name === 'chip') {
    const m = payload;
    if (m !== 'mem' && m !== 'cpu' && m !== 'gpu') return;
    if (m === 'gpu' && !(lastState && lastState.gpu_proc_ok)) return;
    if (m === procMode) return;
    procMode = m;
    if (sampler) sampler.setProcMode(m);
    saveConfig();
    pushUi();
  }
}

function toggleCollapse() {
  collapsed = !collapsed;
  resizeForState();
  if (sampler) sampler.setCollapsed(collapsed);
  saveConfig();
  pushUi();
}

function showContextMenu() {
  const template = [
    {
      label: '置顶显示（浮在其他窗口上方）',
      type: 'radio',
      checked: mode === 'top',
      click: () => { if (mode !== 'top') { mode = 'top'; applyMode(); saveConfig(); pushUi(); } },
    },
    {
      label: '普通窗口（不置顶）',
      type: 'radio',
      checked: mode === 'desktop',
      click: () => { if (mode !== 'desktop') { mode = 'desktop'; applyMode(); saveConfig(); pushUi(); } },
    },
    { type: 'separator' },
    {
      label: '收起为迷你条',
      type: 'checkbox',
      checked: collapsed,
      click: (item) => { if (!!item.checked !== collapsed) toggleCollapse(); },
    },
    {
      label: '开机自动启动',
      type: 'checkbox',
      checked: isAutostart(),
      click: (item) => { setAutostart(!!item.checked); },
    },
    { type: 'separator' },
    { label: '退出挂件', click: () => { saveConfig(); app.quit(); } },
  ];
  const menu = Menu.buildFromTemplate(template);
  const c = screen.getCursorScreenPoint();
  menu.popup({ window: win, x: Math.max(0, c.x - (win ? win.getBounds().x : 0)), y: Math.max(0, c.y - (win ? win.getBounds().y : 0)) });
}

// --------------------------------------------------------------------- ipc
ipcMain.on('action', (_e, name, payload) => {
  try { doAction(name, payload); } catch (err) { console.error('action error', name, err); }
});
ipcMain.on('menu', () => { try { showContextMenu(); } catch (err) { console.error('menu error', err); } });
ipcMain.on('ready', () => {
  pushUi();
  if (lastState) { win.webContents.send('state', lastState); }
});

// -------------------------------------------------------------------- boot
const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else {
  // Software rendering + in-process GPU keeps the widget to 3 processes and
  // avoids a dedicated GPU process (~110 MB private). All updates are 1 Hz
  // SVG diffs, so hardware acceleration buys nothing here.
  app.disableHardwareAcceleration();
  app.commandLine.appendSwitch('in-process-gpu');

  app.whenReady().then(() => {
    cfg = loadConfig();
    mode = cfg.mode === 'desktop' ? 'desktop' : 'top';
    collapsed = !!cfg.collapsed;
    procMode = ['mem', 'gpu', 'cpu'].includes(cfg.proc_mode) ? cfg.proc_mode : 'mem';

    createWindow();

    sampler = new Sampler({
      procMode,
      collapsed,
      watchFile: path.join(CONFIG_DIR, '.gpu-watch'),
      getExcludePids: () => app.getAppMetrics().map(m => m.pid),
      onState: (state) => {
        // GPU process ranking unavailable on this machine -> fall back to memory
        if (procMode === 'gpu' && state.gpu_proc_ready && !state.gpu_proc_ok) {
          procMode = 'mem';
          sampler.setProcMode('mem');
          saveConfig();
        }
        state.ui = { collapsed, mode, proc_mode: procMode, proc_rows: procRows };
        lastState = state;
        if (win && !win.isDestroyed()) win.webContents.send('state', state);
      },
    });
    sampler.start();

    screen.on('display-metrics-changed', () => {
      if (!win || win.isDestroyed()) return;
      const [x, y] = win.getPosition();
      const p = clampPosition(x, y);
      win.setPosition(p.x, p.y);
    });
  });

  app.on('before-quit', () => {
    if (ownPidTimer) clearInterval(ownPidTimer);
    if (sampler) sampler.stop();
  });

  app.on('window-all-closed', () => { app.quit(); });
}
