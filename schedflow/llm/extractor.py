"""LLM → datos validados. Todo lo que dice el modelo pasa por: PDA (balanceo) → parser JSON → regex."""
from __future__ import annotations

import re
from datetime import datetime

from ..automata.arbiter import LLMVerdict
from ..automata.pda import parse_llm_json, validate_schema

INTENT_DESC = {
    "AGENDAR": "quiere una cita, lugar o espacio NUEVO para que lo atiendan",
    "REPROGRAMAR": "quiere cambiar de día u hora una cita que YA tiene",
    "CANCELAR": "quiere cancelar, borrar o quitar una CITA que ya está agendada",
    "CONSULTAR_CITAS": "pregunta qué citas tiene o qué hay en su agenda o calendario (en general o un día)",
    "CONSULTAR_DISP": "pregunta si hay horarios libres para una cita",
    "TAREA": "quiere anotar un pendiente o recordatorio nuevo",
    "LISTAR_TAREAS": "quiere ver sus tareas o pendientes",
    "BORRAR_TAREA": "quiere quitar o borrar una TAREA o pendiente (no una cita)",
    "COMPLETAR_TAREA": "dice que ya hizo una tarea / marcarla como hecha",
    "LISTA_ESPERA": "quiere que le avisen si se libera un lugar",
    "CORREGIR": "dice que dio mal un dato (correo, nombre, hora…) y quiere corregirlo",
    "CAMBIAR_VOZ": "no le gusta la voz del asistente y pide que hable con otra voz",
    "VELOCIDAD_VOZ": "pide que el asistente hable más rápido, más lento o a velocidad normal",
    "INFO_SERVICIOS": "pregunta qué servicios hay, cuánto cuestan o cuánto duran",
    "INFO_HORARIO": "pregunta a qué hora abre o cierra el negocio (no su cita)",
    "INFO_NEGOCIO": "pregunta dirección, ubicación, teléfono, formas de pago o estacionamiento",
    "HORA_FECHA": "pregunta qué hora es o qué día es hoy",
    "REPETIR": "no oyó y pide que repita",
    "QUIEN_ERES": "pregunta quién o qué es el asistente",
    "SALUDO": "sólo saluda",
    "GRACIAS": "da las gracias",
    "DESPEDIDA": "se despide o termina la conversación",
    "AYUDA": "pregunta qué puede hacer el asistente",
    "DESCONOCIDO": "nada de lo anterior",
}
# Ejemplos para el modelo (pocos disparos). OJO: distintos de las frases del holdout, para no hacer trampa al medir.
EXAMPLES = [
    ("quiero que me atiendan el martes", "AGENDAR"), ("me apartas un lugar para la reunión", "AGENDAR"),
    ("ya no alcanzo a esa hora, ¿me la cambias?", "REPROGRAMAR"), ("siempre no voy a ir, quítame la cita", "CANCELAR"),
    ("¿para cuándo quedó lo mío?", "CONSULTAR_CITAS"), ("¿tienen chance el jueves en la mañana?", "CONSULTAR_DISP"),
    ("que no se me pase comprar café", "TAREA"), ("¿qué me falta por hacer?", "LISTAR_TAREAS"),
    ("quita lo del café de mis pendientes", "BORRAR_TAREA"), ("lo del café ya quedó", "COMPLETAR_TAREA"),
    ("si alguien falta, me hablan", "LISTA_ESPERA"), ("te di mal mi correo", "CORREGIR"), ("suenas muy raro, ponte otra", "CAMBIAR_VOZ"), ("vas muy acelerado, tranquilo", "VELOCIDAD_VOZ"),
    ("¿cuánto dura una reunión?", "INFO_SERVICIOS"), ("¿hasta qué hora trabajan los sábados?", "INFO_HORARIO"),
    ("¿por qué calle quedan?", "INFO_NEGOCIO"), ("¿a cómo estamos hoy?", "HORA_FECHA"), ("¿cómo? no te oí", "REPETIR"),
    ("¿con quién hablo?", "QUIEN_ERES"), ("quiubo", "SALUDO"), ("te pasaste, muchas gracias", "GRACIAS"),
    ("ya sería todo", "DESPEDIDA"), ("¿para qué sirves?", "AYUDA"), ("¿quién ganó el partido?", "DESCONOCIDO"),
]
INTENT_OPTIONS = list(INTENT_DESC)
LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"

