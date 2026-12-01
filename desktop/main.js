// Chief of Staff desktop shell.
//
// Starts the bundled Python engine (it listens on 127.0.0.1 only), then shows its interface in a native
// window. The window may only show pages from that local engine; every other link opens in your normal
// browser (that is also where vendor sign-ins happen). Quitting the app stops the engine.
"use strict";

const { app, BrowserWindow, Menu, dialog, nativeTheme, session, shell } = require("electron");
const { spawn } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");

const isMac = process.platform === "darwin";
const START_TIMEOUT_MS = 90_000;

let engine = null;          // child process, when we started it
let engineLog = [];         // last lines it printed, for the error dialog
let origin = "";            // http://127.0.0.1:<port>
let loginUrl = "";          // one-time link that sets the session cookie
let homeDir = "";           // the user's files folder
let win = null;
let quitting = false;

// ------------------------------------------------------------------ one copy at a time
if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", () => {
    if (!win) return createWindow();
    if (win.isMinimized()) win.restore();
    win.show();
    win.focus();
  });
}

// ------------------------------------------------------------------ the engine
function engineCommand() {
  if (app.isPackaged) {
    const exe = path.join(process.resourcesPath, "engine", process.platform === "win32" ? "cos-engine.exe" : "cos-engine");
    return { cmd: exe, args: [] };
  }
  // Development: COS_ENGINE overrides; otherwise the repository's virtual environment.
  if (process.env.COS_ENGINE) return { cmd: process.env.COS_ENGINE, args: [] };
  const repo = path.resolve(__dirname, "..");
  const py = process.platform === "win32" ? path.join(repo, ".venv", "Scripts", "python.exe") : path.join(repo, ".venv", "bin", "python");
  return { cmd: fs.existsSync(py) ? py : "python3", args: ["-m", "chief_of_staff.desktop"] };
}

function startEngine() {
  return new Promise((resolve, reject) => {
    const { cmd, args } = engineCommand();
    const child = spawn(cmd, [...args, "--no-window", "--no-browser", "--exit-with-stdin"], {
      stdio: ["pipe", "pipe", "pipe"],
      windowsHide: true,
      env: { ...process.env, PYTHONUNBUFFERED: "1", PYTHONIOENCODING: "utf-8" },
    });
    let buffer = "";
    let settled = false;
    const timer = setTimeout(() => finish(new Error("The engine did not start in time.")), START_TIMEOUT_MS);

    function finish(err, value) {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      err ? reject(err) : resolve(value);
    }
    function onData(chunk) {
      buffer += chunk.toString("utf8");
      let i;
      while ((i = buffer.indexOf("\n")) >= 0) {
        const line = buffer.slice(0, i).replace(/\r$/, "");
        buffer = buffer.slice(i + 1);
        engineLog.push(line);
        engineLog = engineLog.slice(-40);
        const files = line.match(/Files: (.+)$/);
        if (files) homeDir = files[1].trim();
        const open = line.match(/^Open: (http:\/\/127\.0\.0\.1:\d+\/login\?token=\S+)$/);
        if (open) finish(null, open[1]);
      }
    }
    child.stdout.on("data", onData);
    child.stderr.on("data", onData);
    child.on("error", (e) => finish(new Error(`Could not start the engine: ${e.message}`)));
    child.on("exit", (code) => {
      if (engine === child) engine = null;
      // Exit code 0 before "Open:" never happens; after it, 0 means "another copy is already running", which is fine.
      if (!settled) finish(new Error(`The engine stopped while starting (exit code ${code}).`));
      else if (!quitting && code !== 0 && win) {
        dialog.showErrorBox("Chief of Staff stopped", `The engine stopped unexpectedly (exit code ${code}).\n\n${engineLog.slice(-12).join("\n")}`);
      }
    });
    engine = child;
  });
}

function stopEngine() {
  const child = engine;
  if (!child) return;
  engine = null;
  try { child.stdin.end(); } catch { /* already gone */ }   // the engine stops itself when stdin closes
  setTimeout(() => { try { child.kill(); } catch { /* already gone */ } }, 3000).unref();
}

// ------------------------------------------------------------------ window
function sameOrigin(url) {
  try {
    return !!origin && new URL(url).origin === origin;
  } catch {
    return false;
  }
}

