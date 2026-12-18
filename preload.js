// 预加载：安全地向网页暴露原生能力
const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('govdocDesktop', {
  isDesktop: true,
  pickFolder: () => ipcRenderer.invoke('pick-folder'),
  openPath: (target) => ipcRenderer.invoke('open-path', target),
});