SLOT_SCHEMA = {
    "intent": {"enum": INTENT_OPTIONS},
    "confianza": {"type": "num", "min": 0, "max": 1},
    "servicio": {"max_len": 60},
    "fecha": {"regex": r"\d{4}-\d{2}-\d{2}"},
    "hora": {"regex": r"(?:[01]\d|2[0-3]):[0-5]\d"},
    "nombre": {"max_len": 60},
    "titulo": {"max_len": 120},
}
JSON_SCHEMA_FOR_BACKEND = {
    "type": "object",
    "properties": {
        "intent": {"type": "string", "enum": INTENT_OPTIONS},
        "confianza": {"type": "number"},
        "servicio": {"type": ["string", "null"]},
        "fecha": {"type": ["string", "null"]},
        "hora": {"type": ["string", "null"]},
        "nombre": {"type": ["string", "null"]},
        "titulo": {"type": ["string", "null"]},
    },
    "required": ["intent", "confianza"],
}

SYSTEM = (
    "Eres un clasificador para un agente de citas. Responde SOLO un objeto JSON con las claves "
    "intent, confianza (0 a 1), servicio, fecha (YYYY-MM-DD o null), hora (HH:MM 24h o null), nombre, titulo. "
    "intent ∈ " + ", ".join(INTENT_OPTIONS) + ". Usa null si no sabes. No inventes datos. No agregues texto."
)


class LLMExtractor:
    def __init__(self, backend) -> None:
        self.backend = backend

    def available(self) -> bool:
        try:
            return bool(self.backend.available())
        except Exception:
            return False

    def intent(self, text: str) -> LLMVerdict:
        """Intención + confianza. Prefiere probabilidades sobre letras; si no hay, usa el JSON."""
        try:
            if not self.backend.available():
                return LLMVerdict(False)
            opts = "\n".join(f"{LETTERS[i]}) {o}: {INTENT_DESC[o]}" for i, o in enumerate(INTENT_OPTIONS))
            letter = {o: LETTERS[i] for i, o in enumerate(INTENT_OPTIONS)}
            shots = "\n".join(f"«{t}» → {letter[g]}" for t, g in EXAMPLES)
            prompt = (f"Clasifica la intención del mensaje de una persona que usa un asistente de agenda para apartar citas "
                      f"(consultorio, barbería, reuniones…) y llevar sus tareas.\n"
                      f"{opts}\n\nEjemplos:\n{shots}\n\nMensaje: «{text}» →")
            probs = self.backend.choose(prompt, INTENT_OPTIONS)
            if probs:
                best = max(probs, key=probs.get)
                return LLMVerdict(True, best, float(probs[best]))
            obj = self._json(text)
            if obj and obj.get("intent"):
                return LLMVerdict(True, obj["intent"], obj.get("confianza") or 0.0)
            return LLMVerdict(True, None, 0.0)
        except Exception:
            return LLMVerdict(False)

    def _json(self, text: str, now: datetime | None = None) -> dict | None:
        user = f"Hoy es {now:%Y-%m-%d (%A)}.\nMensaje: {text}" if now else f"Mensaje: {text}"
        raw = self.backend.generate_json(SYSTEM, user, JSON_SCHEMA_FOR_BACKEND)
        obj, err = parse_llm_json(raw)
        if err or obj is None:
            return None
        clean, _errors = validate_schema(obj, SLOT_SCHEMA, required=("intent",))
        return clean if clean.get("intent") else None

    def context_act(self, question: str, text: str) -> tuple[str | None, float]:
        """Acto de diálogo (DATO, CORREGIR, PREGUNTA…) de una respuesta que no encajó con la pregunta hecha."""
        try:
            if not self.backend.available():
                return None, 0.0
            probs = self.backend.choose(context_prompt(question, text), list(CONTEXT_ACTS))
            if not probs:
                return None, 0.0
            best = max(probs, key=probs.get)
            return best, float(probs[best])
        except Exception:
            return None, 0.0

    def reformulate(self, text: str) -> str | None:
        """«quebra es» → «qué hora es». La orden pasa por el PDA/parser JSON y luego otra vez por los autómatas."""
        try:
            if not self.backend.available():
                return None
            shots = "\n".join(f"«{a}» → " + (f'{{"orden": "{b}"}}' if b else '{"orden": null}') for a, b in REFORM_EXAMPLES)
            raw = self.backend.generate_json(REFORM_SYSTEM, f"Ejemplos:\n{shots}\n\nTexto: «{text}» →", REFORM_SCHEMA)
            obj, err = parse_llm_json(raw)
            if err or not isinstance(obj, dict):
                return None
            orden = obj.get("orden")
            if not isinstance(orden, str) or not (3 <= len(orden.strip()) <= 100):
                return None
            # anti-alucinación: no puede aparecer un número (día, hora, tarea #) que el usuario no dijo
            if set(re.findall(r"\d+", orden)) - set(re.findall(r"\d+", text)):
                return None
            return orden.strip(" «»\"'")
        except Exception:
            return None

    def slots(self, text: str, now: datetime) -> dict:
        """Campos extra (ya validados por regex/enum). El agente los vuelve a verificar antes de usarlos."""
        try:
            if not self.backend.available():
                return {}
            return {k: v for k, v in (self._json(text, now) or {}).items() if v is not None and k != "intent"}
        except Exception:
            return {}