function openOutside(url) {
  if (/^https?:\/\//i.test(url) || /^mailto:/i.test(url)) shell.openExternal(url);
}

function createWindow() {
  win = new BrowserWindow({
    width: 1280,
    height: 840,
    minWidth: 900,
    minHeight: 600,
    show: false,
    title: "Chief of Staff",
    backgroundColor: nativeTheme.shouldUseDarkColors ? "#111113" : "#fbfbfa",
    titleBarStyle: isMac ? "hiddenInset" : "default",
    trafficLightPosition: { x: 14, y: 14 },
    autoHideMenuBar: !isMac,
    webPreferences: {
      contextIsolation: true,
      sandbox: true,
      nodeIntegration: false,
      webSecurity: true,
      spellcheck: true,
      devTools: !app.isPackaged,
    },
  });
  win.once("ready-to-show", () => win.show());
  win.on("closed", () => { win = null; });

  const wc = win.webContents;
  // Only the local engine's pages may load here. Everything else goes to the user's browser.
  wc.on("will-navigate", (event, url) => {
    if (url.startsWith("file:") && !origin) return;
    if (!sameOrigin(url)) {
      event.preventDefault();
      openOutside(url);
    }
  });
  wc.on("will-redirect", (event, url) => {
    if (origin && !sameOrigin(url)) {
      event.preventDefault();
      openOutside(url);
    }
  });
  wc.setWindowOpenHandler(({ url }) => {
    if (sameOrigin(url)) {
      wc.loadURL(url);           // e.g. the classic pages: same engine, same window
    } else {
      openOutside(url);          // e.g. "Continue to sign in" for a connected app
    }
    return { action: "deny" };
  });

  if (loginUrl) {
    win.loadURL(loginUrl);
  } else {
    win.loadFile(path.join(__dirname, "loading.html"));
  }
  return win;
}

function goTo(hash) {
  if (!win || !origin) return;
  const url = wcUrl();
  if (url.startsWith(`${origin}/app/`)) {
    win.webContents.executeJavaScript(`location.hash = ${JSON.stringify(hash)}`).catch(() => {});
  } else {
    win.loadURL(`${origin}/app/${hash}`);
  }
  win.show();
}
const wcUrl = () => (win ? win.webContents.getURL() : "");

// ------------------------------------------------------------------ menu
function buildMenu() {
  const cmd = isMac ? "Cmd" : "Ctrl";
  const template = [
    ...(isMac ? [{
      label: app.name,
      submenu: [
        { role: "about" },
        { type: "separator" },
        { label: "Settings…", accelerator: "Cmd+,", click: () => goTo("#/settings") },
        { type: "separator" },
        { role: "services" },
        { type: "separator" },
        { role: "hide" }, { role: "hideOthers" }, { role: "unhide" },
        { type: "separator" },
        { role: "quit" },
      ],
    }] : []),
    {
      label: "File",
      submenu: [
        { label: "Show My Files", accelerator: `${cmd}+Shift+F`, click: () => homeDir && shell.openPath(homeDir) },
        { label: "Open in Browser", click: () => loginUrl && shell.openExternal(loginUrl) },
        ...(isMac ? [] : [{ type: "separator" }, { label: "Settings", accelerator: "Ctrl+,", click: () => goTo("#/settings") }]),
        { type: "separator" },
        isMac ? { role: "close" } : { role: "quit" },
      ],
    },
    { role: "editMenu" },
    {
      label: "Go",
      submenu: [
        { label: "Today", accelerator: `${cmd}+1`, click: () => goTo("#/today") },
        { label: "Approvals", accelerator: `${cmd}+2`, click: () => goTo("#/approvals") },
        { label: "To File", accelerator: `${cmd}+3`, click: () => goTo("#/approvals/filing") },
        { label: "Settings", accelerator: `${cmd}+4`, click: () => goTo("#/settings") },
      ],
    },
    {
      label: "View",
      submenu: [
        { role: "reload" },
        ...(app.isPackaged ? [] : [{ role: "toggleDevTools" }]),
        { type: "separator" },
        { role: "resetZoom" }, { role: "zoomIn" }, { role: "zoomOut" },
        { type: "separator" },
        { role: "togglefullscreen" },
      ],
    },
    { role: "windowMenu" },
  ];
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

// ------------------------------------------------------------------ lifecycle
app.setName("Chief of Staff");
app.setAboutPanelOptions({ applicationName: "Chief of Staff", applicationVersion: app.getVersion(), copyright: "Runs entirely on this computer." });

app.whenReady().then(async () => {
  // The interface never needs the camera, microphone, location or notifications.
  session.defaultSession.setPermissionRequestHandler((_wc, _perm, cb) => cb(false));
  buildMenu();
  createWindow();
  try {
    loginUrl = await startEngine();
    origin = new URL(loginUrl).origin;
    if (win) win.loadURL(loginUrl);
  } catch (e) {
    const detail = engineLog.slice(-12).join("\n");
    await dialog.showMessageBox({
      type: "error",
      message: "Chief of Staff could not start",
      detail: `${e.message}\n\n${detail}`.trim(),
      buttons: ["Quit"],
    });
    quitting = true;
    app.quit();
  }
});

app.on("activate", () => {
  if (!win) createWindow();
});

app.on("window-all-closed", () => {
  // On a Mac the app stays in the Dock (and keeps checking for new mail) until you quit it.
  if (!isMac) app.quit();
});

app.on("before-quit", () => {
  quitting = true;
  stopEngine();
});
