// Development only: screenshots of the interface for design review.
// Usage: npx electron scripts/capture.js <login-url> <out-dir> [theme] [WxH] hash1 hash2 ...
"use strict";
const { app, BrowserWindow } = require("electron");
const fs = require("node:fs");
const path = require("node:path");
const [loginUrl, outDir, theme = "light", size = "1360x880", ...hashes] = process.argv.slice(2).filter((a) => !a.startsWith("--"));
const [w, h] = size.split("x").map(Number);
app.disableHardwareAcceleration();
app.whenReady().then(async () => {
  const win = new BrowserWindow({ width: w, height: h, show: false, webPreferences: { offscreen: true } });
  win.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  fs.mkdirSync(outDir, { recursive: true });
  await win.loadURL(loginUrl);
  await win.webContents.executeJavaScript(`localStorage.setItem("cos-theme", ${JSON.stringify(theme)}); true`);
  for (const hash of hashes) {
    const [route, action] = hash.split("!");
    await win.loadURL(new URL(`/app/${route}`, loginUrl).href);
    await new Promise((r) => setTimeout(r, 900));
    if (action) {
      await win.webContents.executeJavaScript(action).catch((e) => console.error(e));
      await new Promise((r) => setTimeout(r, 600));
    }
    const img = await win.webContents.capturePage();
    const name = `${theme}-${route.replace(/[^a-z0-9]+/gi, "-").replace(/^-|-$/g, "") || "root"}${action ? "-action" : ""}.png`;
    fs.writeFileSync(path.join(outDir, name), img.toPNG());
    console.log(name);
  }
  app.quit();
});
