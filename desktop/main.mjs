import { app, BrowserWindow, dialog, ipcMain, shell, WebContentsView } from 'electron';
import { spawn } from 'node:child_process';
import { existsSync, mkdirSync, readFileSync, realpathSync, statSync, writeFileSync } from 'node:fs';
import { dirname, isAbsolute, join, normalize, resolve, sep } from 'node:path';
import { fileURLToPath } from 'node:url';
import { startWorkbenchServer } from './local-server.mjs';
import { BROWSER_CAPTURE_SCRIPT, normalizeBrowserUrl, sanitizeBrowserBounds } from './browser-utils.mjs';
import { listComputerDirectoryEntries, listWorkspaceDirectory } from './filesystem-utils.mjs';

const __dirname = dirname(fileURLToPath(import.meta.url));
const developmentRoot = resolve(__dirname, '..');
const resourceRoot = app.isPackaged ? process.resourcesPath : developmentRoot;
const frontendRoot = app.isPackaged
  ? join(resourceRoot, 'web')
  : join(resourceRoot, 'astro-blog', 'dist', 'client');
const backendRoot = app.isPackaged
  ? join(resourceRoot, 'backend')
  : join(resourceRoot, 'python-backend');
const backendPort = Number(process.env.WORKBENCH_BACKEND_PORT || 1236);
const sitePort = Number(process.env.WORKBENCH_SITE_PORT || 4410);
const settingsPath = () => join(app.getPath('userData'), 'desktop-settings.json');
const appConfigPath = () => join(__dirname, 'app-config.json');

let mainWindow = null;
let localServer = null;
let backendProcess = null;
let workspaceRoot = '';
let isQuitting = false;
const embeddedBrowserTabs = new Map();
let activeBrowserTabId = null;
let nextBrowserTabId = 1;
let embeddedBrowserAttached = false;
let attachedBrowserTabId = null;
let embeddedBrowserBounds = null;

function readSettings() {
  try {
    return JSON.parse(readFileSync(settingsPath(), 'utf8'));
  } catch {
    return {};
  }
}

function writeSettings(next) {
  mkdirSync(dirname(settingsPath()), { recursive: true });
  writeFileSync(settingsPath(), JSON.stringify(next, null, 2), 'utf8');
}

function configuredBackendUrl() {
  let appConfig = {};
  try {
    appConfig = JSON.parse(readFileSync(appConfigPath(), 'utf8'));
  } catch {
    appConfig = {};
  }
  const value = String(
    process.env.WORKBENCH_BACKEND_URL
    || appConfig.backendUrl
    || readSettings().backendUrl
    || '',
  ).trim().replace(/\/+$/, '');
  if (!value) return '';
  const parsed = new URL(value);
  if (!['http:', 'https:'].includes(parsed.protocol)) {
    throw new Error('配置的后端地址仅支持 HTTP 或 HTTPS');
  }
  if (parsed.username || parsed.password || parsed.search || parsed.hash || parsed.pathname !== '/') {
    throw new Error('后端地址必须是纯域名根地址，不能包含路径、查询或登录凭据');
  }
  if (
    parsed.protocol === 'http:'
    && !['127.0.0.1', 'localhost', '::1'].includes(parsed.hostname)
  ) {
    throw new Error('远程后端必须使用 HTTPS，只有本机开发地址可以使用 HTTP');
  }
  return value;
}

function ensureWorkspace() {
  const saved = readSettings().workspace;
  workspaceRoot = saved || join(app.getPath('documents'), 'Ray Workbench');
  mkdirSync(workspaceRoot, { recursive: true });
  const settings = readSettings();
  if (settings.workspace !== workspaceRoot) writeSettings({ ...settings, workspace: workspaceRoot });
}

function safeWorkspacePath(relativePath = '') {
  const candidate = resolve(workspaceRoot, normalize(relativePath));
  if (candidate !== resolve(workspaceRoot) && !candidate.startsWith(resolve(workspaceRoot) + sep)) {
    throw new Error('路径超出当前工作区');
  }
  if (!existsSync(candidate)) return candidate;
  const resolvedRoot = realpathSync(workspaceRoot);
  const resolvedCandidate = realpathSync(candidate);
  if (resolvedCandidate !== resolvedRoot && !resolvedCandidate.startsWith(resolvedRoot + sep)) {
    throw new Error('路径通过链接指向了工作区之外');
  }
  return resolvedCandidate;
}

async function listDirectory(relativePath = '') {
  const target = safeWorkspacePath(relativePath);
  return listWorkspaceDirectory(target, workspaceRoot);
}

function getFileSystemRoots() {
  const locations = [
    { name: '用户目录', path: app.getPath('home'), kind: 'home' },
    { name: '桌面', path: app.getPath('desktop'), kind: 'location' },
    { name: '文档', path: app.getPath('documents'), kind: 'location' },
    { name: '下载', path: app.getPath('downloads'), kind: 'location' },
  ];
  const drives = [];
  for (let code = 65; code <= 90; code += 1) {
    const root = `${String.fromCharCode(code)}:\\`;
    if (existsSync(root)) {
      drives.push({
        name: `${String.fromCharCode(code)}:`,
        path: root,
        kind: code === 67 ? 'system-drive' : 'drive',
      });
    }
  }
  return { locations: locations.filter(item => existsSync(item.path)), drives };
}

async function listComputerDirectory(absolutePath) {
  if (!absolutePath || !isAbsolute(absolutePath)) throw new Error('需要绝对路径');
  const target = resolve(absolutePath);
  if (!existsSync(target)) throw new Error('目录不存在');
  const { entries, truncated } = await listComputerDirectoryEntries(target);
  return {
    path: target,
    parent: dirname(target) === target ? null : dirname(target),
    entries,
    truncated,
  };
}

function activeBrowserTab() {
  return embeddedBrowserTabs.get(activeBrowserTabId) || null;
}

function browserTabState(tab) {
  const contents = tab?.view?.webContents;
  return {
    id: tab?.id || '',
    active: tab?.id === activeBrowserTabId,
    url: contents && !contents.isDestroyed() ? contents.getURL() : '',
    title: contents && !contents.isDestroyed() ? contents.getTitle() : '',
    loading: Boolean(contents && !contents.isDestroyed() && contents.isLoading()),
    canGoBack: Boolean(contents && !contents.isDestroyed() && (
      contents.navigationHistory?.canGoBack?.() ?? contents.canGoBack?.()
    )),
    canGoForward: Boolean(contents && !contents.isDestroyed() && (
      contents.navigationHistory?.canGoForward?.() ?? contents.canGoForward?.()
    )),
    error: tab?.error || '',
  };
}

function browserViewState() {
  const active = browserTabState(activeBrowserTab());
  return {
    open: embeddedBrowserAttached,
    activeTabId: active.id,
    tabs: [...embeddedBrowserTabs.values()].map(browserTabState),
    url: active.url,
    title: active.title,
    loading: active.loading,
    canGoBack: active.canGoBack,
    canGoForward: active.canGoForward,
    error: active.error,
  };
}

function notifyBrowserState() {
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.webContents.send('browser:state', browserViewState());
  }
}

