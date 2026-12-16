// Preparación de la primera ejecución de Jarvis (SchedFlow) en una PC nueva.
//
// El instalador sólo trae el código. Al abrir Jarvis por primera vez, esto descarga lo que falta:
//   1. Python 3.12 y las librerías (con uv, incluido en el instalador; no hace falta tener Python)
//   2. Ollama (si no está instalado)
//   3. El modelo Qwen3, elegido según la PC (GPU de 6 GB o más → 8B; si no → 4B; poca RAM → 1.7B)
//   4. El modelo de reconocimiento de voz (Whisper base)
//   5. La configuración por defecto (.env sin credenciales: calendario local)
// Cada paso que termina se anota en setup.json: si se corta el internet, al reintentar sólo se repite lo pendiente.
const { spawn, spawnSync } = require("child_process");
const crypto = require("crypto");
const fs = require("fs");
const https = require("https");
const http = require("http");
const os = require("os");
const path = require("path");

const PYTHON_VERSION = "3.12";
const OLLAMA_SETUP_URL = "https://ollama.com/download/OllamaSetup.exe";
const OLLAMA_API = "http://127.0.0.1:11434";

class Setup {
  constructor({ src, data, uv, log, ui }) {
    this.src = src;            // código de SchedFlow (schedflow/, web/, config/, voices/, requirements*.txt)
    this.data = data;          // datos del usuario (venv, BD, .env, logs, modelos de voz)
    this.uv = uv;
    this.log = log;            // (texto) → bitácora en disco
    this.ui = ui;              // { step(id, estado, detalle, progreso) }
    this.venv = path.join(data, ".venv");
    this.python = path.join(this.venv, "Scripts", "python.exe");
    this.stateFile = path.join(data, "setup.json");
    this.state = fs.existsSync(this.stateFile) ? JSON.parse(fs.readFileSync(this.stateFile, "utf8")) : {};
  }

  save() { fs.writeFileSync(this.stateFile, JSON.stringify(this.state, null, 2)); }

  // ¿Ya está todo listo? (las librerías se reinstalan si cambia requirements*.txt en una actualización)
  get ready() {
    return this.state.python && this.state.deps === this.reqHash() && this.state.ollama !== undefined &&
      this.state.model !== undefined && this.state.voice !== undefined && fs.existsSync(this.envFile);
  }
  get envFile() { return path.join(this.data, ".env"); }

  reqHash() {
    const h = crypto.createHash("sha1");
    for (const f of this.reqFiles()) h.update(fs.readFileSync(f));
    return h.digest("hex").slice(0, 12);
  }
  reqFiles() {
    return ["requirements.txt", "requirements-voice.txt", "requirements-google.txt"]
      .map((f) => path.join(this.src, f)).filter((f) => fs.existsSync(f));
  }

  // Entorno con el que corre el servidor de SchedFlow (rutas de datos; el comportamiento va en .env)
  serverEnv() {
    return {
      ...process.env,
      PYTHONIOENCODING: "utf-8", PYTHONUNBUFFERED: "1",
      PYTHONPATH: this.src,
      SCHEDFLOW_ENV_FILE: this.envFile,
      SCHEDFLOW_DB: path.join(this.data, "schedflow.db"),
      SCHEDFLOW_LOG_PATH: path.join(this.data, "logs", "turnos.jsonl"),
      GOOGLE_CREDENTIALS: path.join(this.data, "credentials.json"),
      GOOGLE_TOKEN: path.join(this.data, "token.json"),
      HF_HOME: path.join(this.data, "modelos"),
    };
  }

  // ------------------------------------------------------------------ ejecución
  async run() {
    fs.mkdirSync(path.join(this.data, "logs"), { recursive: true });
    await this.step("python", "Python " + PYTHON_VERSION, () => this.installPython(), true);
    await this.step("deps", "Librerías de SchedFlow", () => this.installDeps(), true);
    await this.step("ollama", "Ollama (motor del modelo)", () => this.installOllama(), false);
    await this.step("model", "Modelo de lenguaje Qwen3", () => this.pullModel(), false);
    await this.step("voice", "Reconocimiento de voz", () => this.voiceModel(), false);
    await this.step("config", "Configuración", () => this.writeEnv(), true);
  }

