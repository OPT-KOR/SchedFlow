// Graba el video de la evidencia: estudio.html (1920x1080) con la app real a la izquierda y la consola SQL a la derecha.
const { chromium } = require('playwright-core');
const { spawn, execFileSync } = require('child_process');
const fs = require('fs'), path = require('path');

const REPO = 'c:/UNI/Fundamentos de ingeneria de Software/PR_INTEGRADOR/schedflow/schedflow';
const PY = REPO + '/.venv/Scripts/python.exe';
const DEMO = path.resolve(__dirname, '../demo');
const DB = DEMO + '/schedflow_demo.db';
const APP = 'http://127.0.0.1:8010', SQLU = 'http://127.0.0.1:8011';
const KEY = 'demo-bd-2026';
const EXE = process.env.LOCALAPPDATA + '/ms-playwright/chromium-1234/chrome-win64/chrome.exe';
const guion = JSON.parse(fs.readFileSync(__dirname + '/guion.json', 'utf8'));
const dur = JSON.parse(fs.readFileSync(__dirname + '/duraciones.json', 'utf8'));
const SOLO = process.env.SOLO ? process.env.SOLO.split(',') : null;      // ensayo de escenas sueltas

const K = 0.6;   // ritmo de las acciones (narración corta)
const wait = ms => new Promise(r => setTimeout(r, ms * K));
const esperaReal = ms => new Promise(r => setTimeout(r, ms));
const subs = JSON.parse(fs.readFileSync(__dirname + '/subs.json', 'utf8'));
let appProc, sqlProc;
function matar(p) { try { execFileSync('taskkill', ['/PID', String(p.pid), '/T', '/F'], { stdio: 'ignore' }); } catch {} }
function iniciarApp() { appProc = spawn(PY, [DEMO + '/servir.py', '8010'], { cwd: REPO, stdio: 'ignore' }); }
function iniciarSql() { sqlProc = spawn(PY, ['-m', 'schedflow.db.consola', '--db', DB, '--port', '8011'], { cwd: REPO, stdio: 'ignore' }); }
async function listo(url) { for (let i = 0; i < 60; i++) { try { const r = await fetch(url); if (r.ok) return; } catch {} await wait(300); } throw new Error('no arrancó ' + url); }
function extraer(file, desde, n) {
  const L = fs.readFileSync(REPO + '/' + file, 'utf8').split(/\r?\n/); const i = L.findIndex(l => l.includes(desde));
  if (i < 0) throw new Error('no encontré ' + desde + ' en ' + file); return L.slice(i, i + n).join('\n');
}