function createBrowserTab(url = 'https://www.bing.com') {
  const view = new WebContentsView({
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      partition: 'persist:workbench-web',
    },
  });
  const tab = {
    id: `web-${nextBrowserTabId++}`,
    view,
    error: '',
  };
  embeddedBrowserTabs.set(tab.id, tab);
  activeBrowserTabId = tab.id;
  const contents = view.webContents;
  contents.session.setPermissionRequestHandler((_webContents, _permission, callback) => callback(false));
  contents.session.setPermissionCheckHandler(() => false);
  contents.setWindowOpenHandler(({ url }) => {
    try {
      const nextTab = createBrowserTab(normalizeBrowserUrl(url));
      if (embeddedBrowserBounds) showBrowserTab(nextTab, embeddedBrowserBounds);
    } catch {
      // Ignore non-web popup URLs.
    }
    return { action: 'deny' };
  });
  contents.on('will-navigate', (event, url) => {
    if (!/^https?:\/\//i.test(url)) event.preventDefault();
  });
  contents.on('will-redirect', (event, url) => {
    if (!/^https?:\/\//i.test(url)) event.preventDefault();
  });
  contents.on('did-start-loading', () => {
    tab.error = '';
    notifyBrowserState();
  });
  contents.on('did-stop-loading', () => {
    if (tab.error.startsWith('ERR_ABORTED')) tab.error = '';
    notifyBrowserState();
  });
  contents.on('did-navigate', () => {
    tab.error = '';
    notifyBrowserState();
  });
  contents.on('did-navigate-in-page', notifyBrowserState);
  contents.on('page-title-updated', notifyBrowserState);
  contents.on('did-fail-load', (_event, code, description, url, isMainFrame) => {
    if (!isMainFrame || code === -3) return;
    tab.error = `${description || '页面加载失败'}（${code}）`;
    console.error(`[browser] ${url}: ${tab.error}`);
    notifyBrowserState();
  });
  const targetUrl = normalizeBrowserUrl(url);
  contents.loadURL(targetUrl).catch(error => {
    const message = error instanceof Error ? error.message : String(error);
    tab.error = /ERR_ABORTED|\(-3\)/.test(message) ? '' : message;
    notifyBrowserState();
  });
  notifyBrowserState();
  return tab;
}

function showBrowserTab(tab, bounds) {
  const safeBounds = sanitizeBrowserBounds(bounds);
  const attachedTab = embeddedBrowserTabs.get(attachedBrowserTabId);
  if (attachedTab && attachedTab.id !== tab.id && mainWindow) {
    mainWindow.contentView.removeChildView(attachedTab.view);
  }
  activeBrowserTabId = tab.id;
  if (!embeddedBrowserAttached || attachedBrowserTabId !== tab.id) {
    mainWindow.contentView.addChildView(tab.view);
  }
  embeddedBrowserAttached = true;
  attachedBrowserTabId = tab.id;
  embeddedBrowserBounds = safeBounds;
  tab.view.setBounds(safeBounds);
  notifyBrowserState();
  return browserViewState();
}

function focusMainRenderer() {
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.webContents.focus();
  }
}

function showEmbeddedBrowser(url, bounds) {
  let tab = activeBrowserTab();
  if (!tab) tab = createBrowserTab(url || 'https://www.bing.com');
  return showBrowserTab(tab, bounds);
}

function newEmbeddedBrowserTab(url, bounds) {
  const tab = createBrowserTab(url || 'https://www.bing.com');
  return showBrowserTab(tab, bounds);
}

function activateEmbeddedBrowserTab(tabId, bounds) {
  const tab = embeddedBrowserTabs.get(tabId);
  if (!tab) throw new Error('网页标签不存在');
  return showBrowserTab(tab, bounds || embeddedBrowserBounds);
}

function closeEmbeddedBrowserTab(tabId) {
  const tab = embeddedBrowserTabs.get(tabId);
  if (!tab) return browserViewState();
  if (attachedBrowserTabId === tabId && mainWindow) {
    mainWindow.contentView.removeChildView(tab.view);
    embeddedBrowserAttached = false;
    attachedBrowserTabId = null;
  }
  embeddedBrowserTabs.delete(tabId);
  if (!tab.view.webContents.isDestroyed()) tab.view.webContents.close();
  if (activeBrowserTabId === tabId) {
    activeBrowserTabId = [...embeddedBrowserTabs.keys()].at(-1) || null;
    const next = activeBrowserTab();
    if (next && embeddedBrowserBounds) showBrowserTab(next, embeddedBrowserBounds);
    else focusMainRenderer();
  }
  notifyBrowserState();
  return browserViewState();
}

function hideEmbeddedBrowser() {
  const attachedTab = embeddedBrowserTabs.get(attachedBrowserTabId);
  if (embeddedBrowserAttached && attachedTab && mainWindow) {
    mainWindow.contentView.removeChildView(attachedTab.view);
  }
  embeddedBrowserAttached = false;
  attachedBrowserTabId = null;
  focusMainRenderer();
  notifyBrowserState();
  return true;
}

function showEmbeddedBrowserView(bounds) {
  const tab = activeBrowserTab();
  if (!tab) return showEmbeddedBrowser('https://www.bing.com', bounds);
  return showBrowserTab(tab, bounds);
}

async function waitForBackend(timeoutMs = 25000) {
  const startedAt = Date.now();
  const remoteUrl = configuredBackendUrl();
  const healthUrl = remoteUrl
    ? `${remoteUrl}/api/health`
    : `http://127.0.0.1:${backendPort}/api/health`;
  while (Date.now() - startedAt < timeoutMs) {
    try {
      const response = await fetch(healthUrl);
      if (response.ok) return true;
    } catch {
      // Backend is still starting.
    }
    await new Promise(resolveWait => setTimeout(resolveWait, 400));
  }
  return false;
}

async function ensureBackend() {
  const remoteUrl = configuredBackendUrl();
  if (remoteUrl) {
    if (await waitForBackend(10000)) return;
    throw new Error(`远程 Agent Gateway 无法连接：${remoteUrl}`);
  }
  if (app.isPackaged) {
    throw new Error('发行版未配置远程后端，请设置 WORKBENCH_BACKEND_URL 或 app-config.json');
  }
  if (await waitForBackend(1200)) return;

  const python = process.env.WORKBENCH_PYTHON || 'python';
  backendProcess = spawn(python, [
    '-m', 'uvicorn', 'main:app',
    '--host', '127.0.0.1',
    '--port', String(backendPort),
  ], {
    cwd: backendRoot,
    env: {
      ...process.env,
      PYTHONUNBUFFERED: '1',
      WORKBENCH_DATA_ROOT: join(app.getPath('userData'), 'data'),
    },
    windowsHide: true,
    stdio: ['ignore', 'pipe', 'pipe'],
  });

  backendProcess.stdout?.on('data', data => process.stdout.write(`[gateway] ${data}`));
  backendProcess.stderr?.on('data', data => process.stderr.write(`[gateway] ${data}`));
  backendProcess.on('exit', code => {
    if (code !== 0 && !isQuitting) console.error(`Agent Gateway exited with code ${code}`);
  });

  if (!(await waitForBackend())) {
    throw new Error(`Agent Gateway 未能在端口 ${backendPort} 启动`);
  }
}

async function chooseWorkspace() {
  const result = await dialog.showOpenDialog(mainWindow, {
    title: '选择内容工作区',
    defaultPath: workspaceRoot,
    properties: ['openDirectory', 'createDirectory'],
  });
  if (result.canceled || result.filePaths.length === 0) return null;
  workspaceRoot = result.filePaths[0];
  writeSettings({ ...readSettings(), workspace: workspaceRoot });
  mainWindow?.webContents.send('workspace:changed', workspaceRoot);
  return workspaceRoot;
}