  // obligatorio = sin este paso no arranca; opcional = sin él Jarvis funciona sólo con autómatas o sin voz
  async step(id, label, fn, obligatorio) {
    this.ui.step(id, "run", label);
    try {
      const detail = await fn();
      this.ui.step(id, "ok", label, detail || "listo");
    } catch (e) {
      this.log(`[setup] ${id} falló: ${e.stack || e}`);
      if (obligatorio) { this.ui.step(id, "err", label, String(e.message || e)); throw e; }
      this.ui.step(id, "warn", label, String(e.message || e));
    }
  }

  // 1. Python (uv descarga una versión portátil dentro de la carpeta de datos)
  async installPython() {
    if (this.state.python && fs.existsSync(this.python)) return "ya instalado";
    const env = this.uvEnv();
    await this.exec(this.uv, ["python", "install", PYTHON_VERSION], { env }, "python");
    await this.exec(this.uv, ["venv", this.venv, "--python", PYTHON_VERSION, "--clear"], { env }, "python");
    this.state.python = true; this.save();
    return "instalado";
  }

  // 2. Librerías (fastapi, uvicorn, faster-whisper, piper, google…)
  async installDeps() {
    const hash = this.reqHash();
    if (this.state.deps === hash) return "ya instaladas";
    const args = ["pip", "install", "--python", this.python];
    for (const f of this.reqFiles()) args.push("-r", f);
    let n = 0;
    // internet lento: hasta 3 intentos; lo ya descargado queda en la caché de uv y no se vuelve a bajar
    for (let intento = 1; ; intento++) {
      try {
        await this.exec(this.uv, args, { env: this.uvEnv() }, "deps", (line) => {
          const m = line.match(/(Downloading|Prepared|Installed|Resolved)\b.*/);
          if (m) this.ui.step("deps", "run", "Librerías de SchedFlow",
            (intento > 1 ? `intento ${intento} · ` : "") + m[0].slice(0, 80), Math.min(0.95, (n += 0.04)));
        });
        break;
      } catch (e) {
        if (intento >= 3) throw new Error("no se pudieron descargar las librerías (revisa tu internet)");
        this.ui.step("deps", "run", "Librerías de SchedFlow", `conexión lenta, reintentando (${intento + 1}/3)…`);
      }
    }
    this.state.deps = hash; this.save();
    return "instaladas";
  }

  // 3. Ollama: si no está, se descarga el instalador oficial y se instala en silencio
  async installOllama() {
    let exe = findOllama();
    if (!exe) {
      const setup = path.join(os.tmpdir(), "OllamaSetup.exe");
      await download(OLLAMA_SETUP_URL, setup, (p, mb) =>
        this.ui.step("ollama", "run", "Ollama (motor del modelo)", `descargando ${mb} MB`, p));
      this.ui.step("ollama", "run", "Ollama (motor del modelo)", "instalando…", 0.98);
      await this.exec(setup, ["/VERYSILENT", "/NORESTART", "/SUPPRESSMSGBOXES"], {}, "ollama");
      exe = findOllama();
      if (!exe) throw new Error("no se pudo instalar Ollama");
    }
    await ensureOllamaRunning(exe);
    this.state.ollama = exe; this.save();
    return "listo";
  }

  // 4. Modelo: según la PC. Si ya está descargado no se vuelve a bajar.
  async pullModel() {
    if (!this.state.ollama) throw new Error("sin Ollama: Jarvis funcionará sólo con autómatas");
    const model = this.state.model || chooseModel();
    const label = `Modelo de lenguaje (${model})`;
    const tags = await getJson(`${OLLAMA_API}/api/tags`).catch(() => ({ models: [] }));
    if (!(tags.models || []).some((m) => m.name === model || m.name === model + ":latest")) {
      await pull(model, (st, p) => this.ui.step("model", "run", label, st, p));
    }
    this.state.model = model; this.save();
    return model;
  }

