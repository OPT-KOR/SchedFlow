"""Árbitro AFD ↔ modelo local.

El AFD es el "ancla" determinista; el LLM sólo puede (a) coincidir, (b) rescatar frases que el AFD no
conoce o (c) pedir una aclaración. Nunca puede producir AFIRMAR/NEGAR (las confirmaciones sólo salen
del AFD) ni ejecutar acciones.

Tabla de decisión (AFD × LLM × confianza):
  AFD conoce  + LLM no disponible/desconocido        → USAR_AFD
  AFD conoce  + LLM coincide                          → ACEPTAR
  AFD conoce  + LLM difiere  + ALTA + AFD ambiguo/débil → ACEPTAR (intención del LLM)
    (débil = el AFD adivinó: hubo palabras corregidas, «agendar» implícito o «tarea» sin verbo de crear)
  AFD conoce  + LLM difiere  + ALTA                   → REFORMULAR (pedir confirmación)
  AFD conoce  + LLM difiere  + MEDIA/BAJA             → USAR_AFD
  AFD no conoce + LLM ALTA                            → ACEPTAR (intención del LLM)
  AFD no conoce + LLM MEDIA                           → REFORMULAR
  AFD no conoce + LLM BAJA/no disponible/desconocido  → NO_ENTENDIDO
"""
from __future__ import annotations

from dataclasses import dataclass

from .intent import Intent, IntentAnalysis

ALTA, MEDIA = 0.8, 0.5
_LLM_FORBIDDEN = {"AFIRMAR", "NEGAR"}


@dataclass
class LLMVerdict:
    available: bool = False
    intent: str | None = None
    confidence: float = 0.0


@dataclass
class Decision:
    action: str                   # ACEPTAR | USAR_AFD | REFORMULAR | NO_ENTENDIDO
    intent: Intent | None
    reason: str
    candidate: Intent | None = None   # para REFORMULAR: intención a confirmar


def bucket(conf: float) -> str:
    return "ALTA" if conf >= ALTA else "MEDIA" if conf >= MEDIA else "BAJA"


def llm_state(afd: IntentAnalysis, llm: LLMVerdict | None) -> str:
    if llm is None or not llm.available or not llm.intent:
        return "NO_DISPONIBLE"
    name = llm.intent.upper()
    if name in _LLM_FORBIDDEN or name == "DESCONOCIDO" or name not in Intent.__members__:
        return "DESCONOCIDO"
    if afd.known and afd.intent.value == name:
        return "COINCIDE"
    return "DIFIERE"


def arbitrate(afd: IntentAnalysis, llm: LLMVerdict | None) -> Decision:
    ls = llm_state(afd, llm)
    conf = bucket(llm.confidence) if llm else "BAJA"
    li = Intent(llm.intent.upper()) if ls in ("COINCIDE", "DIFIERE") and llm else None
    if afd.known:
        if ls in ("NO_DISPONIBLE", "DESCONOCIDO"):
            return Decision("USAR_AFD", afd.intent, f"AFD conoce; LLM {ls}")
        if ls == "COINCIDE":
            return Decision("ACEPTAR", afd.intent, "AFD y LLM coinciden")
        if conf == "ALTA":
            if afd.ambiguous or afd.weak:
                return Decision("ACEPTAR", li, f"AFD {'ambiguo' if afd.ambiguous else 'débil'}; LLM con confianza ALTA")
            return Decision("REFORMULAR", None, "AFD y LLM difieren con ALTA", candidate=li)
        return Decision("USAR_AFD", afd.intent, f"difieren pero LLM {conf}")
    if ls == "DIFIERE":
        if conf == "ALTA":
            return Decision("ACEPTAR", li, "AFD desconoce; LLM ALTA")
        if conf == "MEDIA":
            return Decision("REFORMULAR", None, "AFD desconoce; LLM MEDIA", candidate=li)
    return Decision("NO_ENTENDIDO", None, f"AFD desconoce; LLM {ls}/{conf}")


def decision_table() -> list[tuple[str, str, str, str]]:
    """Enumera la tabla (AFD, LLM, confianza, acción) para el reporte."""
    rows = []
    for known in (True, False):
        for ls in ("NO_DISPONIBLE", "DESCONOCIDO", "COINCIDE", "DIFIERE"):
            if not known and ls == "COINCIDE":
                continue
            for conf in ("ALTA", "MEDIA", "BAJA") if ls == "DIFIERE" else ("-",):
                a = IntentAnalysis(Intent.AGENDAR if known else Intent.DESCONOCIDO, known=known)
                v = LLMVerdict(ls != "NO_DISPONIBLE",
                               {"COINCIDE": "AGENDAR", "DIFIERE": "CANCELAR", "DESCONOCIDO": "DESCONOCIDO"}.get(ls),
                               {"ALTA": .9, "MEDIA": .6, "BAJA": .2, "-": .9}[conf])
                rows.append(("conoce" if known else "no conoce", ls, conf, arbitrate(a, v).action))
    return rows
