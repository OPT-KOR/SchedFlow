"""Máquinas de estados finitos (FSM) del flujo de conversación (RF-04).

Cada flujo (agendar, reprogramar, cancelar, ...) se describe con un `FlowSpec` y la tabla
de transiciones (estado, evento) → estado se genera a partir de él. Nadie "salta" estados:
`step()` rechaza (y registra) cualquier transición que no esté en la tabla.

Estados:  INICIO, PEDIR_<slot>*, ELEGIR_HORARIO, CONFIRMACION, EJECUTANDO,
          FIN_OK, FIN_ABORTADO, FIN_ERROR
Eventos:  COMPLETO, FALTA_<slot>, DATO_INVALIDO, AFIRMAR, NEGAR, OK, FALLO, NO_DISPONIBLE, ABORTAR
"""
from __future__ import annotations

from dataclasses import dataclass, field

FINALS = frozenset({"FIN_OK", "FIN_ABORTADO", "FIN_ERROR"})


@dataclass(frozen=True)
class FlowSpec:
    name: str
    required: tuple[str, ...]
    optional: tuple[str, ...] = ()
    confirm: bool = True              # las escrituras de alto impacto exigen confirmación
    write_tool: str | None = None
    read_tool: str | None = None
    offers_alternatives: bool = False  # puede pasar por ELEGIR_HORARIO si el horario no está libre


@dataclass
class Transition:
    flow: str
    source: str
    event: str
    target: str
    valid: bool = True


class FlowFSM:
    def __init__(self, spec: FlowSpec) -> None:
        self.spec = spec
        self.table = self._build()

    def _build(self) -> dict[tuple[str, str], str]:
        sp, t = self.spec, {}
        ask = [f"PEDIR_{s.upper()}" for s in sp.required]
        slot_states = ["INICIO", *(["CONFIRMACION"] if sp.confirm else []), *ask] + (["ELEGIR_HORARIO"] if sp.offers_alternatives else [])
        done = "CONFIRMACION" if sp.confirm else "EJECUTANDO"
        for st in slot_states:
            for s in sp.required:
                t[(st, f"FALTA_{s}")] = f"PEDIR_{s.upper()}"
            t[(st, "COMPLETO")] = done
        for a in ask:
            t[(a, "DATO_INVALIDO")] = a
        if sp.confirm:
            t[("CONFIRMACION", "AFIRMAR")] = "EJECUTANDO"
            t[("CONFIRMACION", "NEGAR")] = "FIN_ABORTADO"
        t[("EJECUTANDO", "OK")] = "FIN_OK"
        t[("EJECUTANDO", "FALLO")] = "FIN_ERROR"
        if sp.offers_alternatives:
            # NO_DISPONIBLE: o bien la comprobación previa, o bien la carrera al ejecutar
            for st in slot_states + ["EJECUTANDO"]:
                t[(st, "NO_DISPONIBLE")] = "ELEGIR_HORARIO"
            t[("ELEGIR_HORARIO", "NEGAR")] = "FIN_ABORTADO"
        for st in {s for s, _ in t} | set(t.values()):
            if st not in FINALS:
                t[(st, "ABORTAR")] = "FIN_ABORTADO"
        return t

    @property
    def states(self) -> list[str]:
        return sorted({s for s, _ in self.table} | set(self.table.values()))

    def event_for(self, missing: list[str]) -> str:
        for s in self.spec.required:
            if s in missing:
                return f"FALTA_{s}"
        return "COMPLETO"

    def step(self, state: str, event: str) -> Transition:
        target = self.table.get((state, event))
        if target is None:
            return Transition(self.spec.name, state, event, state, valid=False)
        return Transition(self.spec.name, state, event, target)

    def validate(self) -> list[str]:
        problems: list[str] = []
        seen, stack = {"INICIO"}, ["INICIO"]
        while stack:
            s = stack.pop()
            for (a, _), b in self.table.items():
                if a == s and b not in seen:
                    seen.add(b)
                    stack.append(b)
        for s in self.states:
            if s not in seen:
                problems.append(f"inalcanzable:{s}")
            if s not in FINALS and not any(a == s for a, _ in self.table):
                problems.append(f"sin_salida:{s}")
        if not (FINALS & seen):
            problems.append("sin_final_alcanzable")
        return problems

    def to_mermaid(self) -> str:
        lines = ["stateDiagram-v2", "    [*] --> INICIO"]
        for (a, e), b in sorted(self.table.items()):
            if e == "ABORTAR":
                continue
            lines.append(f"    {a} --> {b}: {e}")
        lines.append("    note right of INICIO: ABORTAR (/reset) lleva cualquier estado a FIN_ABORTADO")
        return "\n".join(lines)


