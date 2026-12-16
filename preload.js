'use strict';
const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('widget', {
  onState: (cb) => { ipcRenderer.on('state', (_e, s) => cb(s)); },
  onUi: (cb) => { ipcRenderer.on('ui', (_e, u) => cb(u)); },
  action: (name, payload) => { ipcRenderer.send('action', name, payload); },
  menu: () => { ipcRenderer.send('menu'); },
  ready: () => { ipcRenderer.send('ready'); },
});
