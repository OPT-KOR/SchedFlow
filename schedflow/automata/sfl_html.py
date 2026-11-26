"""Genera docs/estados_sfl.html: el AFD de SFL tal como lo construye `build_dfa` (no un dibujo a mano).

    python -m schedflow.automata.sfl_html            # → docs/estados_sfl.html y docs/grafo_sfl.html (sfl_grafo.py)

La página trae los diagramas por comando (Mermaid), la tabla de transiciones completa y un probador que
recorre la MISMA tabla delta exportada a JSON, para la presentación.
"""
from __future__ import annotations

import html
import json
import sys
from pathlib import Path

from schedflow.automata import sfl

SALIDA = Path(__file__).resolve().parents[2] / "docs" / "estados_sfl.html"


def _datos(afd: sfl.AFD) -> dict:
    return {
        "inicial": afd.inicial,
        "aceptacion": {q: c.clave for q, c in afd.aceptacion.items()},
        "delta": {f"{s}|{sym}": d for (s, sym), d in afd.delta.items()},
        "etiqueta": afd.etiqueta,
        "categoria": sfl.CATEGORIA,
    }


def generar(afd: sfl.AFD = sfl.DFA) -> str:
    e = html.escape
    claves = list(dict.fromkeys(c.clave for c in sfl.COMANDOS))
    tabs = "".join(f'<button class="tab" data-i="{i}">{e(k)}</button>' for i, k in enumerate(claves))
    diagramas = "".join(
        f'<div class="diag" data-i="{i}"><pre class="mermaid">{e(sfl.mermaid(afd, solo=k))}</pre></div>'
        for i, k in enumerate(claves))
    filas = "".join(
        f"<tr><td>{s}</td><td>{e(lab)}</td><td><code>{e(sym)}</code></td><td>{d}"
        f"{' ✓' if d in afd.aceptacion else ''}</td></tr>"
        for s, lab, sym, d in sfl.tabla_transiciones(afd))
    comandos = "".join(
        f"<tr><td><code>{e(c.clave)}</code></td><td>{e(' '.join('[' + (p.clave or '') + ' ' + '|'.join(p.valores) + ']' if not p.requerido else (p.clave or '') + ' ' + '|'.join(p.valores) for p in c.params))}</td>"
        f"<td>{c.tipo}</td><td>{e(c.herramienta or '—')}</td><td>{'sí' if c.confirma else 'no'}</td></tr>"
        for c in sfl.COMANDOS)
    stats = (len(afd.estados), len(afd.delta), len(afd.alfabeto), len(afd.aceptacion))
    return PLANTILLA.format(
        estados=stats[0], transiciones=stats[1], simbolos=stats[2], aceptacion=stats[3],
        tabs=tabs, diagramas=diagramas, filas=filas, comandos=comandos,
        datos=json.dumps(_datos(afd), ensure_ascii=False))


