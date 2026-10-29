"""AFD clasificador de intención (RF-02).

El `KeywordMatcher` (AFN→AFD por subconjuntos) devuelve en un recorrido el conjunto de
etiquetas presentes; después una tabla de prioridades elige la intención final.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from .nfa_dfa import KeywordMatcher
from .text import words_only
from .vocab import INTENT_PATTERNS


class Intent(str, Enum):
    AGENDAR = "AGENDAR"
    REPROGRAMAR = "REPROGRAMAR"
    CANCELAR = "CANCELAR"
    CONSULTAR_CITAS = "CONSULTAR_CITAS"
    CONSULTAR_DISP = "CONSULTAR_DISP"
    TAREA = "TAREA"
    LISTA_ESPERA = "LISTA_ESPERA"
    SALUDO = "SALUDO"
    AYUDA = "AYUDA"
    AFIRMAR = "AFIRMAR"
    NEGAR = "NEGAR"
    CORREGIR = "CORREGIR"
    CAMBIAR_VOZ = "CAMBIAR_VOZ"
    VELOCIDAD_VOZ = "VELOCIDAD_VOZ"
    LISTAR_TAREAS = "LISTAR_TAREAS"
    BORRAR_TAREA = "BORRAR_TAREA"
    COMPLETAR_TAREA = "COMPLETAR_TAREA"
    INFO_SERVICIOS = "INFO_SERVICIOS"
    INFO_HORARIO = "INFO_HORARIO"
    INFO_NEGOCIO = "INFO_NEGOCIO"
    HORA_FECHA = "HORA_FECHA"
    REPETIR = "REPETIR"
    QUIEN_ERES = "QUIEN_ERES"
    GRACIAS = "GRACIAS"
    DESPEDIDA = "DESPEDIDA"
    DESCONOCIDO = "DESCONOCIDO"


# Prioridad (de mayor a menor) cuando hay varias etiquetas a la vez.
PRIORITY = [
    "CAMBIAR_VOZ", "LISTA_ESPERA", "CANCELAR", "REPROGRAMAR", "CORREGIR", "COMPLETAR_TAREA", "TAREA", "AGENDAR",
    "CONSULTAR_CITAS", "CONSULTAR_DISP", "VELOCIDAD_VOZ", "INFO_SERVICIOS", "INFO_HORARIO", "INFO_NEGOCIO", "HORA_FECHA",
    "REPETIR", "QUIEN_ERES", "AGENDAR_DEBIL",
]
# Intenciones "de conversación": no abren un flujo; se responden con plantilla (y el flujo abierto sigue).
INFO_INTENTS = {"INFO_SERVICIOS", "INFO_HORARIO", "INFO_NEGOCIO", "HORA_FECHA", "REPETIR", "QUIEN_ERES"}
_FIRST_AFIRMAR = {"si", "sip", "claro", "ok", "okay", "dale", "va", "vale", "listo", "perfecto", "correcto", "exacto"}
_FIRST_NEGAR = {"no", "nel", "nop", "negativo", "mejor"}
# verbos de «crear tarea»: si aparecen, «apunta que tengo que pagar la luz» es TAREA aunque diga «que tengo»
# raíces de verbos de «cambiar»: «cámbiame la cita para…» trae «cita para» (AGENDAR) pero quiere reprogramar
_CHANGE_STEMS = ("cambi", "muev", "mover", "pasa", "recorr", "adelant", "atras", "reprogr", "reagend")
_CREATE_TASK = {"anota", "apunta", "anotame", "apuntame", "recuerdame", "agrega", "agregame", "nueva", "guarda"}
# verbos de crear una cita: «agrega una cita en el calendario para mañana» agenda, no consulta
_BOOK_STEMS = ("agend", "reserv", "apart", "program", "sacar", "quiero", "necesito", "agreg", "anot", "apunt", "pon",
               "crea", "haz", "mete", "anad", "registr", "guard")
# verbos de quitar: «el borra de esa cita» cancela aunque el resto de la frase llegue mal oído
_DELETE_STEMS = ("borr", "elimin", "quit", "cancel", "suprim", "anul", "despej")   # sin «saca»: «sácame una cita» agenda
# lo que se agenda (cualquier agenda): con un verbo de quitar o de mover, la frase es sobre una cita que ya existe
_CITA_WORDS = {"cita", "citas", "reunion", "reuniones", "llamada", "junta", "videollamada", "sesion", "visita", "consulta"}
_TASK_WORDS = {"tarea", "tareas", "pendiente", "pendientes", "recordatorio"}
_MOVE_STEMS = ("cambi", "muev", "mover", "pasa", "recorr", "adelant", "atras", "pospon", "posterg", "reagend", "reprogr")
_QUESTION_START = ("que", "como", "cuando", "cual", "cuales", "a")


@dataclass
class IntentAnalysis:
    intent: Intent
    labels: set[str] = field(default_factory=set)
    urgent: bool = False
    ambiguous: bool = False     # varias intenciones "fuertes" a la vez
    known: bool = True          # el AFD reconoció algo
    weak: bool = False          # reconoció algo, pero con evidencia pobre: conviene preguntarle también al LLM

    def as_dict(self) -> dict:
        return {"intent": self.intent.value, "labels": sorted(self.labels), "urgent": self.urgent,
                "ambiguous": self.ambiguous}


class IntentClassifier:
    def __init__(self, extra_urgent: list[str] | None = None,
                 extra_patterns: dict[str, list[str]] | None = None) -> None:
        pats = {k: list(v) for k, v in INTENT_PATTERNS.items()}
        if extra_urgent:
            pats["URGENTE"] += extra_urgent
        for k, v in (extra_patterns or {}).items():
            pats.setdefault(k, []).extend(v)
        self.matcher = KeywordMatcher(pats)

    def labels(self, text: str) -> set[str]:
        return self.matcher.scan(text)

    def trace(self, text: str) -> list[dict]:
        return self.matcher.scan_trace(text)

    def classify(self, text: str, has_slots: bool = False) -> IntentAnalysis:
        labels = self.labels(text)
        words = words_only(text).split()
        urgent = "URGENTE" in labels

        # Confirmaciones: mensajes cortos o que empiezan con sí/no.
        short = len(words) <= 5
        first = words[0] if words else ""
        has_a, has_n = "AFIRMAR" in labels, "NEGAR" in labels
        if (has_a or has_n) and (short or first in _FIRST_AFIRMAR or first in _FIRST_NEGAR):
            action_labels = labels & {"AGENDAR", "REPROGRAMAR", "CANCELAR", "TAREA", "LISTA_ESPERA",
                                      "CONSULTAR_CITAS", "CONSULTAR_DISP", "CORREGIR", "COMPLETAR_TAREA",
                                      "CAMBIAR_VOZ", "VELOCIDAD_VOZ"}
            if not action_labels:
                if has_a and has_n:
                    pick = Intent.NEGAR if first in _FIRST_NEGAR else Intent.AFIRMAR
                else:
                    pick = Intent.AFIRMAR if has_a else Intent.NEGAR
                # «no puedo el martes, ¿lo pasamos al jueves?»: un sí/no al inicio de una frase larga es dudoso
                return IntentAnalysis(pick, labels, urgent, weak=len(words) > 4)

        ws = set(words)
        if _CITA_WORDS & ws and not _TASK_WORDS & ws and "LISTA_ESPERA" not in labels:
            # «quita la reunión del sábado», «elimina la llamada…» → cancelar; «pasa la reunión del sábado a las 11» → mover
            if any(w.startswith(_DELETE_STEMS) or w in ("sacala", "sacalo", "sacalas") for w in words) \
                    and not labels & {"REPROGRAMAR", "CANCELAR"}:
                return IntentAnalysis(Intent.CANCELAR, labels, urgent)
            if "REPROGRAMAR" not in labels and any(w.startswith(_MOVE_STEMS) and w != "pasado" for w in words) and not any(w.startswith(("agend", "reserv")) for w in words) \
                    and not (first == "que" and "pasa" in ws):
                return IntentAnalysis(Intent.REPROGRAMAR, labels, urgent)

        strong = [p for p in PRIORITY if p in labels]
        if strong:
            top = strong[0]
            # «¿qué citas hay pendientes?»: «pendientes» es vocabulario de tareas, pero se pregunta por citas
            if top == "TAREA" and "CONSULTAR_CITAS" in labels and (not _CREATE_TASK & set(words)
                                                                  or {"cita", "citas"} & set(words)):
                top = "CONSULTAR_CITAS"
            # «¿puedes buscar si hay alguna cita para el sábado?»: trae «cita para» (AGENDAR) pero pregunta
            if top == "AGENDAR" and "CONSULTAR_CITAS" in labels and not any(w.startswith(_BOOK_STEMS) for w in words):
                top = "CONSULTAR_CITAS"
            if top in ("AGENDAR", "AGENDAR_DEBIL", "CONSULTAR_CITAS") and {"cita", "citas"} & set(words) \
                    and any(w.startswith(_DELETE_STEMS) for w in words):
                top = "CANCELAR"
            # «¿cuánto cuesta un corte?» no es agendar aunque mencione un servicio
            if top == "AGENDAR_DEBIL" and labels & INFO_INTENTS:
                top = next(p for p in strong if p in INFO_INTENTS)
            n_strong = len([p for p in strong if p not in ("AGENDAR_DEBIL",) and p not in INFO_INTENTS])
            intent = Intent.AGENDAR if top == "AGENDAR_DEBIL" else Intent(top)
            # «tarea»/«pendiente» sin verbo de crear, o sólo «cita»: el AFD adivina la acción → débil
            weak = ((top == "TAREA" and not _CREATE_TASK & set(words)) or top == "AGENDAR_DEBIL"
                    or (intent == Intent.AGENDAR and any(w.startswith(_CHANGE_STEMS) for w in words)))
            return IntentAnalysis(intent, labels, urgent, ambiguous=n_strong > 1, weak=weak)
        if has_slots and not labels & {"GRACIAS", "DESPEDIDA"}:  # AGENDAR implícito: hay fecha/hora/servicio pero ninguna palabra de intención
            if first in _QUESTION_START or text.rstrip().endswith("?"):  # «¿cómo está mi día mañana?» pregunta, no agenda
                return IntentAnalysis(Intent.CONSULTAR_CITAS, labels, urgent, weak=True)
            return IntentAnalysis(Intent.AGENDAR, labels, urgent, weak=True)
        if "AYUDA" in labels:
            return IntentAnalysis(Intent.AYUDA, labels, urgent)
        if "SALUDO" in labels:
            return IntentAnalysis(Intent.SALUDO, labels, urgent)
        for social in ("GRACIAS", "DESPEDIDA"):
            if social in labels:
                return IntentAnalysis(Intent(social), labels, urgent)
        return IntentAnalysis(Intent.DESCONOCIDO, labels, urgent, known=False)
