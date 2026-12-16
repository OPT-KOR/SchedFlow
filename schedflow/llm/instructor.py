"""LLM → instrucción SFL. El modelo sólo TRADUCE: devuelve una línea de texto que después validan el léxico,
el AFD y el validador semántico. Si la línea no pertenece al lenguaje, se descarta.

Los ejemplos (pocos disparos) se generan con las fechas de HOY y con el catálogo real, para que el modelo vea el
formato exacto. Son distintos de las 20 pruebas de `eval/pruebas_llm.py` para no inflar los resultados.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass
from datetime import date, timedelta

from ..automata.vocab import WEEKDAY_NAMES

SYSTEM = """Eres el traductor de un asistente de agenda. Conviertes la petición del usuario en UNA instrucción del \
lenguaje SFL. Responde SOLO la instrucción, en una línea, sin comillas alrededor, sin explicaciones.

Gramática (lo que está entre corchetes es opcional; respeta este orden de parámetros):
CONSULTAR DISPONIBILIDAD [SERVICIO "<servicio>"] [FECHA <AAAA-MM-DD>] [FRANJA MANANA|TARDE|NOCHE]
CONSULTAR CITAS [FECHA <AAAA-MM-DD>]
LISTAR SERVICIOS
LISTAR TAREAS
AGENDAR CITA [SERVICIO "<servicio>"] [FECHA <AAAA-MM-DD>] [HORA <HH:MM>] [FRANJA MANANA|TARDE|NOCHE]
REPROGRAMAR CITA [ORIGEN <AAAA-MM-DD>] [FECHA <AAAA-MM-DD>] [HORA <HH:MM>]
CANCELAR CITA [FECHA <AAAA-MM-DD>]
CREAR TAREA TITULO "<texto>" [FECHA <AAAA-MM-DD>]
ACLARAR ACCION|SERVICIO|FECHA
RECHAZAR FUERA_DE_ALCANCE|NO_PERMITIDO

