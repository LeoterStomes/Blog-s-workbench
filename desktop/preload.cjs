const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('desktop', Object.freeze({
  isElectron: true,
  platform: process.platform,
  getInfo: () => ipcRenderer.invoke('desktop:info'),
  minimizeWindow: () => ipcRenderer.invoke('window:minimize'),
  toggleMaximizeWindow: () => ipcRenderer.invoke('window:toggle-maximize'),
  closeWindow: () => ipcRenderer.invoke('window:close'),
  focusRenderer: () => ipcRenderer.invoke('renderer:focus'),
  isWindowMaximized: () => ipcRenderer.invoke('window:is-maximized'),
  onWindowState: (callback) => {
    const listener = (_event, state) => callback(state);
    ipcRenderer.on('window:state', listener);
    return () => ipcRenderer.removeListener('window:state', listener);
  },
  openBrowser: (url, bounds) => ipcRenderer.invoke('browser:open', url, bounds),
  newBrowserTab: (url, bounds) => ipcRenderer.invoke('browser:new-tab', url, bounds),
  activateBrowserTab: (tabId, bounds) => ipcRenderer.invoke('browser:activate', tabId, bounds),
  closeBrowserTab: (tabId) => ipcRenderer.invoke('browser:close-tab', tabId),
  showBrowser: (bounds) => ipcRenderer.invoke('browser:show', bounds),
  hideBrowser: () => ipcRenderer.invoke('browser:hide'),
  setBrowserBounds: (bounds) => ipcRenderer.invoke('browser:set-bounds', bounds),
  closeBrowser: () => ipcRenderer.invoke('browser:close'),
  navigateBrowser: (url) => ipcRenderer.invoke('browser:navigate', url),
  browserBack: () => ipcRenderer.invoke('browser:back'),
  browserForward: () => ipcRenderer.invoke('browser:forward'),
  browserReload: () => ipcRenderer.invoke('browser:reload'),
  browserStop: () => ipcRenderer.invoke('browser:stop'),
  getBrowserState: () => ipcRenderer.invoke('browser:state'),
  captureBrowserContext: () => ipcRenderer.invoke('browser:capture-context'),
  onBrowserState: (callback) => {
    const listener = (_event, state) => callback(state);
    ipcRenderer.on('browser:state', listener);
    return () => ipcRenderer.removeListener('browser:state', listener);
  },
  getWorkspace: () => ipcRenderer.invoke('workspace:get'),
  chooseWorkspace: () => ipcRenderer.invoke('workspace:choose'),
  listWorkspace: (relativePath = '') => ipcRenderer.invoke('workspace:list', relativePath),
  readWorkspaceText: (relativePath) => ipcRenderer.invoke('workspace:read-text', relativePath),
  openWorkspace: () => ipcRenderer.invoke('workspace:open'),
  revealWorkspace: () => ipcRenderer.invoke('workspace:reveal'),
  openFile: (relativePath) => ipcRenderer.invoke('workspace:open-file', relativePath),
  revealFile: (relativePath) => ipcRenderer.invoke('workspace:reveal-file', relativePath),
  getFileSystemRoots: () => ipcRenderer.invoke('filesystem:roots'),
  chooseFileSystemDirectory: () => ipcRenderer.invoke('filesystem:choose-directory'),
  listFileSystem: (absolutePath) => ipcRenderer.invoke('filesystem:list', absolutePath),
  openPath: (absolutePath) => ipcRenderer.invoke('filesystem:open', absolutePath),
  revealPath: (absolutePath) => ipcRenderer.invoke('filesystem:reveal', absolutePath),
}));
