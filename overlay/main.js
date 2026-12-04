// WhispHand Electron shell (plain JavaScript). Window management only: no business logic lives here.
// Ghost: 140 px (120-160), frameless, transparent, always on top, click-through and non-focusable in EVERY state,
// centred on the monitor that contains the cursor, shown only while Whisp is not idle.
// Card: 520x560 interactive window, shown only while a confirmation is pending (state "confirming").
'use strict';
const { app, BrowserWindow, ipcMain, screen, globalShortcut, session } = require('electron');

const BASE = process.env.WHISPHAND_BASE_URL || 'http://127.0.0.1:8000';
let launchToken = process.env.WHISPHAND_LAUNCH_TOKEN || '';
const size = Math.min(160, Math.max(120, parseInt(process.env.GHOST_SIZE_PX || '140', 10) || 140));
const origin = new URL(BASE).origin;
let ghost = null;
let card = null;

function activeWorkArea() {
  const pt = screen.getCursorScreenPoint();
  return screen.getDisplayNearestPoint(pt).workArea;
}

function centre(win, w, h) {
  const a = activeWorkArea();
  win.setBounds({ x: Math.round(a.x + (a.width - w) / 2), y: Math.round(a.y + (a.height - h) / 2), width: w, height: h });
}

function harden(win) {
  const wc = win.webContents;
  wc.on('will-navigate', (e, url) => { if (new URL(url).origin !== origin) e.preventDefault(); });
  wc.on('will-redirect', (e, url) => { if (new URL(url).origin !== origin) e.preventDefault(); });
  wc.setWindowOpenHandler(() => ({ action: 'deny' }));
}

function makeWindows() {
  const common = {
    frame: false, transparent: true, alwaysOnTop: true, skipTaskbar: true, hasShadow: false, resizable: false,
    show: false, backgroundColor: '#00000000',
    webPreferences: { contextIsolation: true, nodeIntegration: false, sandbox: true, preload: __dirname + '/preload.js', webviewTag: false },
  };
  ghost = new BrowserWindow({ ...common, width: size, height: size, focusable: false });
  ghost.setAlwaysOnTop(true, 'screen-saver');
  ghost.setIgnoreMouseEvents(true, { forward: true });
  harden(ghost);
  ghost.loadURL(`${BASE}/overlay/ghost.html?size=${size}`);

  card = new BrowserWindow({ ...common, width: 520, height: 560, focusable: true, transparent: false, backgroundColor: '#0e0c1a' });
  card.setAlwaysOnTop(true, 'floating');
  harden(card);
  card.loadURL(`${BASE}/overlay/card.html`);
  card.on('close', (e) => { e.preventDefault(); card.hide(); });
}

function sender(e) {
  if (ghost && e.sender === ghost.webContents) return 'ghost';
  if (card && e.sender === card.webContents) return 'card';
  return null;
}

ipcMain.on('ghost-visible', (e, visible) => {
  if (sender(e) !== 'ghost' || !ghost) return;
  if (visible === true) {
    if (!ghost.isVisible()) centre(ghost, size, size);
    ghost.setIgnoreMouseEvents(true, { forward: true });
    ghost.showInactive();
  } else if (visible === false) {
    ghost.hide();
  }
});

ipcMain.on('card-visible', (e, visible) => {
  if (sender(e) !== 'ghost' || !card) return;   // only the ghost (the state owner's renderer) opens the card
  if (visible === true) { centre(card, 520, 560); card.show(); card.focus(); }
  else if (visible === false) card.hide();
});

ipcMain.handle('launch-token', (e) => {
  if (sender(e) !== 'ghost') return null;
  const t = launchToken; launchToken = ''; return t || null;  // one-time
});

app.whenReady().then(() => {
  session.defaultSession.setPermissionRequestHandler((_wc, _perm, cb) => cb(false));
  session.defaultSession.setPermissionCheckHandler(() => false);
  makeWindows();
  for (const [name, win] of [['ghost', ghost], ['card', card]]) {
    win.webContents.on('did-fail-load', (_e, code, desc) => console.error(`[whisphand overlay] ${name} window failed to load: ${desc} (${code})`));
    win.webContents.on('render-process-gone', (_e, d) => console.error(`[whisphand overlay] ${name} renderer exited: ${d.reason}`));
  }
  const ok = globalShortcut.register('Control+Alt+X', () => {
    if (ghost) ghost.webContents.executeJavaScript("window.dispatchEvent(new Event('whisphand:estop'))");
  });
  // A failed registration (another program, or a leftover overlay, owns the shortcut) must not be silent:
  // the emergency stop would then only be available from the dashboard button and by voice.
  if (ok) console.log('[whisphand overlay] emergency-stop hotkey Ctrl+Alt+X registered');
  else console.error('[whisphand overlay] WARNING: Ctrl+Alt+X could not be registered (in use by another program). ' +
                     'Use the dashboard Emergency Stop button or say "emergency stop".');
});

app.on('will-quit', () => globalShortcut.unregisterAll());
app.on('window-all-closed', () => app.quit());
