"""Consola SQL independiente para inspeccionar la base de SchedFlow (evidencia «antes / después»).

Abre SU PROPIA conexión sqlite3 al archivo .db (no usa la aplicación): lo que se ve aquí es lo que realmente
quedó guardado en disco. Permite elegir el rol de la conexión (admin / operador / lector) para mostrar
privilegios.

    python -m schedflow.db.consola --db schedflow.db --port 8001      →  http://127.0.0.1:8001
"""
from __future__ import annotations

import argparse
import html
import hmac
import secrets
import sqlite3
import threading
import time

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from .funciones import registrar
from .roles import ROLES, aplicar_rol


def dividir(sql: str) -> list[str]:
    """Separa un texto en sentencias completas (respeta ';' dentro de cadenas y de CREATE TRIGGER … END;)."""
    out, buf = [], ""
    for parte in sql.split(";"):
        buf += parte + ";"
        if sqlite3.complete_statement(buf):
            if buf.strip(" \n\r\t;"):
                out.append(buf.strip())
            buf = ""
    if buf.strip(" \n\r\t;"):
        out.append(buf.strip().rstrip(";"))
    return out


class Consulta(BaseModel):
    sql: str
    rol: str = "lector"


def crear(db_path: str, port: int = 8001) -> FastAPI:
    """Sólo responde a la propia página: token por arranque (incrustado en la página, que otro sitio no puede leer),
    Host local, Origin propio y Content-Type JSON. Así otra página abierta en el navegador no puede mandar SQL."""
    token = secrets.token_urlsafe(32)
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    conn = sqlite3.connect(db_path, check_same_thread=False, isolation_level=None)
    conn.execute("PRAGMA foreign_keys = ON")
    registrar(conn)
    lock = threading.Lock()
    api = FastAPI(title="Consola SQL")

    def verificar(request: Request) -> None:
        if request.headers.get("host", "") not in hosts:
            raise HTTPException(403, "Host no permitido")
        origen = request.headers.get("origin")
        if origen is not None and origen.split("//", 1)[-1] not in hosts:
            raise HTTPException(403, "Origen no permitido")
        if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
            raise HTTPException(415, "Se requiere application/json")
        if not hmac.compare_digest(request.headers.get("x-console-token", ""), token):
            raise HTTPException(401, "Token de consola inválido")

    @api.post("/sql")
    def ejecutar(q: Consulta, request: Request):
        verificar(request)
        resultados = []
        with lock:
            aplicar_rol(conn, q.rol)
            try:
                for st in dividir(q.sql):
                    t0 = time.perf_counter()
                    try:
                        cur = conn.execute(st)
                        filas = cur.fetchmany(200) if cur.description else []
                        resultados.append({
                            "sql": st, "ok": True, "ms": round((time.perf_counter() - t0) * 1000, 1),
                            "columnas": [d[0] for d in cur.description] if cur.description else None,
                            "filas": [list(f) for f in filas],
                            "afectadas": cur.rowcount if not cur.description else None,
                        })
                    except sqlite3.Error as e:
                        resultados.append({"sql": st, "ok": False, "error": f"{type(e).__name__}: {e}"})
            finally:
                conn.set_authorizer(None)
        return {"resultados": resultados, "en_transaccion": conn.in_transaction}

    @api.get("/", response_class=HTMLResponse)
    def pagina(request: Request):
        if request.headers.get("host", "") not in hosts:
            raise HTTPException(403, "Host no permitido")
        roles = "".join(f'<option value="{r}">{r}</option>' for r in ROLES)
        return PAGINA.replace("{{TOKEN}}", token).replace("{{ROLES}}", roles).replace("{{DB}}", html.escape(db_path))

    return api


