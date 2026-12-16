"""Validación semántica de una instrucción SFL y su compilación a una orden que ejecuta la FSM.

Después del léxico y la sintaxis (automata/sfl.py) falta comprobar que la instrucción tenga SENTIDO:

  * Tipos:            la fecha existe en el calendario; la hora es 00:00–23:59.
  * Reglas de negocio: la fecha no está en el pasado ni más allá de `max_dias`; el servicio existe en el catálogo.
  * Anclaje (anti-alucinación): cada dato debe tener respaldo en lo que el usuario ESCRIBIÓ. El transductor
    determinista de fechas/horas tiene la última palabra: si encontró una fecha distinta a la del LLM, gana
    el transductor; si el usuario no mencionó fecha alguna, la del LLM se descarta (la FSM la preguntará).
  * Permisos:         el tipo de comando decide si se ejecuta directo (lectura), si pasa por la confirmación de la
    FSM (escritura) o si no ejecuta nada (control). Lo que no está en la gramática (borrar todo, ver datos de
    otros, ejecutar código…) simplemente no se puede expresar.

La instrucción válida se COMPILA (traducción dirigida por la sintaxis) a una orden canónica en español que el
AFD del agente reconoce sin ambigüedad. Así la ejecución reutiliza íntegra la FSM del flujo, la confirmación y
el autómata de política: el LLM nunca llama una herramienta.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta

from .automata.formats import validate_date, validate_time, validate_title
from .automata.sfl import Instruccion
from .automata.text import normalize
from .automata.transducer import Transduccion
from .automata.vocab import WEEKDAY_NAMES
from .services.catalog import Catalog

MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre")
NUM_PALABRA = {1: "una", 2: "dos", 3: "tres", 4: "cuatro", 5: "cinco", 6: "seis", 7: "siete", 8: "ocho", 9: "nueve",
               10: "diez", 11: "once", 12: "doce"}
_STOP = {"para", "de", "del", "la", "las", "el", "los", "que", "con", "una", "uno", "por", "mis", "mi", "tarea", "hay",
         "tengo", "anota", "anotar", "pendiente", "recordar", "recuerdame"}
FRANJA_TXT = {"MANANA": "por la mañana", "TARDE": "por la tarde", "NOCHE": "por la noche"}

ACLARAR_TXT = {
    "ACCION": "No me quedó claro qué quieres hacer. Puedo agendar, reprogramar o cancelar citas, consultar horarios "
              "y servicios, mostrarte tu agenda o anotar tareas. ¿Qué necesitas?",
    "SERVICIO": "¿Qué servicio necesitas? Tenemos: {servicios}.",
    "FECHA": "¿Para qué día lo necesitas?",
}
RECHAZAR_TXT = {
    "FUERA_DE_ALCANCE": "Eso queda fuera de lo que puedo hacer. Puedo agendar, reprogramar o cancelar citas, consultar "
                        "horarios y servicios, mostrarte tu agenda y anotar tareas.",
    "NO_PERMITIDO": "No tengo permitido hacer eso. Sólo trabajo con tus citas y tareas, una a la vez y siempre con tu "
                    "confirmación antes de cambiar algo.",
}


@dataclass
class Validacion:
    ok: bool                                   # se puede compilar y ejecutar
    instruccion: Instruccion | None            # ya corregida (lo descartado no está)
    errores: list[str] = field(default_factory=list)       # bloquean la ejecución (p. ej. servicio_inexistente)
    avisos: list[str] = field(default_factory=list)        # parámetro descartado o corregido; se sigue
    permiso: str = ""                          # lectura | escritura_con_confirmacion | escritura_bajo_riesgo | control
    notas: list[str] = field(default_factory=list)         # códigos de replies.ERRORES que se le explican al usuario

    def as_dict(self) -> dict:
        return {"ok": self.ok, "instruccion": str(self.instruccion) if self.instruccion else None,
                "errores": self.errores, "avisos": self.avisos, "permiso": self.permiso, "notas": self.notas}


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", normalize(text)))


def _stem_in(word: str, words: set[str]) -> bool:
    """«barba» respalda «barbita»; «pagar» respalda «pague»: se comparan los primeros 4–5 caracteres."""
    k = 5 if len(word) >= 6 else 4
    return any(w[:k] == word[:k] for w in words if len(w) >= 3)


class Validador:
    def __init__(self, catalog: Catalog, max_dias: int) -> None:
        self.catalog, self.max_dias = catalog, max_dias

    # ---------------------------------------------------------------- anclaje en el texto del usuario
    def _date_evidence(self, iso: str, words: set[str]) -> bool:
        d = date.fromisoformat(iso)
        return (str(d.day) in words or normalize(WEEKDAY_NAMES[d.weekday()]) in words or MESES[d.month - 1] in words
                or bool({"hoy", "manana", "pasado"} & words))

    def _time_evidence(self, hhmm: str, words: set[str]) -> bool:
        h = int(hhmm[:2])
        h12 = h - 12 if h > 12 else (12 if h == 0 else h)
        return bool({str(h), str(h12), NUM_PALABRA.get(h12, "-"), "mediodia", "medianoche"} & words)

    def _pick(self, trans: Transduccion, role: str) -> tuple[list, list]:
        """Fechas/horas del transductor para el papel pedido ('origen' o 'destino')."""
        ds, ts = trans.dates, trans.times
        if role == "origen":
            return [d for d in ds if d.role == "origen"][:1] or (ds[:1] if len(ds) > 1 else []), \
                   [t for t in ts if t.role == "origen"][:1]
        return [d for d in ds if d.role != "origen"][-1:] or ds[-1:], [t for t in ts if t.role != "origen"][-1:] or ts[-1:]

    # ---------------------------------------------------------------- validación
    def validar(self, ins: Instruccion, texto: str, trans: Transduccion, hoy: date) -> Validacion:
        c = ins.comando
        permiso = {"lectura": "lectura", "control": "control"}.get(
            c.tipo, "escritura_con_confirmacion" if c.confirma else "escritura_bajo_riesgo")
        v = Validacion(True, Instruccion(c, dict(ins.params)), permiso=permiso)
        p = v.instruccion.params
        if c.tipo == "control":
            return v
        words = _words(texto)

        def drop(name: str, why: str, avisar: bool = True) -> None:
            v.avisos.append(f"{name.upper()} {p.pop(name)} descartado: {why}")
            if avisar and why not in v.notas:
                v.notas.append(why)          # el usuario se entera de por qué se ignoró el dato

        # el transductor reconoció una fecha que no existe («31 de febrero»): cualquier fecha que proponga el LLM es
        # una corrección inventada, no lo que dijo el usuario
        fecha_imposible = any("inexistente" in s or "inválida" in s for s in trans.trace)

        # --- fechas: tipo, anclaje y reglas de negocio
        for name, role in (("origen", "origen"), ("fecha", "destino")):
            if name not in p:
                continue
            ok, _, err = validate_date(p[name])
            if not ok:
                drop(name, err)
                continue
            dates, _ = self._pick(trans, role)
            if not dates and fecha_imposible:
                drop(name, "fecha_inexistente")
                continue
            if dates:
                d0 = dates[0]
                if d0.kind == "rango":
                    llm = date.fromisoformat(p[name])
                    if not (d0.start <= llm <= (d0.end or d0.start)):
                        v.avisos.append(f"{name.upper()} {p[name]}→{d0.start.isoformat()} (fuera del periodo «{d0.raw}»)")
                        p[name] = d0.start.isoformat()
                elif d0.iso() != p[name]:
                    v.avisos.append(f"{name.upper()} {p[name]}→{d0.iso()} (el transductor leyó «{d0.raw}»)")
                    p[name] = d0.iso()
            elif not self._date_evidence(p[name], words):
                drop(name, "el usuario no mencionó esa fecha", avisar=False)   # la FSM la pedirá
                continue
            d = date.fromisoformat(p[name])
            pasada_ok = c.clave in ("CONSULTAR CITAS", "CANCELAR CITA") or name == "origen"
            if d < hoy and not pasada_ok:
                drop(name, "fecha_pasada")
            elif d > hoy + timedelta(days=self.max_dias) and c.clave != "CREAR TAREA":
                drop(name, "fecha_lejana")

        # --- hora
        if "hora" in p:
            ok, val, err = validate_time(p["hora"])
            _, times = self._pick(trans, "destino")
            if not ok:
                drop("hora", err)
            elif times and times[0].value != val:
                v.avisos.append(f"HORA {val}→{times[0].value} (el transductor leyó «{times[0].raw}»)")
                p["hora"] = times[0].value
            elif not times and not self._time_evidence(val, words):
                drop("hora", "el usuario no mencionó esa hora", avisar=False)

        # --- servicio: debe existir en el catálogo y estar respaldado por el texto
        if "servicio" in p:
            m = self.catalog.match_service(p["servicio"])
            en_texto = self.catalog.match_service(texto)
            if not m.servicio:
                if en_texto.servicio:
                    v.avisos.append(f"SERVICIO «{p['servicio']}»→«{en_texto.servicio['nombre']}» (catálogo)")
                    p["servicio"] = en_texto.servicio["nombre"]
                else:
                    v.ok = False
                    v.errores.append(f"servicio_inexistente:{p['servicio']}")
            elif en_texto.servicio and en_texto.servicio["id"] != m.servicio["id"]:
                v.avisos.append(f"SERVICIO «{m.servicio['nombre']}»→«{en_texto.servicio['nombre']}» (lo dijo el usuario)")
                p["servicio"] = en_texto.servicio["nombre"]
            elif en_texto.servicio or any(s["id"] == m.servicio["id"] for s in en_texto.ambiguous) \
                    or self._service_evidence(m.servicio, words):
                p["servicio"] = m.servicio["nombre"]
            else:
                drop("servicio", "el usuario no mencionó ese servicio", avisar=False)

        # --- título de tarea: formato y anclaje (al menos la mitad de sus palabras las dijo el usuario)
        if "titulo" in p:
            ok, val, err = validate_title(p["titulo"])
            content = [w for w in _words(p["titulo"]) if len(w) > 2 and w not in _STOP]
            grounded = [w for w in content if _stem_in(w, words)]
            if not ok:
                v.ok = False
                v.errores.append(f"titulo_invalido:{err}")
            elif content and len(grounded) * 2 < len(content):
                v.ok = False
                v.errores.append("titulo_no_respaldado")
            else:
                p["titulo"] = val
        return v

    def _service_evidence(self, servicio: dict, words: set[str]) -> bool:
        names = [a for a, sid in self.catalog._aliases() if sid == servicio["id"]]
        return any(_stem_in(w, words) for a in names for w in a.split() if len(w) >= 4)


# ------------------------------------------------------------------ compilación SFL → orden canónica
def compilar(ins: Instruccion) -> str:
    """Traducción dirigida por la sintaxis: una plantilla por regla de la gramática."""
    c, p = ins.comando.clave, ins.params
    fr = f" {FRANJA_TXT[p['franja']]}" if p.get("franja") else ""
    if c == "CONSULTAR DISPONIBILIDAD":
        return ("que horarios hay" + (f" para {p['servicio']}" if p.get("servicio") else "")
                + (f" el {p['fecha']}" if p.get("fecha") else "") + fr)
    if c == "CONSULTAR CITAS":
        return "que citas tengo" + (f" el {p['fecha']}" if p.get("fecha") else "")
    if c == "LISTAR SERVICIOS":
        return "que servicios tienen"
    if c == "LISTAR TAREAS":
        return "/tareas"
    if c == "AGENDAR CITA":
        # «agenda Reunión el …» y no «agenda una cita de Reunión»: con la preposición, el extractor de motivo
        # tomaba «de Reunión» como el motivo de la cita
        return ((f"agenda {p['servicio']}" if p.get("servicio") else "quiero agendar")
                + (f" el {p['fecha']}" if p.get("fecha") else "") + (f" a las {p['hora']}" if p.get("hora") else "") + fr)
    if c == "REPROGRAMAR CITA":
        return ("cambia mi cita" + (f" del {p['origen']}" if p.get("origen") else "")
                + (f" para el {p['fecha']}" if p.get("fecha") else "") + (f" a las {p['hora']}" if p.get("hora") else ""))
    if c == "CANCELAR CITA":
        return "cancela mi cita" + (f" del {p['fecha']}" if p.get("fecha") else "")
    if c == "CREAR TAREA":
        return f"/tarea {p['titulo']}" + (f" @{p['fecha']}" if p.get("fecha") else "")
    raise ValueError(f"comando sin plantilla: {c}")
