'use strict';
// The complete bridge surface (contextIsolation on, no Node in the renderer).
const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('whisphand', {
  setGhostVisible: (v) => ipcRenderer.send('ghost-visible', v === true),
  setCardVisible: (v) => ipcRenderer.send('card-visible', v === true),
  getLaunchToken: () => ipcRenderer.invoke('launch-token'),
});