async function createWindow() {
  const qaAttachUrl = process.env.WORKBENCH_QA_ATTACH_URL;
  if (qaAttachUrl) {
    localServer = { url: qaAttachUrl.replace(/\/+$/, '') };
  } else {
    await ensureBackend();
    const remoteUrl = configuredBackendUrl();
    localServer = await startWorkbenchServer({
      root: frontendRoot,
      backendPort,
      backendUrl: remoteUrl || undefined,
      port: sitePort,
    });
  }

  mainWindow = new BrowserWindow({
    width: 1480,
    height: 960,
    minWidth: 1040,
    minHeight: 700,
    show: false,
    frame: false,
    thickFrame: true,
    autoHideMenuBar: true,
    icon: join(__dirname, 'assets', 'icon.png'),
    backgroundColor: '#f4f6fb',
    title: 'Ray Workbench',
    webPreferences: {
      preload: join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });
  mainWindow.setMenu(null);

  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:\/\//i.test(url)) shell.openExternal(url);
    return { action: 'deny' };
  });
  // Migrate away from the old whole-page zoom setting used by early builds.
  mainWindow.webContents.setZoomFactor(1);
  mainWindow.webContents.on('will-navigate', (event, url) => {
    if (!url.startsWith(localServer.url)) event.preventDefault();
  });
  mainWindow.webContents.on('console-message', (_event, level, message, line, sourceId) => {
    if (process.env.WORKBENCH_QA_SCREENSHOT) {
      console.log(`[renderer:${level}] ${message} (${sourceId}:${line})`);
    }
  });
  mainWindow.webContents.on('did-fail-load', (_event, code, description, url) => {
    console.error(`[renderer] load failed ${code} ${description}: ${url}`);
  });
  mainWindow.webContents.on('render-process-gone', (_event, details) => {
    console.error(`[renderer] process gone: ${JSON.stringify(details)}`);
  });
  const notifyWindowState = () => {
    if (!mainWindow?.isDestroyed()) {
      mainWindow.webContents.send('window:state', {
        maximized: mainWindow.isMaximized(),
        fullscreen: mainWindow.isFullScreen(),
      });
    }
  };
  mainWindow.on('maximize', notifyWindowState);
  mainWindow.on('unmaximize', notifyWindowState);
  mainWindow.on('enter-full-screen', notifyWindowState);
  mainWindow.on('leave-full-screen', notifyWindowState);
  mainWindow.on('focus', focusMainRenderer);
  mainWindow.once('ready-to-show', () => mainWindow.show());
  await mainWindow.loadURL(`${localServer.url}/workbench`);
  mainWindow.webContents.setZoomFactor(1);
  await captureQaScreenshot();
}

