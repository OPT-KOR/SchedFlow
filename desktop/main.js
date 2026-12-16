// Jarvis (SchedFlow) — app de escritorio.
// Arranca lo que haga falta (Ollama y el servidor Python de SchedFlow) y abre la interfaz de voz.
// La lógica del agente vive en Python: aquí sólo hay ventana, permisos de micrófono y procesos.
const { app, BrowserWindow, session, shell, ipcMain } = require("electron");
const { spawn, spawnSync } = require("child_process");
const fs = require("fs");
const path = require("path");
const http = require("http");
const { Setup } = require("./setup");

const PORT = Number(process.env.SCHEDFLOW_PORT || 8000);
const BASE = `http://127.0.0.1:${PORT}`;
// Instalado (.exe): el código viene en resources/app-src y los datos van a %APPDATA%\Jarvis.
// En desarrollo (npm start) se usa el proyecto y su .venv, como siempre (SCHEDFLOW_DATA fuerza el modo instalado).
const INSTALLED = app.isPackaged || !!process.env.SCHEDFLOW_DATA;
const ROOT = app.isPackaged ? path.join(process.resourcesPath, "app-src") : path.resolve(__dirname, "..");
const DATA = process.env.SCHEDFLOW_DATA || app.getPath("userData");
const UV = app.isPackaged ? path.join(process.resourcesPath, "bin", "uv.exe") : path.join(__dirname, "bin", "uv.exe");
let PYTHON = path.join(ROOT, ".venv", "Scripts", "python.exe");
let SERVER_ENV = { ...process.env, PYTHONIOENCODING: "utf-8", PYTHONUNBUFFERED: "1" };
let SERVER_CWD = ROOT;
let setup = null;

let win, server, logStream;
fs.mkdirSync(DATA, { recursive: true });
const setupLog = fs.createWriteStream(path.join(DATA, "setup.log"), { flags: "a" });
const log = (t) => setupLog.write(`${new Date().toISOString()} ${t}\n`);

app.commandLine.appendSwitch("autoplay-policy", "no-user-gesture-required");

// La ventana se dibuja sin GPU: Ollama y Whisper llenan la memoria de video y, cuando a Chromium le falta,
// pierde el dispositivo (código 34), se cae su proceso de GPU y la ventana queda en blanco. Por software el orbe
// va fluido y la tarjeta queda entera para el modelo. JARVIS_GPU=1 la vuelve a usar.
if (process.env.JARVIS_GPU !== "1") app.disableHardwareAcceleration();

// Si aun así se cae el proceso de GPU o el de la página, se recarga; la página retoma la conversación
// (la sesión y lo último dicho viven en sessionStorage). Una vez cada 5 s como mucho.
let lastRecover = 0;
function recover(why) {
  if (!win || win.isDestroyed() || Date.now() - lastRecover < 5000) return;
  log(`ventana recargada: ${why}`);
  lastRecover = Date.now();
  setTimeout(() => { if (win && !win.isDestroyed()) win.webContents.reload(); }, 800);
}
app.on("child-process-gone", (_e, d) => { if (d.type === "GPU") recover(`GPU ${d.reason} (código ${d.exitCode})`); });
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

function ui(fn, arg) {
  if (!win || win.isDestroyed()) return;
  win.webContents.executeJavaScript(`window.${fn} && window.${fn}(${JSON.stringify(arg)})`).catch(() => {});
}

// Primera ejecución (o reintento): descarga Python, librerías, Ollama, modelo y voz. true = se puede arrancar.
async function prepare() {
  setup = new Setup({ src: ROOT, data: DATA, uv: UV, log,
    ui: { step: (id, state, label, detail, progress) => ui("setupStep", { id, state, label, detail, progress }) } });
  PYTHON = setup.python;
  SERVER_ENV = setup.serverEnv();
  SERVER_CWD = DATA;
  if (setup.ready) return true;
  ui("setupShow", { first: !fs.existsSync(setup.python) });
  try {
    await setup.run();
    return true;
  } catch (e) {
    ui("setupFailed", { message: String(e.message || e), log: path.join(DATA, "setup.log") });
    return false;
  }
}

async function ensureOllama() {
  if (await get("http://127.0.0.1:11434/api/tags")) return;
  status("Iniciando el modelo local (Ollama)…");
  try {
    const exe = (setup && setup.state.ollama) || "ollama";
    spawn(exe, ["serve"], { detached: true, stdio: "ignore", windowsHide: true }).unref();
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
  const logFile = path.join(DATA, "server.log");
  logStream = fs.createWriteStream(logFile, { flags: "a" });
  server = spawn(PYTHON, ["-m", "schedflow.cli", "serve", "--port", String(PORT)], {
    cwd: SERVER_CWD, windowsHide: true, env: SERVER_ENV,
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
    webPreferences: { contextIsolation: true, sandbox: true, preload: path.join(__dirname, "preload.js") },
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
  win.webContents.on("render-process-gone", (_e, d) => { if (d.reason !== "clean-exit") recover(`página ${d.reason}`); });
  win.webContents.on("before-input-event", (e, input) => {
    if (input.type === "keyDown" && input.key === "F12") win.webContents.toggleDevTools();
    if (input.type === "keyDown" && input.key === "F5") win.webContents.reload();
  });

  await win.loadFile(path.join(__dirname, "splash.html"));
  await start();
}

async function start() {
  if (INSTALLED && !(await prepare())) return;          // falló algo obligatorio: la pantalla ofrece «Reintentar»
  await ensureOllama();
  if (await ensureServer()) await win.loadURL(`${BASE}/voz`);
}

// botones de la pantalla de preparación (expuestos por preload.js)
ipcMain.on("jarvis:retry", () => { start(); });
ipcMain.on("jarvis:open-log", () => { shell.openPath(path.join(DATA, "setup.log")); });

app.whenReady().then(createWindow);
app.on("window-all-closed", () => { stopServer(); app.quit(); });
app.on("before-quit", stopServer);