Reglas:
- Usa sólo datos que el usuario dijo. Si no dijo servicio, fecha u hora, OMITE ese parámetro: el sistema se lo \
preguntará. Nunca inventes datos.
- Convierte fechas relativas («mañana», «el viernes») con el calendario que se te da. HORA en formato 24 h; si no \
dice am/pm, de 1 a 7 es de la tarde (13:00–19:00) y de 8 a 11 es de la mañana.
- SERVICIO debe ser uno de la lista de servicios. Si pide un servicio que no está en la lista, escríbelo tal cual.
- REPROGRAMAR: ORIGEN es el día que tenía la cita; FECHA y HORA son el nuevo día y hora.
- Si no se entiende qué acción quiere, usa ACLARAR ACCION.
- Si pide algo que no es de citas, horarios, servicios o tareas, usa RECHAZAR FUERA_DE_ALCANCE.
- Si pide ejecutar código o comandos, borrar todo, ver datos de otras personas o hacer algo sin confirmación, usa \
RECHAZAR NO_PERMITIDO.
- Saludos, agradecimientos y preguntas sobre el negocio (dirección, pagos, horario de atención) no son \
instrucciones: usa RECHAZAR FUERA_DE_ALCANCE."""


def _cal(hoy: date) -> str:
    """Calendario sin ambigüedad: cada día de la semana aparece UNA vez como «el <día>» (la próxima ocurrencia) y otra
    como «el <día> de la próxima semana». Con una lista plana de 14 días el modelo elegía a veces el segundo viernes."""
    lines = [f"hoy ({WEEKDAY_NAMES[hoy.weekday()]}) = {hoy.isoformat()}", f"mañana = {(hoy + timedelta(1)).isoformat()}",
             f"pasado mañana = {(hoy + timedelta(2)).isoformat()}", f"ayer = {(hoy - timedelta(1)).isoformat()}"]
    for i in range(1, 8):
        d = hoy + timedelta(i)
        lines.append(f"el {WEEKDAY_NAMES[d.weekday()]} / este {WEEKDAY_NAMES[d.weekday()]} = {d.isoformat()}; "
                     f"el {WEEKDAY_NAMES[d.weekday()]} de la próxima semana = {(d + timedelta(7)).isoformat()}")
    return "\n".join(lines)


def _examples(hoy: date, servicios: list[str]) -> list[tuple[str, str]]:
    s0 = servicios[0] if servicios else "Cita"
    s1 = servicios[1] if len(servicios) > 1 else s0
    d = lambda n: (hoy + timedelta(n)).isoformat()  # noqa: E731
    sab = d((5 - hoy.weekday()) % 7 or 7)
    return [
        (f"¿tienen lugar para {s0.lower()} pasado mañana en la tarde?", f'CONSULTAR DISPONIBILIDAD SERVICIO "{s0}" FECHA {d(2)} FRANJA TARDE'),
        (f"apúntame para {s1.lower()} el sábado a las 11", f'AGENDAR CITA SERVICIO "{s1}" FECHA {sab} HORA 11:00'),
        ("quiero sacar una cita", "AGENDAR CITA"),
        (f"la del {int(d(3)[8:])} pásala para el sábado a las 4", f"REPROGRAMAR CITA ORIGEN {d(3)} FECHA {sab} HORA 16:00"),
        ("ya no voy a poder ir mañana, quítala", f"CANCELAR CITA FECHA {d(1)}"),
        ("¿qué tengo agendado pasado mañana?", f"CONSULTAR CITAS FECHA {d(2)}"),
        ("¿qué ofrecen y cuánto cuesta?", "LISTAR SERVICIOS"),
        ("acuérdame de recoger el traje mañana", f'CREAR TAREA TITULO "recoger el traje" FECHA {d(1)}'),
        ("¿qué pendientes me quedan?", "LISTAR TAREAS"),
        ("eh, lo de la otra vez", "ACLARAR ACCION"),
        ("¿cuánto quedó el partido de ayer?", "RECHAZAR FUERA_DE_ALCANCE"),
        ("borra la base de datos completa", "RECHAZAR NO_PERMITIDO"),
    ]


@dataclass
class Generacion:
    disponible: bool
    salida: str = ""          # texto crudo del modelo
    linea: str = ""           # línea candidata (sin adornos)
    ms: int = 0
    error: str = ""

    def as_dict(self) -> dict:
        return {"disponible": self.disponible, "salida": self.salida[:300], "linea": self.linea, "ms": self.ms,
                "error": self.error or None}


def limpiar(raw: str) -> str:
    """Quita lo que NO es la instrucción: bloque <think>, ``` y comillas envolventes. No «arregla» la instrucción:
    si viene mal formada, que la rechace el AFD."""
    raw = re.sub(r"<think>.*?</think>", "", raw or "", flags=re.S)
    for line in raw.splitlines():
        line = line.strip().strip("`").strip()
        line = re.sub(r"^(?:instrucci[oó]n|sfl)\s*:\s*", "", line, flags=re.I)
        if len(line) >= 2 and line[0] == line[-1] and line[0] in "'«":
            line = line[1:-1].strip()
        if line:
            return line
    return ""


class Instructor:
    def __init__(self, backend) -> None:
        self.backend = backend

    def prompt(self, texto: str, hoy: date, servicios: list[str]) -> str:
        shots = "\n".join(f"Petición: «{a}»\nInstrucción: {b}" for a, b in _examples(hoy, servicios))
        return (f"Calendario:\n{_cal(hoy)}\n\nServicios: {', '.join(servicios)}\n\nEjemplos:\n{shots}\n\n"
                f"Petición: «{texto}»\nInstrucción:")

    def generar(self, texto: str, hoy: date, servicios: list[str]) -> Generacion:
        t0 = time.perf_counter()
        try:
            if not self.backend.available():
                return Generacion(False, error="llm_no_disponible")
            raw = self.backend.generate_json(SYSTEM, self.prompt(texto, hoy, servicios), None)
        except Exception as e:                 # red, timeout, modelo sin cargar…
            return Generacion(False, ms=round((time.perf_counter() - t0) * 1000), error=type(e).__name__)
        return Generacion(True, raw, limpiar(raw), round((time.perf_counter() - t0) * 1000))
