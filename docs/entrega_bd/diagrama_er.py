"""Genera el diagrama entidad-relación (SVG) leyendo el esquema real con PRAGMA table_info / foreign_key_list.

    python docs/entrega_bd/diagrama_er.py      →  docs/entrega_bd/diagrama_er.svg
"""
from __future__ import annotations

import html
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))
from schedflow.db.database import Database  # noqa: E402

W_BOX, ROW, HEAD = 300, 21, 30
# posición (x, y) de cada tabla relacionada; las independientes van en una franja abajo
POS = {
    "servicio_alias": (40, 40), "servicios": (420, 40), "recurso_servicio": (800, 60), "recursos": (1180, 40),
    "reglas_disponibilidad": (1560, 40), "excepciones_disponibilidad": (1560, 250), "eventos_locales": (1560, 460),
    "citas_recurrentes": (40, 330), "citas": (800, 300), "clientes": (420, 620), "lista_espera": (40, 640),
    "historial_citas": (1180, 560),
}
INDEP = ["perfil_negocio", "tareas", "outbox", "conversaciones", "bitacora_transiciones", "validaciones",
         "auditoria_herramientas"]
COL = {"head": "#0f766e", "indep": "#475569", "audit": "#9333ea"}


def main() -> None:
    db = Database()
    info = {t: db.all(f"PRAGMA table_info({t})") for t in list(POS) + INDEP}
    fks = {t: db.all(f"PRAGMA foreign_key_list({t})") for t in POS}
    uniq = {}
    for t in POS:
        u = set()
        for ix in db.all(f"PRAGMA index_list({t})"):
            if ix["unique"] and ix["origin"] == "u":
                u |= {c["name"] for c in db.all(f"PRAGMA index_info({ix['name']})")}
        uniq[t] = u
    out, links = [], []
    rowy = {}

    def caja(t, x, y, cols, color, compacta=False):
        fkcols = {f["from"] for f in fks.get(t, [])}
        h = HEAD + ROW * len(cols) + 8
        out.append(f'<g><rect x="{x}" y="{y}" width="{W_BOX}" height="{h}" rx="8" fill="#fff" stroke="{color}" stroke-width="1.6"/>'
                   f'<path d="M{x} {y+8} a8 8 0 0 1 8 -8 h{W_BOX-16} a8 8 0 0 1 8 8 v{HEAD-8} h-{W_BOX} z" fill="{color}"/>'
                   f'<text x="{x+12}" y="{y+20}" class="th">{html.escape(t)}</text>')
        for i, c in enumerate(cols):
            cy = y + HEAD + ROW * i + 15
            rowy[(t, c["name"])] = cy - 4
            tags = []
            if c["pk"]:
                tags.append(("PK", "#b45309"))
            if c["name"] in fkcols:
                tags.append(("FK", "#2563eb"))
            if c["name"] in uniq.get(t, ()):
                tags.append(("UQ", "#059669"))
            tx = x + 10
            for lab, col in tags:
                out.append(f'<text x="{tx}" y="{cy}" class="tag" fill="{col}">{lab}</text>')
                tx += 22
            nn = " NN" if c["notnull"] and not c["pk"] else ""
            out.append(f'<text x="{x+56}" y="{cy}" class="col"{' font-weight="600"' if c['pk'] else ''}>{html.escape(c["name"])}</text>'
                       f'<text x="{x+W_BOX-10}" y="{cy}" class="typ" text-anchor="end">{c["type"] or ""}{nn}</text>')
        out.append("</g>")
        return h

    for t, (x, y) in POS.items():
        caja(t, x, y, info[t], COL["audit"] if t == "historial_citas" else COL["head"])
    # relaciones: de la columna FK (muchos) a la PK referenciada (uno), curvas entre bordes laterales
    for t, lst in fks.items():
        for f in lst:
            a, b = POS[t], POS[f["table"]]
            y1, y2 = rowy[(t, f["from"])], rowy[(f["table"], f["to"])]
            if a[0] + W_BOX < b[0]:
                x1, x2, d1, d2 = a[0] + W_BOX, b[0], 1, -1
            elif b[0] + W_BOX < a[0]:
                x1, x2, d1, d2 = a[0], b[0] + W_BOX, -1, 1
            else:  # misma columna: sale y entra por la izquierda
                x1, x2, d1, d2 = a[0], b[0], -1, -1
            n = len(links) // 3
            k = 40 + (n % 4) * 12
            links.append(f'<path d="M{x1} {y1} C{x1 + d1*k} {y1} {x2 + d2*k} {y2} {x2} {y2}" class="rel"/>')
            # pata de gallo (muchos) en el lado FK y barra doble (uno) en el lado PK
            links.append(f'<path d="M{x1 + d1*14} {y1} L{x1} {y1-7} M{x1 + d1*14} {y1} L{x1} {y1+7} M{x1+d1*14} {y1-7} V{y1+7}" class="cf"/>')
            links.append(f'<path d="M{x2 + d2*8} {y2-7} V{y2+7} M{x2 + d2*13} {y2-7} V{y2+7}" class="cf"/>')
    # franja de tablas independientes (sin llaves foráneas): sólo nombre y PK
    y0 = 870
    out.append(f'<text x="40" y="{y0-14}" class="sec">Tablas sin relaciones (configuración, tareas, correo saliente y bitácoras del agente)</text>')
    for i, t in enumerate(INDEP):
        x = 40 + i * 262
        cols = info[t]
        h = HEAD + 26
        out.append(f'<rect x="{x}" y="{y0}" width="246" height="{h}" rx="8" fill="#fff" stroke="{COL["indep"]}" stroke-width="1.4"/>'
                   f'<path d="M{x} {y0+8} a8 8 0 0 1 8 -8 h230 a8 8 0 0 1 8 8 v{HEAD-8} h-246 z" fill="{COL["indep"]}"/>'
                   f'<text x="{x+10}" y="{y0+20}" class="th">{t}</text>'
                   f'<text x="{x+10}" y="{y0+HEAD+17}" class="typ">{len(cols)} columnas · PK {cols[[c["pk"] for c in cols].index(1)]["name"]}</text>')
    leyenda = ('<g transform="translate(40, 968)"><text class="typ" y="0">'
               '<tspan fill="#b45309" font-weight="700">PK</tspan> llave primaria   '
               '<tspan fill="#2563eb" font-weight="700">FK</tspan> llave foránea   '
               '<tspan fill="#059669" font-weight="700">UQ</tspan> única   NN no nulo   '
               '—— relación uno (‖) a muchos (pata de gallo)   '
               '<tspan fill="#9333ea" font-weight="700">■</tspan> llenada por disparadores</text></g>')
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1900 990" width="1900" height="990" font-family="Segoe UI, system-ui, sans-serif">'
           '<style>.th{fill:#fff;font-weight:700;font-size:15px}.col{font-size:13px;fill:#1c2733}.typ{font-size:11.5px;fill:#64748b}'
           '.tag{font-size:10.5px;font-weight:700}.rel{fill:none;stroke:#64748b;stroke-width:1.5}.cf{fill:none;stroke:#334155;stroke-width:1.5}'
           '.sec{font-size:14px;font-weight:600;fill:#334155}</style>'
           '<rect width="1900" height="990" fill="#f8fafc"/>' + "".join(links) + "".join(out) + leyenda + '</svg>')
    dest = Path(__file__).with_name("diagrama_er.svg")
    dest.write_text(svg, encoding="utf-8")
    print(dest)


if __name__ == "__main__":
    main()