  // 5. Whisper base (~150 MB) para que la primera frase dictada no espere la descarga
  async voiceModel() {
    if (this.state.voice) return "ya descargado";
    const code = "from faster_whisper import WhisperModel; WhisperModel('base', device='cpu', compute_type='int8')";
    await this.exec(this.python, ["-c", code], { env: this.serverEnv() }, "voice");
    this.state.voice = true; this.save();
    return "listo";
  }

  // 6. .env por defecto: SIN credenciales. Si el usuario ya lo editó, sólo se actualiza el modelo.
  async writeEnv() {
    const model = this.state.model || "qwen3:4b";
    if (fs.existsSync(this.envFile)) {
      const t = fs.readFileSync(this.envFile, "utf8");
      if (!/^OLLAMA_MODEL=/m.test(t)) fs.appendFileSync(this.envFile, `\nOLLAMA_MODEL=${model}\n`);
      return "conservada";
    }
    const voz = path.join(this.src, "voices", "es_MX-ald-medium.onnx");
    fs.writeFileSync(this.envFile, [
      "# Configuración de Jarvis (SchedFlow). Edita este archivo y reinicia Jarvis para aplicar cambios.",
      "# No compartas este archivo si le agregas claves.",
      "",
      "# --- Agenda",
      `SCHEDFLOW_NEGOCIO=${path.join(this.src, "config", "agenda.ejemplo.json")}`,
      "SCHEDFLOW_CALENDAR=local            # local | google (ver manual: «Conectar Google Calendar»)",
      "SCHEDFLOW_ASISTENTE=Jarvis          # nombre con el que lo despiertas por voz",
      "",
      "# --- Modelo de lenguaje local (Ollama)",
      "SCHEDFLOW_LLM_MODE=instruccion      # off = sólo autómatas",
      "SCHEDFLOW_LLM=ollama",
      `OLLAMA_MODEL=${model}`,
      "",
      "# --- Voz",
      fs.existsSync(voz) ? `PIPER_MODEL=${voz}` : "# PIPER_MODEL=",
      "",
      "# --- Opcional: Notion (tareas)",
      "# NOTION_TOKEN=",
      "# NOTION_DATABASE_ID=",
      "",
      "# --- Opcional: correo de confirmación (SMTP)",
      "# SMTP_HOST=smtp.gmail.com",
      "# SMTP_PORT=587",
      "# SMTP_USER=",
      "# SMTP_PASSWORD=",
      "",
    ].join("\r\n"));
    return "creada";
  }

  uvEnv() {
    return {
      ...process.env,
      UV_PYTHON_INSTALL_DIR: path.join(this.data, "python"),
      UV_CACHE_DIR: path.join(this.data, "cache", "uv"),
      UV_LINK_MODE: "copy",
      UV_NO_PROGRESS: "1",
      UV_HTTP_TIMEOUT: "300",          // internet lento: 5 min por archivo (por defecto 30 s)
      UV_HTTP_RETRIES: "5",
      UV_CONCURRENT_DOWNLOADS: "4",    // menos descargas a la vez para no saturar la conexión
    };
  }

  exec(cmd, args, opts, id, onLine) {
    return new Promise((resolve, reject) => {
      this.log(`[setup] ${id}: ${cmd} ${args.join(" ")}`);
      const p = spawn(cmd, args, { windowsHide: true, ...opts });
      const feed = (buf) => String(buf).split(/\r?\n/).forEach((l) => { if (l.trim()) { this.log(`  ${l}`); if (onLine) onLine(l); } });
      p.stdout.on("data", feed); p.stderr.on("data", feed);
      p.on("error", reject);
      p.on("exit", (code) => (code === 0 ? resolve() : reject(new Error(`${path.basename(cmd)} terminó con código ${code}`))));
    });
  }
}