PAGINA = r"""<!doctype html><html lang="es"><head><meta charset="utf-8"><title>Consola SQL · SchedFlow</title>
<style>
 *{box-sizing:border-box} body{margin:0;background:#0d1117;color:#c9d1d9;font:14px/1.4 Consolas,ui-monospace,monospace;display:flex;flex-direction:column;height:100vh}
 header{display:flex;align-items:center;gap:10px;padding:8px 12px;background:#161b22;border-bottom:1px solid #30363d;font-family:system-ui,sans-serif}
 header b{color:#58a6ff} header .db{color:#8b949e;font-size:.82rem;flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
 select,button{font:inherit;background:#21262d;color:#c9d1d9;border:1px solid #30363d;border-radius:6px;padding:4px 10px}
 #rol{font-weight:700} #tx{color:#d29922;font-size:.8rem}
 #out{flex:1;overflow:auto;padding:10px 12px}
 .st{color:#7ee787;white-space:pre-wrap;margin:10px 0 4px} .st::before{content:"sqlite> ";color:#8b949e}
 .err{color:#ff7b72;white-space:pre-wrap} .info{color:#8b949e}
 table{border-collapse:collapse;margin:2px 0 6px;font-size:.84rem} th,td{border:1px solid #30363d;padding:2px 8px;text-align:left;white-space:nowrap;max-width:330px;overflow:hidden;text-overflow:ellipsis}
 td.pre{white-space:pre;max-width:none;font-size:.8rem} th{background:#161b22;color:#58a6ff} td.null{color:#6e7681;font-style:italic} tr.hl td{background:#2d2a12}
 .sep{border-top:1px dashed #30363d;margin:14px 0 4px;color:#d2a8ff;font-family:system-ui,sans-serif;font-size:.85rem;padding-top:6px}
 footer{border-top:1px solid #30363d;background:#161b22;padding:8px;display:flex;gap:8px}
 textarea{flex:1;height:64px;background:#0d1117;color:#e6edf3;border:1px solid #30363d;border-radius:6px;padding:6px;font:inherit;resize:none}
</style></head><body>
<header><b>Consola SQL</b><span class="db">sqlite3 · {{DB}}</span><span id="tx"></span>
 rol: <select id="rol">{{ROLES}}</select></header>
<div id="out"><div class="info">Conexión directa al archivo de la base de datos (independiente de la aplicación). Ctrl+Enter ejecuta.</div></div>
<footer><textarea id="sql" spellcheck="false" placeholder="SELECT * FROM clientes;"></textarea><button id="run">Ejecutar</button></footer>
<script>
const out = document.getElementById('out'), ta = document.getElementById('sql');
const esc = v => String(v).replace(/[&<>]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
function seccion(t){ out.insertAdjacentHTML('beforeend', `<div class="sep">${esc(t)}</div>`); out.scrollTop = out.scrollHeight; }
async function ejecutar(sql, resaltar){
  sql = sql ?? ta.value; if(!sql.trim()) return; ta.value='';
  if (!resaltar && window.__hl) { const h = window.__hl; resaltar = (f, c) => c.includes(h.col) && String(f[c.indexOf(h.col)]) === String(h.val); }
  window.__hl = null;
  const r = await (await fetch('/sql',{method:'POST',headers:{'Content-Type':'application/json','X-Console-Token':'{{TOKEN}}'},body:JSON.stringify({sql, rol:document.getElementById('rol').value})})).json();
  for (const x of r.resultados){
    let h = `<div class="st">${esc(x.sql)}</div>`;
    if (!x.ok) h += `<div class="err">Error: ${esc(x.error)}</div>`;
    else if (x.columnas){
      h += '<table><tr>' + x.columnas.map(c=>`<th>${esc(c)}</th>`).join('') + '</tr>' +
        x.filas.map(f=>`<tr class="${resaltar && resaltar(f, x.columnas) ? 'hl' : ''}">` + f.map(v=> v===null?'<td class="null">NULL</td>':`<td class="${String(v).includes('\n')?'pre':''}">${esc(v)}</td>`).join('')+'</tr>').join('') + '</table>' +
        `<div class="info">(${x.filas.length} fila${x.filas.length===1?'':'s'})</div>`;
    } else h += `<div class="info">OK${x.afectadas>=0?` · ${x.afectadas} fila(s) afectada(s)`:''}</div>`;
    out.insertAdjacentHTML('beforeend', h);
  }
  document.getElementById('tx').textContent = r.en_transaccion ? '● transacción abierta' : '';
  out.scrollTop = out.scrollHeight;
}
document.getElementById('run').onclick = () => ejecutar();
ta.onkeydown = e => { if (e.key==='Enter' && e.ctrlKey){ e.preventDefault(); ejecutar(); } };
window.consola = { ejecutar, seccion, limpiar: () => out.innerHTML = '', rol: r => document.getElementById('rol').value = r };
</script></body></html>"""


def main() -> None:
    p = argparse.ArgumentParser(description="Consola SQL de SchedFlow")
    p.add_argument("--db", default="schedflow.db")
    p.add_argument("--port", type=int, default=8001)
    a = p.parse_args()
    import uvicorn
    uvicorn.run(crear(a.db, a.port), host="127.0.0.1", port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
