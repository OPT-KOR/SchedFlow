"""Bitácora de conversación: cada turno (y cada cosa que la voz oyó y descartó) en un JSONL, para analizar fallos reales.

Una línea por evento:
  {"tipo": "turno", "ts", "sesion", "texto", "antes": {flujo, estado}, "despues": {...}, "intent", "afd", "llm",
   "arbitro", "llm_flujo", "correcciones", "respuesta", "accion", "ms"}
  {"tipo": "voz", "ts", "sesion", "modo", "oido", "ignorado", "motivo", "activado"}

Es sólo local (logs/ está en .gitignore): incluye lo que dice el usuario, correos y nombres incluidos.
"""
from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path

FAIL_PREFIXES = ("No te entendí", "No entendí", "Sigo sin entender", "Necesito un «sí»", "No encontré",
                 "No pude", "no parece válido", "No reconocí", "No supe", "Esa fecha", "Ese horario no está")


class TurnLog:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def write(self, event: dict) -> None:
        event = {"ts": datetime.now().isoformat(timespec="seconds"), **event}
        line = json.dumps(event, ensure_ascii=False, default=str)
        with self._lock, self.path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")

    def read(self) -> list[dict]:
        if not self.path.exists():
            return []
        out = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return out


def looks_failed(e: dict) -> list[str]:
    """Señales de que algo salió mal en un evento (para `cli turnos --fallos`)."""
    why = []
    if e.get("tipo") == "voz":
        if e.get("ignorado") and e.get("motivo") == "sin_nombre" and len((e.get("oido") or "").split()) >= 2:
            why.append("¿no oyó «Jarvis»?")
        return why
    r = e.get("respuesta") or ""
    if any(p in r for p in FAIL_PREFIXES):
        why.append("respuesta de no-entendí/error")
    if (e.get("arbitro") or {}).get("accion") in ("NO_ENTENDIDO", "REFORMULAR"):
        why.append(f"árbitro {(e.get('arbitro') or {}).get('accion')}")
    if (e.get("llm_flujo") or {}).get("acto") in ("RUIDO", None) and e.get("llm_flujo"):
        why.append("el LLM no supo qué hacía el usuario")
    if e.get("correcciones"):
        why.append("palabras corregidas")
    if e.get("error"):
        why.append("excepción")
    return why


def fmt_event(e: dict) -> str:
    ts = (e.get("ts") or "")[11:19]
    if e.get("tipo") == "voz":
        tag = f"ignorado:{e.get('motivo')}" if e.get("ignorado") else ("con nombre" if e.get("activado") else "sin nombre")
        return f"{ts} [voz {e.get('modo')}] oyó «{e.get('oido')}» → {tag}"
    a, d = e.get("antes") or {}, e.get("despues") or {}
    llm = e.get("llm") or {}
    lf = e.get("llm_flujo") or {}
    bits = [f"intent={e.get('intent')}"]
    if llm:
        bits.append(f"llm={llm.get('intent')}({llm.get('conf')})")
    if lf:
        bits.append(f"llm_flujo={lf.get('acto')}({lf.get('conf')})")
    if e.get("arbitro"):
        bits.append(f"árbitro={e['arbitro'].get('accion')}")
    if e.get("correcciones"):
        bits.append("corr=" + ",".join(e["correcciones"]))
    resp = (e.get("respuesta") or "").replace("\n", " ⏎ ")
    return (f"{ts} {e.get('sesion')} [{a.get('flujo') or '-'}/{a.get('estado')} → {d.get('flujo') or '-'}/{d.get('estado')}] "
            f"{e.get('ms', '?')}ms\n   tú: «{e.get('texto')}»\n   {' '.join(bits)}\n   jarvis: {resp[:220]}")