# Actos de diálogo cuando el asistente preguntó algo y la respuesta no encajó (el LLM NUNCA puede «confirmar»)
CONTEXT_ACTS = {
    "DATO": "responde lo que se le preguntó, aunque sea con otras palabras",
    "CORREGIR": "dice que un dato que dio antes está mal, o cómo se escribe algo",
    "PREGUNTA": "hace una pregunta sobre otra cosa (horarios, precios, la hora, qué puede hacer…)",
    "OTRA_COSA": "quiere hacer algo distinto (otra cita, una tarea, ver su agenda, cambiar de tema)",
    "CANCELAR": "ya no quiere seguir con esto",
    "ESPERA": "pide un momento, duda o está pensando",
    "RUIDO": "no tiene sentido o no le habla al asistente",
}
CONTEXT_EXAMPLES = [
    ("¿A nombre de quién agendo?", "pues ponle Haziel Ramírez", "DATO"),
    ("¿A qué hora?", "como a eso de las cinco y media", "DATO"),
    ("¿A nombre de quién agendo?", "oye el correo que te di no era ese", "CORREGIR"),
    ("¿Cuál es tu correo?", "¿y cuánto me va a costar?", "PREGUNTA"),
    ("¿Para qué día?", "mejor anótame una tarea de comprar café", "OTRA_COSA"),
    ("¿A qué hora?", "sabes qué, ya no, déjalo así", "CANCELAR"),
    ("¿Cuál es tu correo?", "a ver, deja lo busco", "ESPERA"),
    ("¿Para qué día?", "no, pásame el control de la tele", "RUIDO"),
    ("¿Qué quieres agendar?", "algo para ver a un proveedor", "DATO"),
    ("¿A nombre de quién agendo?", "pues el mío, Ana", "DATO"),
]


# Último recurso cuando ni el AFD ni la clasificación del LLM entendieron: el LLM REESCRIBE la frase como una orden
# canónica y esa orden vuelve a pasar por los autómatas. El LLM no ejecuta nada: si la orden es una acción, se le
# pregunta al usuario «¿quisiste decir…?» antes de hacer cualquier cosa.
REFORM_SYSTEM = (
    "Eres el oído de un asistente de agenda en español de México. El texto viene de un reconocimiento de voz: puede "
    "traer palabras mal oídas, cortadas o frases coloquiales. Reescribe lo que la persona quiso pedir como UNA orden "
    "corta y clara, de preferencia con estas formas: «agenda una cita <día> a las <hora>», «qué tengo <día>», "
    "«cancela la cita del <día>», «cambia la cita del <día> para el <día>», «anota la tarea <título>», «mis tareas», "
    "«borra la tarea <título>», «ya hice la tarea <título>», «despeja <día>», «cambia de voz», «habla más rápido», "
    "«habla más lento», «qué hora es», «hola», «gracias», «adiós», «qué puedes hacer». "
    "No inventes días, horas, nombres ni títulos que no estén (o no suenen parecido) en el texto. Si no es una "
    "petición para el asistente o no tiene sentido, usa null. Responde sólo JSON: {\"orden\": \"...\"} o {\"orden\": null}."
)
REFORM_EXAMPLES = [
    ("quebra es", "qué hora es"), ("que discontinuedo tengo en mi ajena", "qué tengo en mi agenda"),
    ("el borra de esa cita el tablón", "borra esa cita"), ("se me hace que ya pagué lo del agua", "ya hice la tarea pagar el agua"),
    ("pásame el control de la tele", None), ("ahí me lo apuntas lo de llevar el carro al servicio", "anota la tarea llevar el carro al servicio"),
]
REFORM_SCHEMA = {"type": "object", "properties": {"orden": {"type": ["string", "null"]}}, "required": ["orden"]}


def context_prompt(question: str, text: str) -> str:
    opts = list(CONTEXT_ACTS)
    lines = "\n".join(f"{LETTERS[i]}) {o}: {CONTEXT_ACTS[o]}" for i, o in enumerate(opts))
    shots = "\n".join(f"Asistente: «{q}» Usuario: «{u}» → {LETTERS[opts.index(a)]}" for q, u, a in CONTEXT_EXAMPLES)
    return (f"Un asistente de agenda le hizo una pregunta al usuario. ¿Qué está haciendo el usuario con su respuesta?\n"
            f"{lines}\n\nEjemplos:\n{shots}\n\nAsistente: «{question}» Usuario: «{text}» →")


def appears_in(value: str, text: str) -> bool:
    """Anti-alucinación: un correo/teléfono sólo es válido si aparece literalmente en lo que escribió el usuario."""
    return re.sub(r"\D", "", value) in re.sub(r"\D", "", text) if value.isdigit() else value.lower() in text.lower()