async function captureQaScreenshot() {
  const target = process.env.WORKBENCH_QA_SCREENSHOT;
  if (app.isPackaged || !target || !mainWindow) return;
  mainWindow.show();
  mainWindow.focus();
  const qaWidth = Number(process.env.WORKBENCH_QA_WIDTH || 0);
  const qaHeight = Number(process.env.WORKBENCH_QA_HEIGHT || 0);
  if (qaWidth > 0 && qaHeight > 0) mainWindow.setContentSize(qaWidth, qaHeight);
  if (process.env.WORKBENCH_QA_MAXIMIZE === '1') mainWindow.maximize();
  await new Promise(resolveWait => setTimeout(resolveWait, 2500));
  if (process.env.WORKBENCH_QA_EDITOR_RECOVERY === '1') {
    await mainWindow.loadURL(`${localServer.url}/editor`);
    await new Promise(resolveWait => setTimeout(resolveWait, 1800));
    await mainWindow.webContents.executeJavaScript(`(() => {
      const title = document.querySelector('input[placeholder="文章标题..."]');
      const editor = document.querySelector('.editor-area');
      if (!title || !editor) return false;
      title.value = '本地自动保存验证';
      title.dispatchEvent(new Event('input', { bubbles: true }));
      editor.innerHTML = '<p>这是一段只用来验证崩溃恢复的本地草稿。</p>';
      editor.dispatchEvent(new Event('input', { bubbles: true }));
      return true;
    })()`, true);
    await new Promise(resolveWait => setTimeout(resolveWait, 1600));
    const countDraftRecords = `new Promise((resolve, reject) => {
      const request = indexedDB.open('ray-workbench-drafts', 1);
      request.onerror = () => reject(request.error);
      request.onsuccess = () => {
        const database = request.result;
        if (!database.objectStoreNames.contains('drafts')) {
          resolve(0);
          return;
        }
        const count = database.transaction('drafts', 'readonly').objectStore('drafts').count();
        count.onsuccess = () => resolve(count.result);
        count.onerror = () => reject(count.error);
      };
    })`;
    const draftKeysBeforeReload = await mainWindow.webContents.executeJavaScript(
      countDraftRecords,
      true,
    );
    mainWindow.reload();
    await new Promise(resolveWait => setTimeout(resolveWait, 2000));
    const recoveryState = await mainWindow.webContents.executeJavaScript(`(async () => ({
      visible: Boolean(document.querySelector('.draft-recovery-banner')),
      text: document.querySelector('.draft-recovery-banner')?.textContent?.trim() || '',
      title: document.querySelector('input[placeholder="文章标题..."]')?.value || '',
      draftKeys: await new Promise((resolve, reject) => {
        const request = indexedDB.open('ray-workbench-drafts', 1);
        request.onerror = () => reject(request.error);
        request.onsuccess = () => {
          const database = request.result;
          if (!database.objectStoreNames.contains('drafts')) {
            resolve(0);
            return;
          }
          const count = database.transaction('drafts', 'readonly').objectStore('drafts').count();
          count.onsuccess = () => resolve(count.result);
          count.onerror = () => reject(count.error);
        };
      }),
    }))()`, true);
    const editorImage = await mainWindow.webContents.capturePage();
    mkdirSync(dirname(target), { recursive: true });
    writeFileSync(target, editorImage.toPNG());
    await mainWindow.webContents.executeJavaScript(
      "document.querySelector('.draft-recovery-actions .quiet')?.click()",
      true,
    );
    await new Promise(resolveWait => setTimeout(resolveWait, 500));
    const draftKeysAfterDiscard = await mainWindow.webContents.executeJavaScript(
      countDraftRecords,
      true,
    );
    console.log(`[qa] editorRecovery=${JSON.stringify({
      draftKeysBeforeReload,
      ...recoveryState,
      draftKeysAfterDiscard,
    })}`);
    if (process.env.WORKBENCH_QA_EXIT === '1') app.quit();
    return;
  }
  if (process.env.WORKBENCH_QA_OPEN_BLOG === '1') {
    await mainWindow.webContents.executeJavaScript(
      "document.querySelector('.blog-button')?.click()",
      true,
    );
    await new Promise(resolveWait => setTimeout(resolveWait, 1200));
    if (process.env.WORKBENCH_QA_INSPECT_BLOG_ACTIONS === '1') {
      const hitData = await mainWindow.webContents.executeJavaScript(`(() => {
        const items = [
          document.querySelector('.blog-window-actions a'),
          document.querySelector('.blog-window-actions button'),
        ].filter(Boolean);
        return {
          topbarRegion: getComputedStyle(document.querySelector('.workbench-topbar')).getPropertyValue('-webkit-app-region'),
          overlayRegion: getComputedStyle(document.querySelector('.blog-overlay')).getPropertyValue('-webkit-app-region'),
          actions: items.map(element => {
            const rect = element.getBoundingClientRect();
            const hit = document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2);
            return {
              text: element.textContent.trim(),
              rect: { x: rect.x, y: rect.y, width: rect.width, height: rect.height },
              hitTag: hit?.tagName || '',
              hitClass: hit?.className || '',
              ownRegion: getComputedStyle(element).getPropertyValue('-webkit-app-region'),
            };
          }),
        };
      })()`, true);
      console.log(`[qa] blogActions=${JSON.stringify(hitData)}`);
    }
    if (process.env.WORKBENCH_QA_CLICK_BLOG_CLOSE === '1') {
      const rect = await mainWindow.webContents.executeJavaScript(`(() => {
        const button = document.querySelector('.blog-window-actions button');
        if (!button) return null;
        const rect = button.getBoundingClientRect();
        return { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 };
      })()`, true);
      if (rect) {
        mainWindow.webContents.sendInputEvent({ type: 'mouseMove', x: rect.x, y: rect.y });
        mainWindow.webContents.sendInputEvent({ type: 'mouseDown', x: rect.x, y: rect.y, button: 'left', clickCount: 1 });
        mainWindow.webContents.sendInputEvent({ type: 'mouseUp', x: rect.x, y: rect.y, button: 'left', clickCount: 1 });
        await new Promise(resolveWait => setTimeout(resolveWait, 700));
      }
    }
  }
  const qaSection = process.env.WORKBENCH_QA_SECTION;
  if (qaSection) {
    await mainWindow.webContents.executeJavaScript(`(() => {
      const item = [...document.querySelectorAll('.nav-item')]
        .find(element => element.textContent.trim().startsWith(${JSON.stringify(qaSection)}));
      if (!item) return false;
      item.click();
      return true;
    })()`, true);
    await new Promise(resolveWait => setTimeout(resolveWait, 1800));
  }
  if (process.env.WORKBENCH_QA_NOTE_CREATE === '1') {
    const noteState = await mainWindow.webContents.executeJavaScript(`(async () => {
      const wait = ms => new Promise(resolveWait => setTimeout(resolveWait, ms));
      const notesNav = [...document.querySelectorAll('.nav-item')]
        .find(element => element.textContent.trim().startsWith('笔记'));
      notesNav?.click();
      await wait(900);
      document.querySelector('.note-folder-add')?.click();
      await wait(120);
      const folderInput = document.querySelector('.note-folder-create input');
      if (folderInput) {
        folderInput.value = 'QA 文件夹';
        folderInput.dispatchEvent(new Event('input', { bubbles: true }));
        folderInput.form?.requestSubmit();
      }
      await wait(700);
      const createdFolder = [...document.querySelectorAll('.note-folder-row')]
        .find(row => row.textContent.includes('QA 文件夹'));
      createdFolder?.querySelector('.note-folder-open')?.click();
      await wait(500);
      document.querySelector('.notes-primary')?.click();
      await wait(250);
      const templateButtons = [...document.querySelectorAll('.note-template-grid > button')];
      templateButtons.find(button => button.textContent.includes('研究笔记'))?.click();
      const titleInput = document.querySelector('.note-new-title input');
      if (titleInput) {
        titleInput.value = 'QA 笔记模块验证';
        titleInput.dispatchEvent(new Event('input', { bubbles: true }));
      }
      document.querySelector('.note-template-panel > footer button')?.click();
      await wait(1500);
      const firstParagraph = document.querySelector('.note-section .note-paragraph');
      if (firstParagraph) {
        firstParagraph.value = '/';
        firstParagraph.dispatchEvent(new Event('input', { bubbles: true }));
        await wait(120);
        [...document.querySelectorAll('.note-slash-menu button')]
          .find(button => button.textContent.includes('代码块'))?.dispatchEvent(new MouseEvent('mousedown', { bubbles: true }));
        await wait(180);
      }
      for (const label of ['高亮块', '表格', '列表']) {
        const paragraph = document.querySelector('.note-paragraph');
        if (paragraph) {
          paragraph.value = '/';
          paragraph.dispatchEvent(new Event('input', { bubbles: true }));
        }
        await wait(100);
        [...document.querySelectorAll('.note-slash-menu button')]
          .find(button => button.textContent.includes(label))?.dispatchEvent(new MouseEvent('mousedown', { bubbles: true }));
        await wait(180);
      }
      const listInput = document.querySelector('.block-list .note-list-item input[type="text"]');
      if (listInput) {
        listInput.value = '这是一条用于验证完整宽度和编辑能力的本地命令说明。';
        listInput.dispatchEvent(new Event('input', { bubbles: true }));
      }
      const listEditor = document.querySelector('.block-list .note-list-block');
      const listInputWidth = listInput?.getBoundingClientRect().width || 0;
      const listEditorWidth = listEditor?.getBoundingClientRect().width || 0;
      const addBlockVisible = Boolean(document.querySelector('.note-add-block'));
      const codeInput = document.querySelector('.block-code textarea');
      if (codeInput) {
        codeInput.value = "const answer: number = 42;\\nconsole.log(answer);";
        codeInput.dispatchEvent(new Event('input', { bubbles: true }));
        const languageSelect = document.querySelector('.note-code-head select');
        if (languageSelect) {
          languageSelect.value = 'typescript';
          languageSelect.dispatchEvent(new Event('change', { bubbles: true }));
        }
      }
      const secondParagraph = document.querySelectorAll('.note-section')[1]?.querySelector('.note-paragraph');
      if (secondParagraph) {
        secondParagraph.value = '**';
        secondParagraph.dispatchEvent(new Event('input', { bubbles: true }));
        secondParagraph.dispatchEvent(new KeyboardEvent('keydown', { key: ' ', bubbles: true }));
      }
      await wait(150);
      const headingInput = document.querySelector('.block-heading input:not([type="checkbox"])');
      const blocksBeforeHeadingEnter = document.querySelectorAll('.note-block').length;
      if (headingInput) {
        headingInput.value = '从标题继续写正文';
        headingInput.dispatchEvent(new Event('input', { bubbles: true }));
        headingInput.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
      }
      await wait(150);
      const blocksAfterHeadingEnter = document.querySelectorAll('.note-block').length;
      const headingBlock = document.querySelector('.block-heading');
      const headingBlockHeight = headingBlock?.getBoundingClientRect().height || 0;
      const continuation = headingBlock?.nextElementSibling?.querySelector('.note-paragraph');
      let tabInsertedSpaces = false;
      let paragraphAutoHeight = false;
      let paragraphFontWeight = '';
      let paragraphFontSize = '';
      let paragraphColor = '';
      if (continuation) {
        continuation.value = '正文格式验证';
        continuation.dispatchEvent(new Event('input', { bubbles: true }));
        continuation.focus();
        continuation.setSelectionRange(continuation.value.length, continuation.value.length);
        continuation.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', bubbles: true, cancelable: true }));
        await wait(40);
        tabInsertedSpaces = continuation.value.endsWith('  ');
        const singleLineHeight = continuation.getBoundingClientRect().height;
        document.querySelector('.note-format-buttons button[title^="加粗"]')
          ?.dispatchEvent(new MouseEvent('mousedown', { bubbles: true }));
        const fontSizeSelect = document.querySelector('.note-format-size select');
        if (fontSizeSelect) {
          fontSizeSelect.value = '18';
          fontSizeSelect.dispatchEvent(new Event('change', { bubbles: true }));
        }
        document.querySelector('.note-format-colors button[title="文字颜色 #5b7bff"]')
          ?.dispatchEvent(new MouseEvent('mousedown', { bubbles: true }));
        continuation.value = '正文格式验证\\n自适应第二行\\n自适应第三行';
        continuation.dispatchEvent(new Event('input', { bubbles: true }));
        await wait(40);
        const paragraphStyle = getComputedStyle(continuation);
        paragraphFontWeight = paragraphStyle.fontWeight;
        paragraphFontSize = paragraphStyle.fontSize;
        paragraphColor = paragraphStyle.color;
        paragraphAutoHeight = continuation.getBoundingClientRect().height > singleLineHeight;
      }
      const blocksBeforeDelete = document.querySelectorAll('.note-block').length;
      const deleteTarget = document.querySelector('.block-table');
      deleteTarget?.focus();
      deleteTarget?.dispatchEvent(new KeyboardEvent('keydown', { key: 'Delete', bubbles: true }));
      await wait(100);
      const blocksAfterDelete = document.querySelectorAll('.note-block').length;
      const slashAnchor = document.querySelector('.note-paragraph');
      if (slashAnchor) {
        slashAnchor.value = '/';
        slashAnchor.dispatchEvent(new Event('input', { bubbles: true }));
      }
      await wait(100);
      const slashFontSize = getComputedStyle(document.querySelector('.note-slash-menu strong') || document.body).fontSize;
      document.dispatchEvent(new MouseEvent('mousedown', { bubbles: true }));
      if (${JSON.stringify(process.env.WORKBENCH_QA_NOTE_SKIP_AGENT !== '1')}) {
        document.querySelector('.note-agent-trigger')?.click();
        await wait(250);
        [...document.querySelectorAll('.note-agent-quick button')]
          .find(button => button.textContent.includes('查缺口'))?.click();
      }
      document.querySelector('.main-scroll').scrollTop = 0;
      await wait(${JSON.stringify(process.env.WORKBENCH_QA_NOTE_SKIP_AGENT === '1' ? 1500 : 18000)});
      return {
        title: document.querySelector('.note-title-input')?.value || '',
        noteCards: document.querySelectorAll('.note-list-card').length,
        sections: document.querySelectorAll('.note-section').length,
        blocks: document.querySelectorAll('.note-block').length,
        codeBlocks: document.querySelectorAll('.block-code').length,
        callouts: document.querySelectorAll('.block-callout').length,
        tables: document.querySelectorAll('.block-table').length,
        highlightedTokens: document.querySelectorAll('.note-code .token').length,
        listInputWidth,
        listEditorWidth,
        addBlockVisible,
        folderRows: document.querySelectorAll('.note-folder-row').length,
        convertedHeadings: document.querySelectorAll('.block-heading').length,
        agentPanel: Boolean(document.querySelector('.note-agent-popover')),
        contextHidden: getComputedStyle(document.querySelector('.workbench-context')).display === 'none',
        agentMessages: document.querySelectorAll('.note-agent-feed article').length,
        agentBusy: document.querySelector('.note-agent-compose button')?.disabled || false,
        agentText: document.querySelector('.note-agent-feed')?.textContent?.trim().slice(0, 800) || '',
        headingEnterCreatedParagraph: blocksAfterHeadingEnter > blocksBeforeHeadingEnter,
        headingBlockHeight,
        tabInsertedSpaces,
        paragraphAutoHeight,
        paragraphFontWeight,
        paragraphFontSize,
        paragraphColor,
        deleteKeyRemovedBlock: blocksAfterDelete < blocksBeforeDelete,
        slashFontSize,
      };
    })()`, true);
    console.log(`[qa] noteModule=${JSON.stringify(noteState)}`);
  }
  const qaAssetTab = process.env.WORKBENCH_QA_ASSET_TAB;
  if (qaAssetTab) {
    await mainWindow.webContents.executeJavaScript(`(() => {
      const tab = [...document.querySelectorAll('.asset-workspace-tabs button')]
        .find(element => element.textContent.includes(${JSON.stringify(qaAssetTab)}));
      if (!tab) return false;
      tab.click();
      return true;
    })()`, true);
    await new Promise(resolveWait => setTimeout(resolveWait, 1500));
  }
  if (process.env.WORKBENCH_QA_REFRESH_SESSIONS === '1') {
    const sessionRefresh = await mainWindow.webContents.executeJavaScript(`(async () => {
      const originalFetch = window.fetch;
      let requestDuration = null;
      window.fetch = async (...args) => {
        const url = String(args[0] || '');
        if (!url.includes('/api/psychological-chat/session/list')) {
          return originalFetch(...args);
        }
        const startedAt = performance.now();
        try {
          return await originalFetch(...args);
        } finally {
          requestDuration = Math.round(performance.now() - startedAt);
        }
      };
      const button = document.querySelector('.section-heading button[title="刷新"]');
      button?.click();
      await new Promise(resolveWait => setTimeout(resolveWait, 2500));
      window.fetch = originalFetch;
      return {
        clicked: Boolean(button),
        requestDuration,
        syncingVisible: [...document.querySelectorAll('.recent-empty')]
          .some(element => element.textContent.includes('正在同步')),
        recentTasks: document.querySelectorAll('.recent-task').length,
      };
    })()`, true);
    console.log(`[qa] sessionRefresh=${JSON.stringify(sessionRefresh)}`);
  }
  if (process.env.WORKBENCH_QA_PRESET_ROUNDTRIP === '1') {
    const presetRoundtrip = await mainWindow.webContents.executeJavaScript(`(async () => {
      const token = localStorage.getItem('token') || '';
      const headers = { 'Content-Type': 'application/json', token };
      const exported = await fetch('/api/workbench/presets/export', {
        method: 'POST',
        headers,
        body: JSON.stringify({
          app_version: 'qa',
          preferences: {
            default_agent_mode: localStorage.getItem('workbench:defaultAgentMode') || 'plan',
            appearance: {},
            delivery_template: localStorage.getItem('workbench:deliveryTemplate') || 'classic',
          },
        }),
      }).then(response => response.json());
      if (exported.code !== '200') return { exportCode: exported.code, message: exported.msg };
      const preview = await fetch('/api/workbench/presets/preview', {
        method: 'POST',
        headers,
        body: JSON.stringify({ package: exported.data }),
      }).then(response => response.json());
      const imported = await fetch('/api/workbench/presets/import', {
        method: 'POST',
        headers,
        body: JSON.stringify({ package: exported.data, conflict_mode: 'skip' }),
      }).then(response => response.json());
      return {
        exportCode: exported.code,
        previewCode: preview.code,
        importCode: imported.code,
        counts: preview.data?.counts || {},
        result: imported.data ? {
          imported: imported.data.imported,
          replaced: imported.data.replaced,
          skipped: imported.data.skipped,
        } : null,
        containsCredentialFields: /api[_-]?key|authorization|cookie|token/i.test(JSON.stringify(exported.data)),
      };
    })()`, true);
    console.log(`[qa] preset=${JSON.stringify(presetRoundtrip)}`);
  }
  if (process.env.WORKBENCH_QA_OPEN_WEB_BROWSER === '1') {
    await mainWindow.webContents.executeJavaScript(
      "document.querySelector('.web-browser-button')?.click()",
      true,
    );
    await new Promise(resolveWait => setTimeout(resolveWait, 1200));
    const qaBrowserUrl = process.env.WORKBENCH_QA_BROWSER_URL;
    if (qaBrowserUrl) {
      const tab = activeBrowserTab();
      if (tab && !tab.view.webContents.isDestroyed()) {
        await tab.view.webContents.loadURL(normalizeBrowserUrl(qaBrowserUrl));
        await new Promise(resolveWait => setTimeout(resolveWait, 1600));
      }
    }
    if (process.env.WORKBENCH_QA_SAVE_WEB_MATERIAL === '1') {
      await mainWindow.webContents.executeJavaScript(
        "document.querySelector('.web-browser-save-button')?.click()",
        true,
      );
      await new Promise(resolveWait => setTimeout(resolveWait, 1500));
    }
    if (process.env.WORKBENCH_QA_MINIMIZE_BROWSER === '1') {
      await mainWindow.webContents.executeJavaScript(
        "document.querySelector('.web-browser-minimize')?.click()",
        true,
      );
      await new Promise(resolveWait => setTimeout(resolveWait, 500));
    }
    const qaTabAfterSave = process.env.WORKBENCH_QA_ASSET_TAB_AFTER_SAVE;
    if (qaTabAfterSave) {
      await mainWindow.webContents.executeJavaScript(`(() => {
        const tab = [...document.querySelectorAll('.asset-workspace-tabs button')]
          .find(element => element.textContent.includes(${JSON.stringify(qaTabAfterSave)}));
        if (!tab) return false;
        tab.click();
        return true;
      })()`, true);
      await new Promise(resolveWait => setTimeout(resolveWait, 1500));
    }
  }
  if (process.env.WORKBENCH_QA_COLLAPSE_CONTEXT === '1') {
    await mainWindow.webContents.executeJavaScript(
      "document.querySelector('.context-fold-button')?.click()",
      true,
    );
    await new Promise(resolveWait => setTimeout(resolveWait, 500));
  }
  if (process.env.WORKBENCH_QA_OPEN_RESOURCES === '1') {
    await mainWindow.webContents.executeJavaScript(
      "document.querySelectorAll('.context-tabs button')[1]?.click()",
      true,
    );
    await new Promise(resolveWait => setTimeout(resolveWait, 1500));
  }
  if (process.env.WORKBENCH_QA_OPEN_COMPUTER_DIR === '1') {
    await mainWindow.webContents.executeJavaScript(
      "document.querySelector('.resource-row .resource-open')?.click()",
      true,
    );
    await new Promise(resolveWait => setTimeout(resolveWait, 1200));
  }
  const qaArticleSearch = process.env.WORKBENCH_QA_ARTICLE_SEARCH;
  if (qaArticleSearch) {
    await mainWindow.webContents.executeJavaScript(`(() => {
      const input = document.querySelector('.article-search-bar input');
      if (!input) return false;
      input.value = ${JSON.stringify(qaArticleSearch)};
      input.dispatchEvent(new Event('input', { bubbles: true }));
      return true;
    })()`, true);
    await new Promise(resolveWait => setTimeout(resolveWait, 500));
  }
  const qaSubmitPrompt = process.env.WORKBENCH_QA_SUBMIT_PROMPT;
  if (qaSubmitPrompt) {
    await mainWindow.webContents.executeJavaScript(`(() => {
      const input = document.querySelector('.composer textarea');
      if (!input) return false;
      input.value = ${JSON.stringify(qaSubmitPrompt)};
      input.dispatchEvent(new Event('input', { bubbles: true }));
      input.form?.requestSubmit();
      return true;
    })()`, true);
    await new Promise(resolveWait => setTimeout(
      resolveWait,
      Number(process.env.WORKBENCH_QA_SUBMIT_WAIT || 8000),
    ));
  }
  if (process.env.WORKBENCH_QA_OPEN_FIRST_CAPABILITY === '1') {
    await mainWindow.webContents.executeJavaScript(
      "document.querySelector('.capability-card-actions button')?.click()",
      true,
    );
    await new Promise(resolveWait => setTimeout(resolveWait, 500));
  }
  if (process.env.WORKBENCH_QA_OPEN_CAPABILITY_IMPORT === '1') {
    await mainWindow.webContents.executeJavaScript(
      "document.querySelector('.capability-import-button')?.click()",
      true,
    );
    await new Promise(resolveWait => setTimeout(resolveWait, 300));
  }
  if (process.env.WORKBENCH_QA_TOGGLE_FIRST_CAPABILITY === '1') {
    await mainWindow.webContents.executeJavaScript(
      "document.querySelector('.capability-switch input')?.click()",
      true,
    );
    await new Promise(resolveWait => setTimeout(resolveWait, 800));
  }
  const qaFontStep = Number(process.env.WORKBENCH_QA_FONT_STEP || 0);
  const qaFontLabel = qaFontStep >= 0 ? '放大字体' : '缩小字体';
  for (let step = 0; step < Math.abs(qaFontStep); step += 1) {
    await mainWindow.webContents.executeJavaScript(
      `document.querySelector('[aria-label="${qaFontLabel}"]')?.click()`,
      true,
    );
    await new Promise(resolveWait => setTimeout(resolveWait, 250));
  }
  if (process.env.WORKBENCH_QA_OPEN_FIRST_ARTICLE === '1') {
    await mainWindow.webContents.executeJavaScript(
      "document.querySelector('.article-stream-open')?.click()",
      true,
    );
    await new Promise(resolveWait => setTimeout(resolveWait, 2500));
  }
  const qaRecentTaskIndex = Number(process.env.WORKBENCH_QA_RECENT_TASK_INDEX ?? -1);
  if (qaRecentTaskIndex >= 0) {
    await mainWindow.webContents.executeJavaScript(`(() => {
      const tasks = document.querySelectorAll('.recent-task-open');
      tasks[${qaRecentTaskIndex}]?.click();
      return tasks.length;
    })()`, true);
    await new Promise(resolveWait => setTimeout(resolveWait, 2500));
  }
  if (process.env.WORKBENCH_QA_SCROLL_TASK_TOP === '1') {
    await mainWindow.webContents.executeJavaScript(
      "(() => { const feed = document.querySelector('.task-feed'); if (feed) feed.scrollTop = 0; return !!feed; })()",
      true,
    );
    await new Promise(resolveWait => setTimeout(resolveWait, 500));
  }
  const qaArticleId = process.env.WORKBENCH_QA_ARTICLE_ID;
  if (qaArticleId) {
    const articleUrl = `${localServer.url}/blog/${encodeURIComponent(qaArticleId)}`;
    await mainWindow.webContents.executeJavaScript(`(() => {
      const frame = document.querySelector('.blog-frame');
      if (!frame) return false;
      frame.src = ${JSON.stringify(articleUrl)};
      return true;
    })()`, true);
    await new Promise(resolveWait => setTimeout(resolveWait, 2500));
  }
  if (process.env.WORKBENCH_QA_COLLAPSE_NAV === '1') {
    await mainWindow.webContents.executeJavaScript(
      "document.querySelector('.sidebar-collapse-button')?.click()",
      true,
    );
    await new Promise(resolveWait => setTimeout(resolveWait, 350));
  }
  if (process.env.WORKBENCH_QA_MINIMIZE_SECTION === '1') {
    await mainWindow.webContents.executeJavaScript(
      "document.querySelector('.workspace-window-minimize')?.click()",
      true,
    );
    await new Promise(resolveWait => setTimeout(resolveWait, 350));
  }
  if (process.env.WORKBENCH_QA_RESTORE_MINIMIZED === '1') {
    await mainWindow.webContents.executeJavaScript(
      "document.querySelector('.taskbar-section-window .taskbar-window-main')?.click()",
      true,
    );
    await new Promise(resolveWait => setTimeout(resolveWait, 350));
  }
  const pageState = await mainWindow.webContents.executeJavaScript(`({
    title: document.title,
    text: document.body.innerText.slice(0, 300),
    windowControls: document.querySelectorAll('.window-controls button').length,
    windowMaximized: document.querySelector('.window-controls button.active') !== null,
    topbarRect: (() => {
      const topbar = document.querySelector('.workbench-topbar');
      if (!topbar) return null;
      const rect = topbar.getBoundingClientRect();
      return { x: rect.x, y: rect.y, width: rect.width, height: rect.height };
    })(),
    workbench: !!document.querySelector('.workbench'),
    bodyStyle: (() => {
      const s = getComputedStyle(document.body);
      return { display: s.display, visibility: s.visibility, opacity: s.opacity, inline: document.body.getAttribute('style') };
    })(),
    bodyStart: document.body.outerHTML.slice(0, 1200),
    bodyDisplayRules: (() => {
      const matches = [];
      const visit = rules => {
        for (const rule of rules || []) {
          if (rule.cssRules) visit(rule.cssRules);
          if (rule.selectorText && rule.style?.display === 'none') {
            try { if (document.body.matches(rule.selectorText)) matches.push(rule.selectorText); } catch {}
          }
        }
      };
      for (const sheet of document.styleSheets) {
        try { visit(sheet.cssRules); } catch {}
      }
      return matches;
    })(),
    workbenchText: document.querySelector('.workbench')?.innerText.slice(0, 300) || '',
    workbenchRect: (() => {
      const el = document.querySelector('.workbench');
      if (!el) return null;
      const r = el.getBoundingClientRect();
      const s = getComputedStyle(el);
      return { x: r.x, y: r.y, width: r.width, height: r.height, display: s.display, opacity: s.opacity, visibility: s.visibility };
    })(),
    layoutRect: (() => {
      const el = document.querySelector('.workbench-layout');
      if (!el) return null;
      const r = el.getBoundingClientRect();
      return { width: r.width, height: r.height };
    })(),
    quickColumns: (() => {
      const quickGrid = document.querySelector('.quick-grid');
      return quickGrid ? getComputedStyle(quickGrid).gridTemplateColumns : '';
    })(),
    ancestors: (() => {
      let el = document.querySelector('.workbench');
      const out = [];
      while (el && out.length < 6) {
        const r = el.getBoundingClientRect();
        const s = getComputedStyle(el);
        out.push({ tag: el.tagName, cls: el.className, width: r.width, height: r.height, display: s.display, position: s.position });
        el = el.parentElement;
      }
      return out;
    })(),
    blog: !!document.querySelector('.blog-window'),
    topbarRegion: getComputedStyle(document.querySelector('.workbench-topbar')).getPropertyValue('-webkit-app-region'),
    blogTitle: document.querySelector('.blog-frame')?.contentDocument?.title || '',
    blogPath: document.querySelector('.blog-frame')?.contentWindow?.location?.pathname || '',
    blogArticleHeading:
      document.querySelector('.blog-frame')?.contentDocument?.querySelector('.article-hero h1')?.textContent?.trim() || '',
    blogNotFound:
      (document.querySelector('.blog-frame')?.contentDocument?.body?.innerText || '').includes('文章不存在'),
    activeSection: document.querySelector('.nav-item.active')?.textContent?.trim() || '',
    taskbarHasProgress: Boolean(document.querySelector('.taskbar-task-progress')),
    taskbarSectionCount: document.querySelectorAll('.taskbar-section-window').length,
    taskbarSections: [...document.querySelectorAll('.taskbar-section-window')]
      .map(element => element.textContent.trim()),
    workspaceDesktopVisible: Boolean(document.querySelector('.workspace-desktop-view')),
    assetCards: document.querySelectorAll('.asset-card').length,
    capabilityCards: document.querySelectorAll('.capability-card').length,
    assetWorkspaceTabs: [...document.querySelectorAll('.asset-workspace-tabs button')].map(button => ({
      label: button.textContent.trim(),
      active: button.classList.contains('active'),
    })),
    materialCards: document.querySelectorAll('.material-card').length,
    noteCards: document.querySelectorAll('.note-list-card').length,
    noteEditorVisible: Boolean(document.querySelector('.note-editor')),
    noteSections: document.querySelectorAll('.note-section').length,
    noteBlocks: document.querySelectorAll('.note-block').length,
    noteFolders: document.querySelectorAll('.note-folder-row').length,
    noteAgentPanel: Boolean(document.querySelector('.note-agent-popover')),
    templateCards: document.querySelectorAll('.template-card').length,
    presetCards: document.querySelectorAll('.preset-card').length,
    capabilityDetailOpen: !!document.querySelector('.capability-detail-panel'),
    capabilityImportOpen: !!document.querySelector('.capability-import-panel'),
    capabilityEnabled: [...document.querySelectorAll('.capability-switch input')].slice(0, 4).map(input => input.checked),
    capabilityDisabledCards: document.querySelectorAll('.capability-card.disabled').length,
    recentTaskCount: document.querySelectorAll('.recent-task').length,
    recentDeleteButtons: document.querySelectorAll('.recent-task-delete').length,
    assetNotice: document.querySelector('.assets-view .workspace-notice')?.textContent?.trim() || '',
    settingsVisible: !!document.querySelector('.settings-view'),
    avatarSettingsVisible: !!document.querySelector('.avatar-settings-card'),
    articleRows: document.querySelectorAll('.article-stream-item').length,
    articleSearchValue: document.querySelector('.article-search-bar input')?.value || '',
    articleCoverSrc: document.querySelector('.article-thumb img')?.getAttribute('src') || '',
    articleTotalLabel: document.querySelector('.article-feed-summary')?.textContent?.trim() || '',
    articleError: document.querySelector('.article-feed-view .workspace-notice.error')?.textContent?.trim() || '',
    analysisCards: document.querySelectorAll('.thinking-panel').length,
    thinkingText: [...document.querySelectorAll('.thinking-panel')]
      .map(element => element.textContent.trim())
      .join(' | ')
      .slice(0, 4000),
    assistantText: [...document.querySelectorAll('.event-assistant')]
      .map(element => element.textContent.trim())
      .join(' | ')
      .slice(0, 4000),
    legacyThinkingCards: document.querySelectorAll('article.task-event.event-thinking').length,
    toolCards: document.querySelectorAll('.event-tool').length,
    contextSourcesVisible: !!document.querySelector('.context-collapsible'),
    contextFoldLabel: document.querySelector('.context-fold-button')?.textContent?.trim() || '',
    resourceExplorerVisible: !!document.querySelector('.resource-explorer'),
    resourceRows: document.querySelectorAll('.resource-row').length,
    resourceScopes: [...document.querySelectorAll('.resource-scopes button')].map(button => button.textContent.trim()),
    resourceError: document.querySelector('.resource-error')?.textContent?.trim() || '',
    computerLocation: document.querySelector('.resource-location strong')?.textContent?.trim() || '',
    agentFileGrants: document.querySelectorAll('.agent-grants button').length,
    textZoomLabel: document.querySelector('.font-zoom span')?.textContent?.trim() || '',
    fontScale: getComputedStyle(document.querySelector('.workbench')).getPropertyValue('--wb-font-scale').trim(),
    contextVisible: (() => {
      const context = document.querySelector('.workbench-context');
      if (!context) return false;
      const rect = context.getBoundingClientRect();
      return rect.right > 0 && rect.left < window.innerWidth && rect.width > 0;
    })(),
    taskScroll: (() => {
      const feed = document.querySelector('.task-feed');
      const workspace = document.querySelector('.task-workspace');
      const main = document.querySelector('.main-scroll');
      const metrics = element => element ? {
        clientHeight: element.clientHeight,
        scrollHeight: element.scrollHeight,
        scrollTop: element.scrollTop,
        overflowY: getComputedStyle(element).overflowY
      } : null;
      return { feed: metrics(feed), workspace: metrics(workspace), main: metrics(main) };
    })(),
    userBubbles: [...document.querySelectorAll('.event-user p')].slice(0, 8).map(element => ({
      length: element.textContent.length,
      width: element.getBoundingClientRect().width,
      height: element.getBoundingClientRect().height,
      scrollWidth: element.scrollWidth,
      whiteSpace: getComputedStyle(element).whiteSpace,
      textWrap: getComputedStyle(element).textWrap
    }))
  })`, true);
  console.log(`[qa] page=${JSON.stringify(pageState)}`);
  console.log(`[qa] zoomFactor=${mainWindow.webContents.getZoomFactor()}`);
  const image = await mainWindow.webContents.capturePage();
  mkdirSync(dirname(target), { recursive: true });
  writeFileSync(target, image.toPNG());
  if (process.env.WORKBENCH_QA_NOTE_CREATE === '1') {
    await mainWindow.webContents.executeJavaScript(`(async () => {
      const token = localStorage.getItem('token') || '';
      const headers = { token };
      const page = await fetch('/api/notes?query=' + encodeURIComponent('QA 笔记模块验证'), {
        headers,
      }).then(response => response.json());
      for (const item of page.data?.items || []) {
        if (item.title === 'QA 笔记模块验证') {
          await fetch('/api/notes/' + encodeURIComponent(item.id), {
            method: 'DELETE',
            headers,
          });
        }
      }
      const folders = await fetch('/api/notes/folders', { headers }).then(response => response.json());
      for (const folder of folders.data?.folders || []) {
        if (folder.name === 'QA 文件夹') {
          await fetch('/api/notes/folders/' + folder.id, {
            method: 'DELETE',
            headers,
          });
        }
      }
      return true;
    })()`, true);
  }
  if (process.env.WORKBENCH_QA_CLEANUP_FIRST_MATERIAL === '1') {
    await mainWindow.webContents.executeJavaScript(`(() => {
      window.confirm = () => true;
      document.querySelector('.material-card footer button.danger')?.click();
      return true;
    })()`, true);
    await new Promise(resolveWait => setTimeout(resolveWait, 700));
  }
  if (process.env.WORKBENCH_QA_EXIT === '1') app.quit();
}