def build_flows(client_fields: tuple[str, ...] = ("nombre", "correo"), motivo: bool = False) -> dict[str, FlowFSM]:
    """`motivo`: agenda genérica («Cita», «Reunión»…): además del servicio se pide de qué es («con el dentista»)."""
    cf = tuple(client_fields)
    specs = [
        # agenda genérica: también cuánto dura, para apartar de la hora de inicio a la de fin (Google o local)
        FlowSpec("agendar", ("servicio",) + (("motivo",) if motivo else ()) + ("fecha", "hora")
                 + (("duracion",) if motivo else ()) + cf,
                 ("recurso", "recurrencia"), True, "crear_cita", None, True),
        FlowSpec("reprogramar", ("identificador", "cita_id", "fecha", "hora"), (),
                 True, "reprogramar_cita", "listar_citas", True),
        FlowSpec("cancelar", ("identificador", "cita_id"), (), True, "cancelar_cita", "listar_citas"),
        FlowSpec("consultar_citas", ("identificador",), (), False, None, "listar_citas"),
        FlowSpec("consultar_disp", ("servicio", "fecha"), ("hora",), False, None, "consultar_disponibilidad"),
        FlowSpec("tarea", ("titulo", "vence"), ("fecha",), False, "crear_tarea"),   # vence = fecha o «sin fecha»
        FlowSpec("borrar_tarea", ("tarea_ids",), (), True, "eliminar_tarea", "listar_tareas"),
        # «mueve la tarea 3 al domingo», «cámbiale el nombre a la del pan»: bajo impacto, se ejecuta y se informa
        FlowSpec("editar_tarea", ("tarea_ids", "cambio"), (), False, "editar_tarea", "listar_tareas"),
        FlowSpec("lista_espera", ("servicio", "fecha") + cf, (), False, "agregar_lista_espera"),
        # «despeja mi agenda de mañana»: cancela varias citas y borra tareas de golpe → siempre con confirmación
        FlowSpec("despejar", ("objetivo",), (), True, "despejar_agenda", "listar_citas"),
    ]
    return {s.name: FlowFSM(s) for s in specs}


# ---------------------------------------------------------------- FSM de tareas
TASK_STATES = ("TODO", "IN_PROGRESS", "REVIEW", "DONE")
TASK_EVENTS = {
    ("TODO", "iniciar"): "IN_PROGRESS",
    ("IN_PROGRESS", "revisar"): "REVIEW",
    ("REVIEW", "aprobar"): "DONE",
    ("REVIEW", "rechazar"): "IN_PROGRESS",
    ("DONE", "reabrir"): "TODO",
}
TASK_ALIASES = {  # texto del usuario → estado destino
    "todo": "TODO", "pendiente": "TODO", "por_hacer": "TODO",
    "in_progress": "IN_PROGRESS", "en_progreso": "IN_PROGRESS", "progreso": "IN_PROGRESS", "haciendo": "IN_PROGRESS",
    "review": "REVIEW", "revision": "REVIEW", "en_revision": "REVIEW",
    "done": "DONE", "hecho": "DONE", "hecha": "DONE", "listo": "DONE", "terminado": "DONE", "terminada": "DONE",
}


def task_transition(current: str, target: str) -> tuple[bool, str]:
    """¿Se puede pasar de `current` a `target`? Devuelve (ok, evento | mensaje)."""
    for (src, ev), dst in TASK_EVENTS.items():
        if src == current and dst == target:
            return True, ev
    nxt = sorted({dst for (src, _), dst in TASK_EVENTS.items() if src == current})
    return False, f"desde {current} sólo puedes pasar a: {', '.join(nxt) or 'ninguno'}"