// ------------------------------------------------------------------ utilidades
function findOllama() {
  const candidates = [
    path.join(process.env.LOCALAPPDATA || "", "Programs", "Ollama", "ollama.exe"),
    path.join(process.env.ProgramFiles || "C:\\Program Files", "Ollama", "ollama.exe"),
  ];
  for (const c of candidates) if (fs.existsSync(c)) return c;
  const r = spawnSync("where", ["ollama"], { windowsHide: true, encoding: "utf8" });
  return r.status === 0 ? r.stdout.split(/\r?\n/)[0].trim() : null;
}

async function ensureOllamaRunning(exe) {
  if (await getJson(`${OLLAMA_API}/api/tags`).then(() => true, () => false)) return;
  spawn(exe, ["serve"], { detached: true, stdio: "ignore", windowsHide: true }).unref();
  for (let i = 0; i < 40; i++) {
    await new Promise((r) => setTimeout(r, 500));
    if (await getJson(`${OLLAMA_API}/api/tags`).then(() => true, () => false)) return;
  }
  throw new Error("Ollama no respondió");
}

// GPU NVIDIA de 6 GB o más → 8B (el de las pruebas); si no, 4B; con menos de 8 GB de RAM → 1.7B
function chooseModel() {
  if (process.env.JARVIS_MODEL) return process.env.JARVIS_MODEL;
  const r = spawnSync("nvidia-smi", ["--query-gpu=memory.total", "--format=csv,noheader,nounits"],
    { windowsHide: true, encoding: "utf8" });
  const vram = r.status === 0 ? Math.max(...r.stdout.split(/\r?\n/).map(Number).filter((n) => n > 0), 0) : 0;
  const ramGb = os.totalmem() / 2 ** 30;
  if (vram >= 6000) return "qwen3:8b";
  if (ramGb < 8) return "qwen3:1.7b";
  return "qwen3:4b";
}

function getJson(url) {
  return new Promise((resolve, reject) => {
    const req = http.get(url, { timeout: 3000 }, (res) => {
      let b = ""; res.on("data", (c) => (b += c));
      res.on("end", () => { try { resolve(JSON.parse(b)); } catch (e) { reject(e); } });
    });
    req.on("error", reject); req.on("timeout", () => req.destroy(new Error("timeout")));
  });
}

// ollama pull por la API (stream NDJSON con completed/total → barra de progreso)
function pull(model, onProgress) {
  return new Promise((resolve, reject) => {
    const req = http.request(`${OLLAMA_API}/api/pull`, { method: "POST", headers: { "Content-Type": "application/json" } }, (res) => {
      let buf = "", last = null;
      res.on("data", (chunk) => {
        buf += chunk; const lines = buf.split("\n"); buf = lines.pop();
        for (const l of lines) {
          if (!l.trim()) continue;
          let m; try { m = JSON.parse(l); } catch { continue; }
          if (m.error) { last = m.error; continue; }
          const p = m.total ? m.completed / m.total : undefined;
          const gb = m.total ? ` ${(m.completed / 2 ** 30).toFixed(2)} / ${(m.total / 2 ** 30).toFixed(2)} GB` : "";
          onProgress(`${m.status}${gb}`, p);
        }
      });
      res.on("end", () => (last ? reject(new Error(last)) : resolve()));
    });
    req.on("error", reject);
    req.end(JSON.stringify({ name: model, stream: true }));
  });
}

// descarga con redirecciones y progreso
function download(url, dest, onProgress, redirects = 5) {
  return new Promise((resolve, reject) => {
    https.get(url, (res) => {
      if ([301, 302, 303, 307, 308].includes(res.statusCode) && res.headers.location && redirects > 0) {
        res.resume(); return resolve(download(new URL(res.headers.location, url).href, dest, onProgress, redirects - 1));
      }
      if (res.statusCode !== 200) { res.resume(); return reject(new Error(`descarga falló (HTTP ${res.statusCode})`)); }
      const total = Number(res.headers["content-length"] || 0); let got = 0;
      const out = fs.createWriteStream(dest);
      res.on("data", (c) => { got += c.length; if (total) onProgress(got / total, (got / 2 ** 20).toFixed(0)); });
      res.pipe(out); out.on("finish", () => out.close(resolve)); out.on("error", reject);
    }).on("error", reject);
  });
}

module.exports = { Setup, chooseModel };