function registerIpc() {
  ipcMain.handle('desktop:info', () => ({
    appVersion: app.getVersion(),
    electron: process.versions.electron,
    chrome: process.versions.chrome,
    node: process.versions.node,
    backendPort,
  }));
  ipcMain.handle('window:minimize', () => {
    mainWindow?.minimize();
    return true;
  });
  ipcMain.handle('window:toggle-maximize', () => {
    if (!mainWindow) return false;
    if (mainWindow.isFullScreen()) mainWindow.setFullScreen(false);
    else if (mainWindow.isMaximized()) mainWindow.unmaximize();
    else mainWindow.maximize();
    return mainWindow.isMaximized();
  });
  ipcMain.handle('window:close', () => {
    mainWindow?.close();
    return true;
  });
  ipcMain.handle('renderer:focus', () => {
    focusMainRenderer();
    return true;
  });
  ipcMain.handle('window:is-maximized', () => ({
    maximized: Boolean(mainWindow?.isMaximized()),
    fullscreen: Boolean(mainWindow?.isFullScreen()),
  }));
  ipcMain.handle('workspace:get', () => workspaceRoot);
  ipcMain.handle('workspace:choose', () => chooseWorkspace());
  ipcMain.handle('workspace:list', (_event, relativePath = '') => listDirectory(String(relativePath)));
  ipcMain.handle('workspace:read-text', (_event, relativePath) => {
    const target = safeWorkspacePath(String(relativePath));
    const maxBytes = 2 * 1024 * 1024;
    if (statSync(target).size > maxBytes) throw new Error('文本文件不能超过 2 MB');
    return readFileSync(target, 'utf8');
  });
  ipcMain.handle('workspace:open', () => shell.openPath(workspaceRoot));
  ipcMain.handle('workspace:reveal', () => shell.showItemInFolder(workspaceRoot));
  ipcMain.handle('workspace:open-file', (_event, relativePath) => {
    const target = safeWorkspacePath(String(relativePath));
    if (!existsSync(target)) throw new Error('文件不存在');
    return shell.openPath(target);
  });
  ipcMain.handle('workspace:reveal-file', (_event, relativePath) => {
    const target = safeWorkspacePath(String(relativePath));
    if (!existsSync(target)) throw new Error('文件不存在');
    shell.showItemInFolder(target);
    return true;
  });
  ipcMain.handle('filesystem:roots', () => getFileSystemRoots());
  ipcMain.handle('filesystem:choose-directory', async () => {
    const result = await dialog.showOpenDialog(mainWindow, {
      title: '选择要浏览的文件夹',
      defaultPath: app.getPath('home'),
      properties: ['openDirectory'],
    });
    return result.canceled ? null : result.filePaths[0] || null;
  });
  ipcMain.handle('filesystem:list', (_event, absolutePath) => listComputerDirectory(String(absolutePath)));
  ipcMain.handle('filesystem:open', async (_event, absolutePath) => {
    const target = resolve(String(absolutePath));
    if (!existsSync(target)) throw new Error('文件或文件夹不存在');
    return shell.openPath(target);
  });
  ipcMain.handle('filesystem:reveal', (_event, absolutePath) => {
    const target = resolve(String(absolutePath));
    if (!existsSync(target)) throw new Error('文件或文件夹不存在');
    shell.showItemInFolder(target);
    return true;
  });
  ipcMain.handle('browser:open', (_event, url, bounds) => showEmbeddedBrowser(url, bounds));
  ipcMain.handle('browser:new-tab', (_event, url, bounds) => newEmbeddedBrowserTab(url, bounds));
  ipcMain.handle('browser:activate', (_event, tabId, bounds) => activateEmbeddedBrowserTab(tabId, bounds));
  ipcMain.handle('browser:close-tab', (_event, tabId) => closeEmbeddedBrowserTab(tabId));
  ipcMain.handle('browser:show', (_event, bounds) => showEmbeddedBrowserView(bounds));
  ipcMain.handle('browser:hide', () => hideEmbeddedBrowser());
  ipcMain.handle('browser:set-bounds', (_event, bounds) => {
    const tab = activeBrowserTab();
    if (!tab || !embeddedBrowserAttached) return false;
    embeddedBrowserBounds = sanitizeBrowserBounds(bounds);
    tab.view.setBounds(embeddedBrowserBounds);
    return true;
  });
  ipcMain.handle('browser:close', () => hideEmbeddedBrowser());
  ipcMain.handle('browser:navigate', async (_event, url) => {
    const tab = activeBrowserTab();
    if (!tab) throw new Error('网页标签不存在');
    await tab.view.webContents.loadURL(normalizeBrowserUrl(url));
    return browserViewState();
  });
  ipcMain.handle('browser:back', () => {
    const tab = activeBrowserTab();
    if (!tab) return false;
    const history = tab.view.webContents.navigationHistory;
    if (history?.canGoBack?.()) history.goBack();
    else tab.view.webContents.goBack?.();
    return true;
  });
  ipcMain.handle('browser:forward', () => {
    const tab = activeBrowserTab();
    if (!tab) return false;
    const history = tab.view.webContents.navigationHistory;
    if (history?.canGoForward?.()) history.goForward();
    else tab.view.webContents.goForward?.();
    return true;
  });
  ipcMain.handle('browser:reload', () => {
    activeBrowserTab()?.view.webContents.reload();
    return true;
  });
  ipcMain.handle('browser:stop', () => {
    activeBrowserTab()?.view.webContents.stop();
    return true;
  });
  ipcMain.handle('browser:state', () => browserViewState());
  ipcMain.handle('browser:capture-context', async () => {
    const tab = activeBrowserTab();
    if (!tab || tab.view.webContents.isDestroyed()) {
      throw new Error('内嵌网页尚未打开');
    }
    const currentUrl = tab.view.webContents.getURL();
    if (!/^https?:\/\//i.test(currentUrl)) throw new Error('当前页面不是网页');
    return tab.view.webContents.executeJavaScript(BROWSER_CAPTURE_SCRIPT, true);
  });
}

const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (mainWindow) {
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.focus();
    }
  });

  app.whenReady().then(async () => {
    app.setAppUserModelId('me.ray.workbench');
    ensureWorkspace();
    registerIpc();
    try {
      await createWindow();
    } catch (error) {
      dialog.showErrorBox('工作台启动失败', error instanceof Error ? error.message : String(error));
      app.quit();
    }
  });
}

app.on('before-quit', () => {
  isQuitting = true;
  backendProcess?.kill();
});

app.on('window-all-closed', () => app.quit());