PLANTILLA = """<!doctype html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Estados de SchedFlow</title>
<style>
:root{{--bg:#fafaf9;--fg:#1c1917;--muted:#57534e;--line:#d6d3d1;--card:#fff;--acc:#0f766e;--ok:#15803d;--err:#b91c1c}}
@media (prefers-color-scheme:dark){{:root:not([data-theme=light]){{--bg:#1c1917;--fg:#f5f5f4;--muted:#a8a29e;--line:#44403c;--card:#292524;--acc:#2dd4bf;--ok:#4ade80;--err:#f87171}}}}
body{{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,sans-serif}}
main{{max-width:1100px;margin:auto;padding:24px 16px}}
h1{{margin:0 0 4px}} h2{{margin-top:32px;border-bottom:1px solid var(--line);padding-bottom:4px}}
.sub{{color:var(--muted);margin:0 0 16px}}
.stats{{display:flex;gap:12px;flex-wrap:wrap}} .stat{{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:8px 14px}}
.stat b{{font-size:22px;display:block}}
.tabs{{display:flex;flex-wrap:wrap;gap:6px;margin:12px 0}}
.tab{{border:1px solid var(--line);background:var(--card);color:var(--fg);border-radius:6px;padding:4px 10px;cursor:pointer;font:inherit;font-size:13px}}
.tab.on{{background:var(--acc);color:var(--bg);border-color:var(--acc)}}
.diag{{display:none;background:#fff;border:1px solid var(--line);border-radius:8px;padding:8px;overflow-x:auto}} .diag.on{{display:block}}
table{{border-collapse:collapse;width:100%;font-size:13px}} th,td{{border-bottom:1px solid var(--line);padding:4px 8px;text-align:left;vertical-align:top}}
.scroll{{max-height:480px;overflow:auto;border:1px solid var(--line);border-radius:8px}}
.wide{{overflow-x:auto}}
input{{width:100%;box-sizing:border-box;font:14px ui-monospace,monospace;padding:8px;border:1px solid var(--line);border-radius:6px;background:var(--card);color:var(--fg)}}
#res{{font:13px ui-monospace,monospace;white-space:pre-wrap;margin-top:8px}} .ok{{color:var(--ok)}} .err{{color:var(--err)}}
.ej{{font:12px ui-monospace,monospace;cursor:pointer;color:var(--acc);margin-right:10px;text-decoration:underline}}
</style></head><body><main>
<h1>Estados de SchedFlow</h1>
<p class="sub">AFD del lenguaje de instrucciones SFL, generado desde la gramática en <code>schedflow/automata/sfl.py</code>
(<code>python -m schedflow.automata.sfl_html</code>). El LLM propone una línea SFL; este autómata la acepta o la rechaza.
<b><a href="grafo_sfl.html">→ Grafo completo interactivo</a></b> (animar instrucciones y elegir el camino).</p>
<div class="stats"><div class="stat"><b>{estados}</b>estados</div><div class="stat"><b>{transiciones}</b>transiciones</div>
<div class="stat"><b>{simbolos}</b>símbolos</div><div class="stat"><b>{aceptacion}</b>de aceptación</div></div>

<h2>Probar una instrucción</h2>
<input id="in" value='AGENDAR CITA SERVICIO "Reunión" FECHA 2026-11-27 HORA 16:00' spellcheck="false">
<div style="margin-top:6px">
<span class="ej">CANCELAR CITA FECHA 2026-11-24</span><span class="ej">CANCELAR CITA FECHA</span>
<span class="ej">AGENDAR CITA HORA 16:00 FECHA 2026-11-27</span><span class="ej">BORRAR TODO</span><span class="ej">RECHAZAR NO_PERMITIDO</span></div>
<div id="res"></div>

<h2>Diagrama por comando</h2>
<div class="tabs">{tabs}</div>{diagramas}

<h2>Comandos</h2>
<div class="wide"><table><tr><th>Comando</th><th>Parámetros (orden fijo)</th><th>Tipo</th><th>Herramienta</th><th>Pide «sí»</th></tr>{comandos}</table></div>

<h2>Tabla de transiciones δ</h2>
<p class="sub">✓ = el destino es estado de aceptación. Cualquier par (estado, símbolo) que no aparezca es error de sintaxis.</p>
<div class="scroll"><table><tr><th>Estado</th><th>Significado</th><th>Símbolo</th><th>Destino</th></tr>{filas}</table></div>
</main>
<script src="https://cdn.jsdelivr.net/npm/mermaid@10.9.1/dist/mermaid.min.js"
 integrity="sha384-rA5d3VpzYM6TxwVBgu7Eh6HEnCMu8TxWN/58PWLhBYxbURpArger61EJilHqwmP+" crossorigin="anonymous"></script>
<script>
const D={datos};
// léxico: mismas expresiones que TOKEN_SPEC en sfl.py
const RE=/(\\d{{4}}-\\d{{2}}-\\d{{2}})|(\\d{{2}}:\\d{{2}})|("(?:[^"\\\\\\n]|\\\\.)*")|([A-Z][A-Z_]*)|([ \\t]+)|(.)/gy;
function lex(t){{const out=[];RE.lastIndex=0;let m;
  while(RE.lastIndex<t.length&&(m=RE.exec(t))){{
    if(m[1])out.push(['<fecha>',m[1]]);else if(m[2])out.push(['<hora>',m[2]]);
    else if(m[3]){{if(m[3].length<=2)throw'léxico: cadena_vacia';out.push(['<cadena>',m[3]])}}
    else if(m[4]){{if(!(m[4] in D.categoria))throw'léxico: palabra_desconocida «'+m[4]+'»';out.push([m[4],m[4]])}}
    else if(m[6])throw'léxico: caracter_invalido «'+m[6]+'» en la posición '+(RE.lastIndex-1);}}
  if(!out.length)throw'léxico: instruccion_vacia';return out}}
function esperados(q){{return Object.keys(D.delta).filter(k=>k.startsWith(q+'|')).map(k=>k.split('|')[1])}}
function probar(){{const t=document.getElementById('in').value.trim(),r=document.getElementById('res');
  let toks;try{{toks=lex(t)}}catch(e){{r.innerHTML='<span class="err">✘ '+e+'</span>';return}}
  let q=D.inicial,path=[q];
  for(const [s] of toks){{const n=D.delta[q+'|'+s];
    if(!n){{r.innerHTML=path.join(' → ')+'\\n<span class="err">✘ sintáctico: token_inesperado «'+s+'» en '+q+' ('+D.etiqueta[q]+')\\n  se esperaba: '+esperados(q).join(', ')+'</span>';return}}
    q=n;path.push(q)}}
  if(!(q in D.aceptacion)){{r.innerHTML=path.join(' → ')+'\\n<span class="err">✘ sintáctico: instruccion_incompleta en '+q+'\\n  se esperaba: '+esperados(q).join(', ')+'</span>';return}}
  r.innerHTML=path.join(' → ')+'\\n<span class="ok">✔ aceptada: '+D.aceptacion[q]+'</span>'}}
document.getElementById('in').addEventListener('input',probar);
document.querySelectorAll('.ej').forEach(s=>s.onclick=()=>{{document.getElementById('in').value=s.textContent;probar()}});
probar();
const tabs=[...document.querySelectorAll('.tab')],ds=[...document.querySelectorAll('.diag')];
function show(i){{tabs.forEach((t,j)=>t.classList.toggle('on',i==j));ds.forEach((d,j)=>d.classList.toggle('on',i==j));
  const pre=ds[i].querySelector('pre.mermaid');if(window.mermaid&&!pre.dataset.processed)mermaid.run({{nodes:[pre]}})}}
tabs.forEach((t,i)=>t.onclick=()=>show(i));
if(window.mermaid){{mermaid.initialize({{startOnLoad:false,theme:'default'}})}}
show(4);
</script></body></html>
"""


def main() -> None:
    from schedflow.automata import sfl_grafo
    SALIDA.parent.mkdir(parents=True, exist_ok=True)
    SALIDA.write_text(generar(), encoding="utf-8")
    grafo = SALIDA.with_name("grafo_sfl.html")
    grafo.write_text(sfl_grafo.generar(), encoding="utf-8")
    sys.stdout.write(f"{SALIDA}\n{grafo}\n")


if __name__ == "__main__":
    main()
