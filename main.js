// Electron 主进程：拉起 Python 后端 + 原生窗口 + 选文件夹对话框
const { app, BrowserWindow, ipcMain, dialog, shell } = require('electron');
const { spawn } = require('child_process');
const path = require('path');
const fs = require('fs');
const net = require('net');

// 开发环境 ROOT 就是项目目录；打包后 Python 源码在 resources/app 下
const ROOT = app.isPackaged ? path.join(process.resourcesPath, 'app') : __dirname;
const PORT = process.env.GOVDOC_PORT || '8731';
const HEALTH = `http://127.0.0.1:${PORT}/api/health`;
const APP_URL = `http://127.0.0.1:${PORT}/`;

function findPython() {
  // 候选顺序：内置 pythonw（无黑框）> 内置 python > 系统 python > py 启动器
  // 同一环境里 pythonw.exe 与 python.exe 等价，但前者不弹控制台窗口
  const builtin = 'C:\\Users\\hw\\.workbuddy\\binaries\\python\\envs\\default\\Scripts';
  const candidates = [
    builtin + '\\pythonw.exe',
    builtin + '\\python.exe',
    'python',
    'py',
  ];
  for (const c of candidates) {
    if (c.includes('\\') && !fs.existsSync(c)) continue;
    try {
      const r = require('child_process').spawnSync(c, ['-c', 'import pymupdf'], { stdio: 'ignore', windowsHide: true });
      if (r.status === 0) return c;
    } catch (e) { /* 试下一个 */ }
  }
  return process.platform === 'win32' ? 'python' : 'python3';
}

let backend = null;
let win = null;
const LOG = path.join(ROOT, '_main.log');
function mlog(msg) {
  try { fs.appendFileSync(LOG, new Date().toISOString() + ' ' + msg + '\n'); } catch (e) {}
}
mlog('=== 主进程启动 isPackaged=' + app.isPackaged + ' ROOT=' + ROOT + ' ===');

// 用 TCP 连接判断后端，绕过任何 HTTP 代理干扰（系统代理可能指向失效端口）
function healthOK() {
  return new Promise((resolve) => {
    const socket = net.connect({ host: '127.0.0.1', port: Number(PORT) });
    let done = false;
    const finish = (v) => { if (!done) { done = true; socket.destroy(); resolve(v); } };
    socket.setTimeout(1200);
    socket.on('connect', () => finish(true));
    socket.on('error', () => finish(false));
    socket.on('timeout', () => finish(false));
  });
}

async function ensureBackend() {
  if (await healthOK()) return true;
  const py = findPython();
  try {
    // 打包后把数据写到用户目录，避免安装目录只读导致写库失败
    const dataDir = app.isPackaged
      ? path.join(app.getPath('appData'), 'GovDocAssistant')
      : path.join(ROOT, 'data');
    const env = Object.assign({}, process.env, { GOVDOC_DATA_DIR: dataDir });
    backend = spawn(py, [path.join(ROOT, 'app.py')], {
      cwd: ROOT,
      detached: true,
      stdio: 'ignore',
      windowsHide: true,
      env: env,
    });
  } catch (e) {
    console.error('启动后端失败:', e);
    return false;
  }
  for (let i = 0; i < 40; i++) {
    if (await healthOK()) return true;
    await new Promise((r) => setTimeout(r, 500));
  }
  return false;
}

function createWindow() {
  win = new BrowserWindow({
    width: 1400,
    height: 900,
    minWidth: 1000,
    minHeight: 640,
    title: '公文管理助手',
    backgroundColor: '#0d2137',
    icon: path.join(__dirname, 'static', 'icon.ico'),
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });
  win.setMenuBarVisibility(false);
  // 本地页面不走系统代理（系统代理可能失效导致 127.0.0.1 打不开）
  win.webContents.session.setProxy({ proxyRules: 'direct://' });
  win.loadURL(APP_URL);
  win.webContents.setWindowOpenHandler(({ url }) => {
    shell.openExternal(url);
    return { action: 'deny' };
  });
}

// 单实例：重复双击不新开进程（必须在 whenReady 之前）
const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (win) {
      if (win.isMinimized()) win.restore();
      win.focus();
    }
  });

  // IPC 注册放进 whenReady，确保 ipcMain 已初始化
  app.whenReady().then(async () => {
    mlog('whenReady 完成');
    ipcMain.handle('pick-folder', async () => {
      const result = await dialog.showOpenDialog(win, {
        properties: ['openDirectory'],
        title: '选择存放公文的文件夹',
      });
      return result.canceled ? null : result.filePaths[0];
    });
    ipcMain.handle('open-path', async (_event, target) => {
      if (!target || typeof target !== 'string') return false;
      await shell.openPath(target);
      return true;
    });

    const ok = await ensureBackend();
    mlog('ensureBackend=' + ok);
    if (!ok) {
      dialog.showErrorBox('启动失败', '无法启动后台服务。请确认 Python 与 pymupdf 可用。');
      app.quit();
      return;
    }
    createWindow();
    mlog('窗口已创建');
    app.on('activate', () => {
      if (BrowserWindow.getAllWindows().length === 0) createWindow();
    });
  });

  app.on('window-all-closed', () => {
    app.quit();
  });
}
