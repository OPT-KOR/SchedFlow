"""Autómata de políticas de escritura.

Estados: BLOQUEADO ⇄ AUTORIZADO. Sólo la FSM del flujo puede autorizar (tras CONFIRMACION +
AFIRMAR, o bajo riesgo). La autorización se liga por hash a (acción, argumentos): si el modelo
o el código intentan ejecutar otra cosa, o la misma dos veces, el autómata la bloquea.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

READ_TOOLS = frozenset({
    "obtener_hora", "listar_servicios", "consultar_disponibilidad", "buscar_horarios",
    "listar_citas", "listar_tareas",
})
WRITE_TOOLS = frozenset({
    "crear_cita", "crear_cita_recurrente", "reprogramar_cita", "cancelar_cita", "crear_tarea",
    "actualizar_estado_tarea", "eliminar_tarea", "agregar_lista_espera", "enviar_correo", "reprogramar_lote",
    "despejar_agenda", "abrir", "buscar_web", "reproducir_musica", "editar_tarea",
})
ALL_TOOLS = READ_TOOLS | WRITE_TOOLS


def args_hash(action: str, args: dict) -> str:
    raw = json.dumps({"a": action, "args": args}, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()


@dataclass
class PolicyDecision:
    allowed: bool
    reason: str


@dataclass
class PolicyAutomaton:
    state: str = "BLOQUEADO"
    _hash: str | None = None
    _reason: str = ""
    log: list[str] = field(default_factory=list)

    def authorize(self, action: str, args: dict, reason: str) -> None:
        if action not in WRITE_TOOLS:
            raise ValueError(f"no es una herramienta de escritura: {action}")
        self._hash, self._reason, self.state = args_hash(action, args), reason, "AUTORIZADO"
        self.log.append(f"BLOQUEADO→AUTORIZADO ({action}, {reason})")

    def check(self, action: str, args: dict) -> PolicyDecision:
        if action not in ALL_TOOLS:
            return PolicyDecision(False, "herramienta_desconocida")
        if action in READ_TOOLS:
            return PolicyDecision(True, "lectura")
        if self.state != "AUTORIZADO":
            return PolicyDecision(False, "sin_autorizacion")
        ok = self._hash == args_hash(action, args)
        # una autorización sirve para una sola ejecución, coincida o no
        self.state, self._hash = "BLOQUEADO", None
        self.log.append(f"AUTORIZADO→BLOQUEADO ({action}, {'coincide' if ok else 'NO coincide'})")
        return PolicyDecision(ok, self._reason if ok else "argumentos_distintos_a_los_confirmados")

    def reset(self) -> None:
        self.state, self._hash = "BLOQUEADO", None