(async () => {
  // ---- base de demo limpia + servidores
  for (const f of ['', '-wal', '-shm']) try { fs.unlinkSync(DB + f); } catch {}
  execFileSync(PY, [DEMO + '/sembrar.py'], { cwd: REPO, env: { ...process.env, PYTHONIOENCODING: 'utf-8' } });
  iniciarApp(); iniciarSql(); await listo(APP + '/api/health'); await listo(SQLU + '/');

  const browser = await chromium.launch({ executablePath: EXE });
  const ctx = await browser.newContext({ viewport: { width: 1920, height: 1080 }, recordVideo: { dir: __dirname + '/video', size: { width: 1920, height: 1080 } } });
  const page = await ctx.newPage();
  const T0 = Date.now();
  await page.goto('file:///' + __dirname.replace(/\\/g, '/') + '/estudio.html');
  await page.evaluate(u => document.getElementById('sql').src = u, SQLU + '/');
  const E = (fn, ...a) => page.evaluate(([fn, a]) => window.E[fn](...a), [fn, a]);
  const fApp = () => page.frames().find(f => f.url().startsWith(APP));
  const fSql = () => page.frames().find(f => f.url().startsWith(SQLU));
  await wait(1200);
  const SHOTS = process.env.SHOTS ? __dirname + '/evidencias' : null, RAPIDO = !!process.env.RAPIDO;
  if (SHOTS) fs.mkdirSync(SHOTS, { recursive: true });
  let escena = '', nsql = 0; const sqllog = [];
  page.on('response', async r => { if (!r.url().endsWith('/sql')) return; const n = ++nsql; const esc = escena;
    try { const req = JSON.parse(r.request().postData()); sqllog.push({ n, escena: esc, rol: req.rol, ...(await r.json()) }); } catch {} });
  async function foto(nombre, completa) { if (!SHOTS) return; await wait(400);
    if (completa) await page.screenshot({ path: SHOTS + '/' + nombre + '.png' }); else await page.locator('#izq').screenshot({ path: SHOTS + '/' + nombre + '.png' }); }

  // ---- utilidades de interacción visibles
  async function sql(q, hl, pausa = 1300) {
    const f = fSql();
    if (hl) await f.evaluate(h => window.__hl = h, hl);
    await f.locator('#sql').click();
    await f.locator('#sql').pressSequentially(q, { delay: 3 });
    await wait(250);
    await f.locator('#run').click();
    await wait(pausa);
  }
  const seccion = t => fSql().evaluate(t => window.consola.seccion(t), t);
  async function clic(f, loc) {
    const el = typeof loc === 'string' ? f.locator(loc) : loc;
    await el.evaluate(e => { e.style.outline = '4px solid #f43f5e'; e.style.outlineOffset = '3px'; });
    await wait(450); await el.click();
    await el.evaluate(e => { e.style.outline = ''; e.style.outlineOffset = ''; }).catch(() => {});
  }
  async function escribir(f, sel, txt, limpiar = true) {
    const el = f.locator(sel); await el.click(); if (limpiar) await el.fill('');
    await el.pressSequentially(txt, { delay: 24 });
  }
  async function cargarApp(url, label) {
    await E('app', url, label);
    await page.waitForFunction(u => { try { return document.getElementById('app').contentWindow.location.href.startsWith(u) } catch { return true } }, url).catch(() => {});
    await wait(1500);
  }
  async function chat(msg, espera = 1800) {
    const f = fApp(); await escribir(f, '#t', msg); await wait(300); await f.locator('#t').press('Enter'); await wait(espera);
  }
  const filaCliente = (f, nombre) => f.locator('tr', { hasText: nombre });

  // ---- escenas
  const A = {
    async portada() {},
    async intro() {
      await E('slide', fs.readFileSync(__dirname + '/intro.frag.html', 'utf8') + `<div class="jv"><iframe id="jarvis" src="${APP}/voz"></iframe><div class="velo"></div><div class="txt">
        <div class="k">Taller de Base de Datos · Evidencia final</div><h1>SchedFlow</h1>
        <h2>Implementación y funcionamiento de la base de datos del proyecto integrador</h2>
        <div class="eq">Alvarado Rivera José de Jesús · Ortiz Vergara Leonardo<br>Pérez Serrano Jhosue Andree · Ramírez Ramírez Haziel<br>Rodríguez García Axel · Rojas Ramírez Juan Pablo</div>
        <div class="pie">Equipo OPT-KOR · ITESI · Diciembre 2026</div></div></div>`, true);
      for (let i = 0; i < 30; i++) { if (page.frames().some(f => f.url().startsWith(APP + '/voz'))) break; await esperaReal(150); }
      const j = page.frames().find(f => f.url().startsWith(APP + '/voz'));
      if (j) { await j.waitForLoadState('load').catch(() => {});
        await j.addStyleTag({ content: '#status,#hint,#you,#bot,#start{visibility:hidden!important}' }).catch(() => {}); }
    },
    async arquitectura() { await E('slide', fs.readFileSync(__dirname + '/flujo.frag.html', 'utf8')); },
    async er() { await E('slide', `<div class="er"><img src="${'file:///' + REPO + '/docs/entrega_bd/diagrama_er.svg'}"></div>`); },
    async estructura() {
      await E('sinSlide');
      await cargarApp(APP + '/datos', 'Interfaz: panel «Base de datos»');
      const f = fApp(); await escribir(f, '#key', KEY); await clic(f, '#go'); await wait(800);
      await seccion('Estructura final de la base de datos');
      await sql("SELECT type, COUNT(*) AS total FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' GROUP BY type;", null, 3500);
      await sql('PRAGMA foreign_key_list(citas);', null, 4500);
      await sql("SELECT sql FROM sqlite_master WHERE name = 'citas';", null, 1000);
    },
    async registro() {
      await seccion('Registro de un cliente (INSERT)');
      await sql('SELECT id, nombre, correo, telefono FROM clientes;', null, 2500);
      const f = fApp();
      await escribir(f, 'input[name=nombre]', 'Ricardo Navarro');
      await escribir(f, 'input[name=correo]', 'ricardo.navarro@correo.com');
      await escribir(f, 'input[name=telefono]', '462 555 0101'); await foto('registro_captura');
      await clic(f, 'button[type=submit]'); await wait(2200); await foto('registro_despues');
      await sql('SELECT id, nombre, correo, telefono FROM clientes;', { col: 'id', val: 6 }, 1500); await foto('estudio_registro', true);
    },
    async consulta() {
      await seccion('Consulta: la misma vista que usa la interfaz');
      const f = fApp(); await clic(f, 'nav button[data-t=agenda]'); await wait(3500); await foto('consulta_agenda');
      await sql('SELECT * FROM v_agenda ORDER BY fecha, hora;', null, 1500);
    },
    async actualizacion() {
      await seccion('Actualización del cliente 6 (UPDATE)');
      const f = fApp(); await clic(f, 'nav button[data-t=clientes]'); await wait(600);
      await sql('SELECT * FROM clientes WHERE id = 6;', null, 2500);
      await clic(f, filaCliente(f, 'Ricardo Navarro').locator('[data-ed]')); await wait(700);
      await escribir(f, 'input[name=correo]', 'ricardo.nav@correo.com');
      await escribir(f, 'input[name=telefono]', '462 555 0202'); await foto('actualizacion_edicion');
      await clic(f, 'button[type=submit]'); await wait(1800); await foto('actualizacion_despues');
      await sql('SELECT * FROM clientes WHERE id = 6;', { col: 'id', val: 6 }, 1500);
    },
    async validacion1() {
      await seccion('Validación y manejo de errores');
      const f = fApp();
      await escribir(f, 'input[name=nombre]', 'Mariana López');
      await escribir(f, 'input[name=correo]', 'maria.lopez@correo.com');
      await clic(f, 'button[type=submit]'); await wait(5200); await foto('val_unique');
      await escribir(f, 'input[name=correo]', 'mariana.lopez-correo.com');
      await clic(f, 'button[type=submit]'); await wait(3800); await foto('val_correo');
      await f.locator('input[name=nombre]').fill('');
      await escribir(f, 'input[name=correo]', 'mariana.lopez@correo.com');
      await clic(f, 'button[type=submit]'); await wait(2500); await foto('val_nombre');
      await sql("SELECT COUNT(*) AS clientes FROM clientes; SELECT id FROM clientes WHERE nombre LIKE 'Mariana%';", null, 1200);
    },
    async validacion2() {
      const f = fApp(); await clic(f, 'nav button[data-t=servicios]'); await wait(700);
      await escribir(f, 'input[name=nombre]', 'Tinte');
      await escribir(f, 'input[name=duracion_min]', '0');
      await escribir(f, 'input[name=precio]', '350');
      await clic(f, 'button[type=submit]'); await wait(3300); await foto('val_check');
      await escribir(f, 'input[name=duracion_min]', '60');
      await clic(f, 'button[type=submit]'); await wait(1600); await foto('servicio_alta');
      await sql('SELECT * FROM servicios;', { col: 'nombre', val: 'Tinte' }, 1200);
    },
    async eliminacion() {
      await seccion('Eliminación (DELETE) y llave foránea');
      const f = fApp(); await clic(f, 'nav button[data-t=clientes]'); await wait(600);
      await sql('SELECT id, nombre FROM clientes;', null, 1200);
      const b = filaCliente(f, 'Ricardo Navarro').locator('[data-del]');
      await clic(f, b); await wait(500); await clic(f, b); await wait(1500); await foto('baja_ok');
      await sql('SELECT id, nombre FROM clientes;', null, 2600);
      const m = filaCliente(f, 'María López').locator('[data-del]');
      await clic(f, m); await wait(500); await clic(f, m); await wait(2600); await foto('baja_fk');
      await sql("SELECT cita_id, servicio, fecha, hora, estado FROM v_agenda WHERE cliente = 'María López';", null, 1200);
    },
    async agendar() {
      await cargarApp(APP + '/', 'Interfaz: chat del cliente');
      await seccion('Chat: agendar una cita');
      await sql("SELECT COUNT(*) AS citas FROM citas; SELECT id, nombre, correo FROM clientes WHERE nombre LIKE 'Carlos%';", null, 2600);
      await chat('Quiero agendar un corte el viernes a las 4 pm, soy Carlos Méndez', 1500);
      await chat('carlos.mendez@correo.com', 1800);
      await chat('sí', 2200); await foto('chat_agendar');
      await sql("SELECT * FROM v_agenda WHERE cliente = 'Carlos Méndez'; SELECT id, nombre, correo, creado_en FROM clientes WHERE nombre LIKE 'Carlos%';", null, 1200);
    },
    async reprogramar() {
      await seccion('Chat: reprogramar (UPDATE)');
      await sql('SELECT id, inicio_utc, fin_utc, estado, actualizado_en FROM citas WHERE id = 6;', null, 4500);
      await chat('quiero cambiar mi cita al sábado a las 11 am', 1600);
      await chat('sí', 1800); await foto('chat_reprogramar');
      await sql('SELECT id, inicio_utc, fin_utc, estado, actualizado_en FROM citas WHERE id = 6; SELECT * FROM historial_citas WHERE cita_id = 6;', { col: 'id', val: 6 }, 1200);
    },
    async cancelar() {
      await seccion('Chat: cancelar (baja lógica)');
      await chat('cancela mi cita', 1500);
      await chat('sí', 1600); await foto('chat_cancelar');
      await sql('SELECT id, estado FROM citas WHERE id = 6; SELECT accion, estado_anterior, estado_nuevo, ts FROM historial_citas WHERE cita_id = 6; SELECT servicio, agendadas, canceladas, ingreso_estimado FROM v_resumen_servicios;', null, 1200);
    },
    async tareas1() {
      await fSql().evaluate(() => window.consola.limpiar());
      await cargarApp(APP + '/', 'Interfaz: chat del dueño (sesión app-…)');
      await fApp().evaluate(() => { localStorage.setItem('sf_sid', 'app-dueno-demo'); });
      await cargarApp(APP + '/?dueno', 'Interfaz: chat del dueño (sesión app-…)');
      await seccion('Chat del dueño: tareas');
      await sql('SELECT * FROM tareas;', null, 1800);
      await chat('anota la tarea revisar inventario de productos para el lunes', 1600);
      await sql('SELECT * FROM tareas WHERE id = 4;', null, 1500);
      await chat('cambia el nombre de la tarea 4 a revisar inventario y hacer pedido', 1600); await foto('tareas_alta_edicion');
      await sql('SELECT * FROM tareas WHERE id = 4;', null, 1000);
    },
    async tareas2() {
      await chat('borra la tarea 4', 1500);
      await chat('sí', 1500); await foto('tareas_baja');
      await sql('SELECT id, titulo, estado FROM tareas;', null, 800);
    },
    async triggers() {
      await fSql().evaluate(() => window.consola.limpiar());
      await E('codigo', 'schedflow/db/schema.sql — disparadores', extraer('schedflow/db/schema.sql', 'CREATE TRIGGER IF NOT EXISTS trg_cita_no_traslape_ins', 8) + '\n\n' +
        extraer('schedflow/db/schema.sql', 'CREATE TRIGGER IF NOT EXISTS trg_cita_historial_upd', 12) + '\n\n' +
        extraer('schedflow/db/schema.sql', 'CREATE TRIGGER IF NOT EXISTS trg_tarea_titulo_ins', 6));
      await seccion('Disparadores (triggers)');
      await sql("SELECT name, tbl_name FROM sqlite_master WHERE type = 'trigger';", null, 3500);
      await sql('INSERT INTO citas (cliente_id, servicio_id, recurso_id, inicio_utc, fin_utc) SELECT cliente_id, servicio_id, recurso_id, inicio_utc, fin_utc FROM citas WHERE id = 1;', null, 4000);
      await sql("INSERT INTO tareas (titulo) VALUES ('   ');", null, 1000);
    },
    async transacciones() {
      await E('codigo', 'schedflow/db/database.py y services/booking.py — transacciones',
        extraer('schedflow/db/database.py', 'def tx(self)', 20) + '\n\n# services/booking.py · crear_cita\n' + extraer('schedflow/services/booking.py', 'with self.db.tx():', 4));
      await seccion('Transacciones');
      await sql("BEGIN; INSERT INTO clientes (nombre, correo) VALUES ('Cliente de prueba', 'prueba@correo.com'); SELECT COUNT(*) AS dentro_de_la_transaccion FROM clientes;", null, 3000);
      await sql('ROLLBACK; SELECT COUNT(*) AS despues_del_rollback FROM clientes;', null, 1000);
    },
    async vistas() {
      await fSql().evaluate(() => window.consola.limpiar());
      await E('codigo', 'schedflow/db/schema.sql — vista v_resumen_servicios', extraer('schedflow/db/schema.sql', 'CREATE VIEW v_resumen_servicios', 15));
      await seccion('Vistas y consultas con funciones');
      await sql("SELECT name FROM sqlite_master WHERE type = 'view';", null, 1800);
      await sql('SELECT * FROM v_resumen_servicios;', null, 4500);
      await sql("SELECT atiende, COUNT(*) AS citas, SUM(minutos) AS minutos, ROUND(AVG(minutos), 1) AS promedio FROM v_agenda WHERE estado = 'agendada' GROUP BY atiende;", null, 2500);
      await sql("SELECT nombre, upper(nombre) AS mayusculas, substr(correo, instr(correo, '@') + 1) AS dominio FROM clientes;", null, 1000);
    },
    async udf() {
      await E('codigo', 'schedflow/db/funciones.py — funciones definidas por el usuario',
        extraer('schedflow/db/funciones.py', 'def hora_local', 7) + '\n\n' + extraer('schedflow/db/funciones.py', 'def dia_semana', 6) + '\n\n' + extraer('schedflow/db/funciones.py', 'def registrar', 4));
      await seccion('Funciones definidas por el usuario');
      await sql('SELECT id, inicio_utc, hora_local(inicio_utc) AS hora_mexico, dia_semana(inicio_utc) AS dia, estado FROM citas;', null, 1000); await foto('estudio_udf', true);
    },
    async roles() {
      await fSql().evaluate(() => window.consola.limpiar());
      await E('codigo', 'schedflow/db/roles.py — roles y privilegios', extraer('schedflow/db/roles.py', 'ROLES = {', 5) + '\n\n' + extraer('schedflow/db/roles.py', 'def check(', 30));
      await seccion('Rol «lector»: sólo vistas');
      await fSql().evaluate(() => window.consola.rol('lector'));
      await sql('SELECT * FROM clientes;', null, 1500);
      await sql("SELECT cliente, servicio, fecha, hora FROM v_agenda WHERE estado = 'agendada';", null, 1500);
      await sql('DELETE FROM tareas;', null, 1500);
      await seccion('Rol «operador»: insertar sí, borrar no');
      await fSql().evaluate(() => window.consola.rol('operador'));
      await sql("INSERT INTO tareas (titulo) VALUES ('Prueba del rol operador');", null, 1200);
      await sql("DELETE FROM tareas WHERE titulo = 'Prueba del rol operador'; DROP TABLE tareas;", null, 1500); await foto('estudio_roles', true);
      await seccion('Rol «admin»');
      await fSql().evaluate(() => window.consola.rol('admin'));
      await sql("DELETE FROM tareas WHERE titulo = 'Prueba del rol operador';", null, 800);
    },
    async conectividad() {
      await E('codigo', 'schedflow/db/database.py y schedflow/api.py — conectividad desde Python',
        extraer('schedflow/db/database.py', 'class Database:', 14) + '\n    ...\n' + extraer('schedflow/db/database.py', '    def insert(self', 5) +
        '\n\n# schedflow/api.py\n' + extraer('schedflow/api.py', '@api.post("/api/admin/clientes"', 3));
      await fSql().evaluate(() => window.consola.limpiar());
      await seccion('Conexión activa desde Python');
      await sql('PRAGMA foreign_keys; PRAGMA journal_mode; SELECT sqlite_version() AS version;', null, 1000);
    },
    async persistencia() {
      const entrar = async () => { const f = fApp(); await f.waitForLoadState('load').catch(() => {});
        if (await f.locator('#key').isVisible().catch(() => false)) { await f.fill('#key', KEY); await f.click('#go'); await esperaReal(1200); } };
      await cargarApp(APP + '/datos', 'Interfaz: panel «Base de datos»'); await entrar();
      await fApp().waitForSelector('#panel table tr:nth-child(2)', { timeout: 8000 }).catch(() => console.log('panel previo no cargó'));
      await wait(1500);
      await E('overlay', '■ Servidor de la aplicación detenido<small>proceso terminado · la memoria se pierde</small>');
      matar(appProc); await wait(3500);
      await E('overlay', '▶ Iniciando el servidor de nuevo…<small>python servir.py</small>');
      iniciarApp(); await listo(APP + '/api/health'); await wait(800);
      await E('overlay', null);
      await cargarApp(APP + '/datos?recargado', 'Interfaz: panel «Base de datos» (tras reiniciar)'); await entrar();
      for (let i = 0; i < 4; i++) {
        const ok = await fApp().waitForSelector('#panel table tr:nth-child(2)', { timeout: 6000 }).then(() => true).catch(() => false);
        if (ok) break;
        console.log('panel vacío tras reiniciar; recargo', i + 1);
        await E('app', APP + '/datos?recargado=' + (i + 2)); await wait(2500); await entrar();
      }
      await fSql().evaluate(() => window.consola.limpiar());
      await clic(fApp(), 'nav button[data-t=servicios]'); await wait(900);
      await seccion('Después de reiniciar la aplicación');
      await sql('SELECT id, nombre, duracion_min, precio, activo FROM servicios;', { col: 'nombre', val: 'Tinte' }, 800); await foto('persistencia');
    },
    async cierre() { await E('slide', fs.readFileSync(__dirname + '/notion.frag.html', 'utf8')); },
  };

  const linea = [];
  for (const s of guion) {
    if (SOLO && !SOLO.includes(s.id)) continue;
    const t = Date.now();
    linea.push({ id: s.id, inicio: (t - T0) / 1000 });
    escena = s.id;
    await E('titulo', s.sec, s.titulo);
    await E('subs', (subs[s.id] || []).map(([a, b, t]) => [a + 0.35, b + 0.35, t]));
    await A[s.id]();
    const falta = dur[s.id] * 1000 + 700 - (Date.now() - t);
    console.log(s.id, 'acciones', ((Date.now() - t) / 1000).toFixed(1), 's / narración', dur[s.id], falta < 0 ? '(acciones más largas)' : '');
    if (falta > 0 && !RAPIDO) await esperaReal(falta);
  }
  await esperaReal(1200);
  if (SHOTS) fs.writeFileSync(SHOTS + '/sqllog.json', JSON.stringify(sqllog, null, 1));
  fs.writeFileSync(__dirname + '/linea.json', JSON.stringify(linea, null, 1));
  const vid = await page.video().path();
  await ctx.close(); await browser.close();
  matar(appProc); matar(sqlProc);
  console.log('VIDEO', vid);
})().catch(e => { console.error(e); try { matar(appProc); matar(sqlProc); } catch {} process.exit(1); });
