// Jarvis (SchedFlow) — app de escritorio.
// Arranca lo que haga falta (Ollama y el servidor Python de SchedFlow) y abre la interfaz de voz.
// La lógica del agente vive en Python: aquí sólo hay ventana, permisos de micrófono y procesos.
const { app, BrowserWindow, session, shell } = require("electron");
const { spawn, spawnSync } = require("child_process");
const fs = require("fs");
const path = require("path");
const http = require("http");

const PORT = Number(process.env.SCHEDFLOW_PORT || 8000);
const BASE = `http://127.0.0.1:${PORT}`;
const ROOT = process.env.SCHEDFLOW_ROOT ||
  (app.isPackaged ? fs.readFileSync(path.join(process.resourcesPath, "root.txt"), "utf8").trim()
                  : path.resolve(__dirname, ".."));
const PYTHON = path.join(ROOT, ".venv", "Scripts", "python.exe");

let win, server, logStream;

app.commandLine.appendSwitch("autoplay-policy", "no-user-gesture-required");
if (!app.requestSingleInstanceLock()) app.quit();
app.on("second-instance", () => { if (win) { if (win.isMinimized()) win.restore(); win.focus(); } });

function get(url, timeout = 1500) {
  return new Promise((resolve) => {
    const req = http.get(url, { timeout }, (res) => { res.resume(); resolve(res.statusCode === 200); });
    req.on("error", () => resolve(false));
    req.on("timeout", () => { req.destroy(); resolve(false); });
  });
}
async function waitFor(url, seconds, onTick) {
  for (let i = 0; i < seconds * 2; i++) {
    if (await get(url)) return true;
    if (onTick) onTick(i / 2);
    await new Promise((r) => setTimeout(r, 500));
  }
  return false;
}
function status(text, isError = false) {
  if (!win || win.isDestroyed()) return;
  const js = `(() => { const m = document.getElementById("msg"); if (m) { m.textContent = ${JSON.stringify(text)};
                m.className = ${isError ? '"err"' : '""'}; } })()`;
  win.webContents.executeJavaScript(js).catch(() => {});
}

async function ensureOllama() {
  if (await get("http://127.0.0.1:11434/api/tags")) return;
  status("Iniciando el modelo local (Ollama)…");
  try {
    spawn("ollama", ["serve"], { detached: true, stdio: "ignore", windowsHide: true }).unref();
    await waitFor("http://127.0.0.1:11434/api/tags", 20);
  } catch { /* sin Ollama el agente sigue funcionando sólo con autómatas */ }
}

async function ensureServer() {
  if (await get(`${BASE}/api/health`)) return true;          // ya hay uno corriendo: se reutiliza
  if (!fs.existsSync(PYTHON)) {
    status(`No encuentro el entorno de Python:\n${PYTHON}\n\nCrea el .venv del proyecto (pip install -r requirements-dev.txt).`, true);
    return false;
  }
  status("Cargando autómatas, calendario y voz…");
  const logFile = path.join(app.getPath("userData"), "server.log");
  logStream = fs.createWriteStream(logFile, { flags: "a" });
  server = spawn(PYTHON, ["-m", "schedflow.cli", "serve", "--port", String(PORT)], {
    cwd: ROOT, windowsHide: true, env: { ...process.env, PYTHONIOENCODING: "utf-8", PYTHONUNBUFFERED: "1" },
  });
  server.stdout.pipe(logStream); server.stderr.pipe(logStream);
  let exited = false;
  server.on("exit", (code) => { exited = true; server = null;
    status(`El servidor se detuvo (código ${code}). Revisa:\n${logFile}`, true); });
  const ok = await waitFor(`${BASE}/api/health`, 90, (s) => { if (s > 8) status(`Cargando… (${Math.round(s)} s)`); });
  if (!ok && !exited) status(`El servidor no respondió. Revisa:\n${logFile}`, true);
  return ok;
}

function stopServer() {
  if (server && server.pid) {
    spawnSync("taskkill", ["/pid", String(server.pid), "/T", "/F"], { windowsHide: true });
    server = null;
  }
}

async function createWindow() {
  win = new BrowserWindow({
    width: 1100, height: 800, minWidth: 520, minHeight: 600, backgroundColor: "#02040a", show: false,
    title: "Jarvis", icon: path.join(__dirname, "icon.png"),
    titleBarStyle: "hidden", titleBarOverlay: { color: "#02040a", symbolColor: "#9fb3ff", height: 44 },
    webPreferences: { contextIsolation: true, sandbox: true },
  });
  win.setMenuBarVisibility(false);
  win.once("ready-to-show", () => win.show());

  // micrófono: se permite sólo a la interfaz local de SchedFlow
  session.defaultSession.setPermissionRequestHandler((wc, permission, cb) => {
    cb(permission === "media" && wc.getURL().startsWith(BASE));
  });
  session.defaultSession.setPermissionCheckHandler((wc, permission, origin) =>
    permission === "media" && String(origin).startsWith(BASE));
  // enlaces externos (catálogo de voces) en el navegador del sistema
  win.webContents.setWindowOpenHandler(({ url }) => { shell.openExternal(url); return { action: "deny" }; });
  win.webContents.on("will-navigate", (e, url) => { if (!url.startsWith(BASE)) { e.preventDefault(); shell.openExternal(url); } });
  win.webContents.on("before-input-event", (e, input) => {
    if (input.type === "keyDown" && input.key === "F12") win.webContents.toggleDevTools();
    if (input.type === "keyDown" && input.key === "F5") win.webContents.reload();
  });

  await win.loadFile(path.join(__dirname, "splash.html"));
  await ensureOllama();
  if (await ensureServer()) await win.loadURL(`${BASE}/voz`);
}

app.whenReady().then(createWindow);
app.on("window-all-closed", () => { stopServer(); app.quit(); });
app.on("before-quit", stopServer);
