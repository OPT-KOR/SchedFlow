"""Orquestador de SchedFlow: "el LLM propone, el autómata dispone".

Pipeline por mensaje:
  texto → normalizar → lexer → [AFD intención · transductor fecha/hora · recurrencia · regex de formato]
        → (opcional) LLM local → árbitro → FSM del flujo → política → herramienta → plantilla de respuesta
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from . import replies as R
from .automata.arbiter import Decision, LLMVerdict, arbitrate
from .automata.commands import Command, CommandError, parse_command
from .automata.corrector import Corrector, levenshtein, phonetic
from .automata.duracion import NO_SE_RE, parse_duracion, quitar_duracion
from .automata.formats import validate_date, validate_email, validate_name, validate_phone, validate_time, validate_title
from .automata.fsm import FINALS, TASK_ALIASES, TASK_EVENTS, FlowFSM, build_flows
from .automata.intent import INFO_INTENTS, Intent, IntentAnalysis, IntentClassifier
from .automata.lexer import Token, extract_name, name_in_text, tokenize
from .automata.recurrence import Recurrence, detect_recurrence
from .automata.text import normalize
from .automata.vocab import WEEKDAY_NAMES
from .automata.transducer import DateRef, DateTimeTransducer, TimeRef, Transduccion
from .db.database import Database
from .automata import sfl
from .instruccion import ACLARAR_TXT, RECHAZAR_TXT, Validador, compilar
from .llm.extractor import LLMExtractor, appears_in
from .llm.instructor import Instructor
from .services.catalog import Catalog, ServiceMatch
from .services.clock import Clock
from .services.availability import Availability
from .services.booking import BookingService
from .services.tasks import ESTADO_LABEL, TaskService
from .timeutil import fmt_date, fmt_duracion, fmt_hhmm
from .integrations.desktop import SEARCH, lookup
from .tools.registry import ToolRunner

ACTION_FLOW = {
    Intent.AGENDAR: "agendar", Intent.REPROGRAMAR: "reprogramar", Intent.CANCELAR: "cancelar",
    Intent.CONSULTAR_CITAS: "consultar_citas", Intent.CONSULTAR_DISP: "consultar_disp",
    Intent.TAREA: "tarea", Intent.LISTA_ESPERA: "lista_espera",
}
FLOW_VERB = {"agendar": "agendar una cita", "reprogramar": "reprogramar una cita", "cancelar": "cancelar una cita",
             "consultar_citas": "ver tus citas", "consultar_disp": "consultar horarios disponibles",
             "tarea": "guardar una tarea", "lista_espera": "apuntarte en la lista de espera",
             "borrar_tarea": "borrar una tarea", "despejar": "despejar tu agenda", "editar_tarea": "editar una tarea"}
CARRY = ("servicio", "servicio_id", "fecha", "nombre", "correo", "telefono")
ORDINALS = {"primera": 1, "primero": 1, "segunda": 2, "segundo": 2, "tercera": 3, "tercero": 3, "cuarta": 4, "ultima": -1, "ultimo": -1}
TASK_LIST_RE = re.compile(r"\b(mis|ver|lista de|listar|cuales|que|tengo|hay|las|muestrame|dime|leeme|ensename) (tareas|pendientes)\b"
                          r"|\b(?:listame|enlistame|lista|listar|muestrame|muestra|ensename|dime|dame|pasame|leeme|lee|revisa)\b"
                          r"(?:\s+(?:mis|las|los|todas|todos|mas|otras|otros|demas|de|tus|que|tengo))*\s+(?:tareas|pendientes)\b"
                          r"|\b(tareas|pendientes) (pendientes|hay|tengo|tienes)\b|^(tareas|pendientes)$"
                          r"|\b(?:me\s+)?faltan?\s+por\s+hacer\b|\bpendientes?\s+por\s+hacer\b|\bque\s+tengo\s+que\s+hacer\b"
                          r"|\b(?:tengo|hay)\s+(?:pendiente\s+)?por\s+hacer\b")
# «borra la tarea 2», «elimina el pendiente de pagar la luz», «la tarea de octubre… bórrala», «quita todas las tareas»
_DEL = (r"(?:borra|borrar|borrala|borralas|borrame|elimina|eliminar|eliminala|eliminalas|eliminame|quita|quitar|quitala|"
        r"quitalas|quitame|suprime|saca|sacala|"
        r"tacha|tachar|remueve|cancela|cancelar|cancelala)")
TASK_DELETE_RE = re.compile(rf"\b{_DEL}\b.*\b(tareas?|pendientes?)\b|\b(tareas?|pendientes?)\b.*\b{_DEL}(?:\s+(?:la|las))?\b")
TASK_NUM_RE = re.compile(r"(?:#|\b(?:tareas?|pendientes?|numero|la|las|el|y|e)\s+)(\d{1,4})\b|^(\d{1,4})$|,\s*(\d{1,4})\b")
NUM_WORDS = {"uno": 1, "una": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7, "ocho": 8,
             "nueve": 9, "diez": 10}
QUESTION_RE = re.compile(r"^\s*¿|\?\s*$|^(?:que|cual|cuales|cuando|como|donde|cuantas|cuantos|quien)\b", re.I)
_TITLE_STOP = {"la", "las", "el", "los", "de", "del", "que", "tarea", "tareas", "pendiente", "pendientes", "por", "para",
               "favor", "mi", "mis", "un", "una", "y", "a", "en", "con", "todas", "todos", "numero", "marca", "marcala",
               "como", "hecha", "hecho", "completa", "completada", "termine", "terminada", "lista", "ya", "hice"}
# palabras que delatan una frase (no un nombre): «el correo que te envié está mal»
NOT_NAME_WORDS = {"que", "correo", "esta", "mal", "puedes", "puede", "quiero", "necesito", "favor", "tengo", "cita",
                  "hora", "eso", "esto", "como", "cuando", "donde", "porque", "pero", "envie", "mande", "dije", "escribe",
                  "escribiste", "cambia", "corrige", "hola", "gracias", "si", "no", "ok", "bien", "es", "son", "fue",
                  # órdenes con pronombre («cancélala» no es un nombre)
                  "pasala", "muevela", "cambiala", "ponla", "recorrela", "cancelala", "borrala", "quitala", "dejala",
                  "agendala", "anotala", "cancela", "borra", "olvidalo", "dejalo", "mejor", "espera", "oye"}
FIELD_WORDS = {"correo": ("correo", "mail", "email", "e-mail", "arroba"), "telefono": ("telefono", "celular", "cel", "numero"),
               "nombre": ("nombre", "llamo"), "hora": ("hora", "horario"), "fecha": ("fecha", "dia"),
               "servicio": ("servicio",), "titulo": ("titulo", "tarea")}
FIELD_LABEL = {"correo": "el correo", "telefono": "el teléfono", "nombre": "el nombre", "hora": "la hora",
               "fecha": "la fecha", "servicio": "el servicio", "titulo": "el título"}
def _assistant() -> str:   # se lee al responder: el .env se carga después de importar este módulo
    return os.getenv("SCHEDFLOW_ASISTENTE", "tu asistente")
# Canales del DUEÑO de la agenda (sólo corren en su computadora): app de escritorio, voz y CLI. Ven la agenda completa
# («¿qué citas hay mañana?»). El chat web es el canal del cliente: para ver citas se identifica con su correo/teléfono.
OWNER_PREFIXES = ("app-", "voz", "cli")
ALL_WORDS = {"todas", "todos", "hechas", "completadas", "terminadas", "guardadas"}
SOCIAL_LABELS = {"SALUDO", "AFIRMAR", "NEGAR", "GRACIAS", "DESPEDIDA", "AYUDA", "REPETIR", "QUIEN_ERES"}
# un título necesita al menos una palabra «de contenido» (no saludo / muletilla / sí-no)
NOT_CONTENT = {"tarea", "tareas", "uno", "una", "pendiente", "pendientes", "recordatorio", "hola", "oye", "buenas", "buenos", "dias", "tardes", "noches", "si", "no", "ok", "okay", "va", "vale",
               "sale", "orale", "este", "pues", "bueno", "ah", "eh", "mmm", "gracias", "jarvis", "nada", "algo", "eso",
               "hoy", "manana", "pasado", "lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo",
               "semana", "proxima", "tarde", "noche", "cita", "citas", "agenda", "calendario", "cosa", "nueva", "nuevo"}
# ---- computadora del dueño (sólo app de escritorio / voz): ver, abrir, buscar, música
_LEAD = r"^(?:(?:oye|jarvis|por favor|porfa|ahora|bueno|ok|me|nos|puedes|podrias|quieres|te pido que|necesito que)\s+)*"
SEE_RE = re.compile(r"\b(?:que (?:es lo que )?(?:ves|miras|estas viendo|observas|alcanzas a ver)|me (?:ves|puedes ver|estas viendo)|"
                    r"puedes verme|ya me ves|mira (?:esto|aqui|lo que tengo)|que es esto|que tengo en la mano|puedes ver|"
                    r"lo que (?:estoy sujetando|tengo en la mano|traigo|te enseno|te muestro)|que estoy sujetando|"
                    r"que (?:sostengo|te muestro|te enseno)|reconoces (?:esto|lo que)|"
                    r"que hay (?:enfrente|frente a ti|en la camara)|describe lo que ves|usa la camara|que traigo en la mano)\b")
SEARCH_RE = re.compile(_LEAD + r"(?:busca(?:me)?|buscar|googlea)\s+(.+?)\s+en\s+(google|youtube|internet|la web|wikipedia|"
                       r"amazon|mercado libre|maps|google maps)$")
PLAY_RE = re.compile(_LEAD + r"(?:"
                     r"(?:pon(?:me|le)?|reproduce(?:me)?|toca(?:me)?|quiero escuchar|play)\s+(.+?)\s+en\s+(spotify|youtube)"
                     r"|(?:reproduce(?:me)?|toca(?:me)?|quiero escuchar)\s+(.+)"
                     r"|pon(?:me|le)?\s+(?:musica|una cancion|la cancion|algo)(?:\s+de)?\s+(.+)"
                     r"|pon(?:me|le)?\s+(?:musica|spotify|una cancion)()"
                     r")$")
OPEN_RE = re.compile(_LEAD + r"(?:abre(?:me)?|abres|abrir|abririas|abrime|ve a|vete a|entra a|lanza|inicia|ejecuta)\s+(.+)$")
_TASK_NOUNS = {"tarea", "tareas", "pendiente", "pendientes", "recordatorio"}
# «mueve la tarea para el domingo», «la tarea 14 es para el domingo», «cámbiale el nombre a la tarea del pan»
_EDIT = (r"(?:edita(?:r|la|me)?|modifica(?:r|la)?|cambia(?:r|la|le|me)?|mueve(?:la)?|mover(?:la)?|pasa(?:la|r)?|"
         r"recorre(?:la|r)?|pospon(?:la|er)?|posterga(?:la|r)?|aplaza(?:la|r)?|reprograma(?:la|r)?|renombra(?:la|r)?|"
         r"atrasa(?:la|r)?|adelanta(?:la|r)?|corrige(?:la)?)")
TASK_EDIT_RE = re.compile(rf"\b{_EDIT}\b.*\b(?:tareas?|pendientes?)\b"
                          rf"|\b(?:tareas?|pendientes?)\b.*(?:\b{_EDIT}\b|\b(?:es|ahora es|va|queda|seria|sera)\s+para\b)"
                          r"|\b(?:quitale|borrale|sin) (?:la )?fecha\b.*\btareas?\b|\btareas?\b.*\b(?:quitale|borrale) la fecha\b")
RENAME_RE = re.compile(r"(?i)(?:renombr\w*|(?:c[aá]mbia|c[aá]mbiale|p[oó]nle|pon)\s+(?:el\s+)?(?:nombre|t[ií]tulo)|"
                       r"que\s+(?:diga|se\s+llame)|ll[aá]mala|el\s+(?:nombre|t[ií]tulo)\s+(?:es|ser[aá]|ahora\s+es)|"
                       r"c[aá]mbiala\s+por|por\s+el\s+de)"
                       r"(?:\s+(?:de\s+|a\s+)?(?:la\s+)?(?:tarea|pendiente)(?:\s+(?:#?\d+|del?\s+\w+))?)?\s*(?:a|por|como|:)?\s+(.+)$")
NO_DATE_RE = re.compile(r"\b(?:sin fecha|quita(?:le)? la fecha|ya no tiene fecha|no tiene fecha|borra(?:le)? la fecha)\b")
ABORT_WORDS = {"cancela", "cancelala", "cancelalo", "cancelada", "cancelado", "cancelar", "olvidalo", "olvidala",
               "dejalo", "dejala", "ya no", "mejor no", "no gracias", "nada", "ninguna", "ninguno", "no", "nel"}
CREATE_START_RE = re.compile(r"^(?:(?:oye|jarvis)\s+)*(?:pon|ponme|ponle|anade|agrega|agregame|agregale|anota|anotame|apunta|"
                             r"apuntame|mete|meteme|guarda|crea)\b")
# «ya pagué la luz», «ya compré el pan», «la tarea de comprar pan ya está», «ya quedó lo del pan»
DONE_RE = re.compile(r"^(?:oye\s+)?ya\s+(?:\w+e|\w+i|quedo|esta|la\s+\w+|lo\s+\w+)\b|\bya\s+(?:esta|quedo|la hice|lo hice)\b")
EMPEZADA_RE = re.compile(r"^(?:oye\s+)?(?:ya\s+)?(?:empece|comence|arranque|inicie)\b")   # → en progreso, no hecha
# «despeja mi agenda», «limpia mi día de mañana», «vacía mis tareas», «cancela todas mis citas», «borra todo»
CLEAR_RE = re.compile(r"\bdespeja(?:r|me|la)?\b.*\b(?:agenda|calendario|dia|semana|citas?|tareas|pendientes|todo|hoy|"
                      r"manana|lunes|martes|miercoles|jueves|viernes|sabado|domingo)\b"
                      r"|\b(?:limpia|vacia|libera)(?:r|me)?\s+(?:(?:mi|mis|la|las|el|los|toda|todo|todas)\s+)*"
                      r"(?:agenda|calendario|dia|semana|citas|tareas|pendientes)\b"
                      r"|\b(?:borra(?:r|me)?|elimina(?:r|me)?|cancela(?:r|me)?|quita(?:r|me)?)\s+(?:todas?|todos?)\s+"
                      r"(?:(?:mis|las|los|lo|de|del)\s+)*(?:citas|agenda|calendario|pendientes de|lo de)\b"
                      r"|\b(?:borra(?:r|me)?|elimina(?:r|me)?|quita(?:r|me)?)\s+todo\b|\bagenda\s+limpia\b")
# respuesta a «¿para cuándo es la tarea?» sin fecha: «sin fecha», «no», «no tiene», «cuando sea»…
SIN_FECHA_RE = re.compile(r"^(?:no|nop|nel|nada|ninguna|nunca)\W*$|\bsin\s+(?:fecha|limite|prisa)\b"
                          r"|\bno\s+(?:tiene|hay|lleva|importa|se)\b|\bcuando\s+(?:sea|pueda|se pueda)\b"
                          r"|\bda\s+igual\b|\bno\s+tengo\s+fecha\b")
# ---- preguntas de asistente personal que se contestan con los datos (sin LLM): destilado de comportamiento
PROXIMA_RE = re.compile(r"\b(?:proxim[ao]|siguiente)\s+(cita|reunion|llamada|junta)\b"
                        r"|\ba\s+que\s+hora\s+(?:es|era|tengo)\s+(?:mi|la|el)\s+(cita|reunion|llamada|junta)\b"
                        r"|\bcuando\s+(?:es|tengo)\s+(?:mi|la)\s+(?:proxima\s+)?(cita|reunion|llamada|junta)\b")
CUANTAS_RE = re.compile(r"\bcuant[ao]s\s+(?:tareas|pendientes|cosas)\b")
PRIORIDAD_RE = re.compile(r"\bque\s+(?:hago|hare|debo\s+hacer|tengo\s+que\s+hacer)\s+primero\b|\bpor\s+donde\s+(?:empiezo|empiezas)\b"
                          r"|\bque\s+(?:me\s+)?recomiendas\b|\b(?:que|cual)\s+es\s+lo\s+mas\s+urgente\b"
                          r"|\bque\s+(?:tarea\s+)?(?:es\s+)?(?:mas\s+)?(?:urgente|importante)\b")
ESTRES_RE = re.compile(r"\b(?:estresad[oa]|agobiad[oa]|abrumad[oa]|saturad[oa]|ansios[oa])\b|\bmil\s+cosas\b"
                       r"|\bno\s+me\s+da\s+(?:el\s+)?tiempo\b|\bdemasiad[oa]s?\s+(?:cosas|pendientes|trabajo|tareas)\b")
# «tengo que llamar a mi mamá mañana», «debo pagar la renta», «no se me olvide comprar pan»: es una tarea
TENGO_QUE_RE = re.compile(r"^(?:oye\s+)?(?:tengo\s+que|debo(?:\s+de)?|me\s+falta|no\s+se\s+me\s+(?:puede\s+)?olvid\w+)\s+"
                          r"([a-z]+(?:ar|er|ir)(?:l[oa]s?|le|les)?)\b(.*)$")
NO_ES_TAREA = {"agendar", "reservar", "apartar", "cancelar", "reprogramar", "mover", "cambiar", "saber", "ver", "revisar"}
# «agenda una cita con el dentista mañana» → motivo «con el dentista»
MOTIVO_RE = re.compile(r"(?i)\b(?:cita|reuni[oó]n|junta|llamada|videollamada|consulta|sesi[oó]n|visita|asesor[ií]a)"
                       r"\s+((?:con|de|del|para|sobre|al|a\s+ver)\s+.+)$")
MOTIVO_NONE = {"nada", "nada mas", "ninguno", "ninguna", "no se", "normal", "general", "sin motivo", "lo que sea",
               "cualquiera", "da igual", "solo una cita", "nomas una cita", "asi", "asi nada mas", "no", "sin nombre"}
# Limpieza del título de una tarea dictada: «Agrega una tarea para el sábado. Hay que hacer una base de datos»
#   → título «hacer una base de datos», vence = sábado (la fecha va a su campo, no al texto)
TITLE_NOUN_RE = re.compile(r"(?i)^(?:(?:la|el|mi|una?)\s+)?(?:nueva\s+)?(?:tarea|pendiente|recordatorio)\b\s*(?:de\s+|que\s+|:\s*)?")
TITLE_CMD_RE = re.compile(r"(?i)^(?:(?:oye|mejor|pues|y|entonces|ahora|bueno|ok|jarvis)[, ]+)*(?:agr[eé]ga(?:r|me)?|a[nñ]ade|"
                          r"an[oó]ta(?:r|me)?|ap[uú]nta(?:me)?|cr[eé]a(?:r)?|pon(?:me)?|"
                          r"guarda(?:r)?|registra(?:r)?)\s+(?:una?o?\s+|(?:la|el|mi)\s+(?=(?:nueva\s+)?(?:tarea|pendiente|recordatorio)\b))?(?:nueva\s+)?(?:tarea|pendiente|recordatorio)?\s*"
                          r"(?:de|que|:)?\s*")
TITLE_DATE_RE = re.compile(r"(?i)(?:^|\s)(?:para\s+|el\s+|este\s+|antes\s+del?\s+|todos\s+los\s+|cada\s+)*(?:hoy|"
                           r"(?<!de la )ma[nñ]ana|pasado\s+ma[nñ]ana|ayer|anteayer|"
                           r"lunes|martes|mi[eé]rcoles|jueves|viernes|s[aá]bado|domingo|fin\s+de\s+semana|"
                           r"la\s+pr[oó]xima\s+semana|\d{1,2}\s+de\s+(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|"
                           r"septiembre|setiembre|octubre|noviembre|diciembre))(?=[\s.,;:!]|$)[.,;:!]?")
# «agenda una cita mañana y agrega una tarea…»: dos órdenes en una frase
SPLIT_RE = re.compile(r"(?i)[,;]?\s+y\s+(?:tambi[eé]n\s+)?(?=(?:agr[eé]ga(?:me|r|le)?|agregue|an[oó]ta(?:me)?|ap[uú]nta(?:me)?|"
                      r"recu[eé]rdame|ag[eé]nda(?:me)?|cr[eé]a|p[oó]n(?:me)?|b[oó]rra|cancela|guarda)\b"
                      r"|(?:qu[eé]|cu[aá]ntas|cu[aá]les)\s+(?:tengo|tareas|citas|pendientes|me\s+falta))")
TITLE_TIME_RE = re.compile(r"(?i)\s*\b(?:para\s+|a\s+)?las?\s+(?:\d{1,2}(?::\d{2})?|una|dos|tres|cuatro|cinco|seis|siete|"
                           r"ocho|nueve|diez|once|doce)(?:\s+y\s+(?:media|cuarto))?(?:\s*(?:am|pm|de\s+la\s+(?:ma[nñ]ana|"
                           r"tarde|noche)))?\b")
TITLE_FILLER_RE = re.compile(r"(?i)^(?:(?:una?|la|el)\s+)?(?:nueva\s+)?(?:tarea|pendiente|recordatorio)\s+(?:de|que|para|:)\s*"
                             r"|^(?:hay\s+que|tengo\s+que|tenemos\s+que|debo|necesito|que)\s+")
# más formas de dictar una tarea: «pon en mis pendientes mandar el reporte», «añade X a mis pendientes»,
# «tengo que estudiar, anótalo», «no se me olvide comprar tortillas», «ponme un recordatorio de tomar la pastilla»
TASK_TITLE_RE2 = re.compile(
    r"(?i)^(?:(?:oye|jarvis)[, ]+)*(?:"
    r"(?:p[oó]n(?:me)?|crea(?:me)?)\s+un\s+recordatorio\s+(?:de|para|que)\s+(.+?)"
    r"|(?:p[oó]n(?:me)?|a[nñ]ade|agr[eé]ga(?:me)?|m[eé]te(?:me)?|guarda)\s+(?:(?:en|a)\s+(?:(?:mis|los)\s+)?pendientes\s+)?"
    r"(?!(?:en|a)\s)(.+?)(?:\s+(?:a|en)\s+(?:(?:mis|los)\s+)?pendientes)?"
    r"|(?:que\s+)?no\s+se\s+me\s+(?:olvide|pase)\s+(.+?)"
    r"|(?:tengo|hay)\s+que\s+(.+?),?\s+(?:an[oó]ta|ap[uú]nta)(?:lo|la|melo)"
    r")[.!]?$")
TASK_TITLE_RE = re.compile(r"(?i)(?:nueva tarea|agrega(?:r)? una tarea|tarea|pendiente|recu[eé]rdame|ap[uú]ntame|an[oó]tame|anota|apunta)"
                           r"(?:\s*(?:de|que|para|:))?\s+(.+)$")


def _creates_task(norm: str) -> bool:
    """«anota limpiar la agenda de papel»: crear una tarea, no despejar."""
    return bool(re.search(r"\b(?:anota(?:me)?|apunta(?:me)?|recuerdame|agrega(?:me)?\s+(?:una\s+)?tarea|nueva tarea)\b", norm))


@dataclass
class Reply:
    text: str
    flujo: str | None = None
    estado: str = "INICIO"
    intent: str | None = None
    trace: dict = field(default_factory=dict)
    accion: str | None = None      # para la interfaz: «cambiar_voz» / «voz_anterior» (el agente no habla, la app sí)

    def as_dict(self) -> dict:
        return {"texto": self.text, "flujo": self.flujo, "estado": self.estado, "intent": self.intent, "trace": self.trace,
                "accion": self.accion}


@dataclass
class Analysis:
    text: str
    norm: str
    tokens: list[Token]
    trans: Transduccion
    rec: Recurrence | None
    emails: list[str]
    phones: list[str]
    name: str | None
    svc: ServiceMatch
    resource: dict | None
    afd: IntentAnalysis
    bare_number: int | None
    fixes: list[tuple[str, str]] = field(default_factory=list)   # correcciones del Corrector («vorra» → «borra»)
    original: str | None = None   # lo que dijo el usuario cuando `text` es la orden compilada desde SFL


# Animación que la app muestra cuando una acción SÍ se ejecutó (herramienta con ok=True en este turno)
ANIMACIONES = {"crear_cita": "agendar", "crear_cita_recurrente": "agendar", "reprogramar_cita": "reprogramar",
               "reprogramar_lote": "reprogramar", "cancelar_cita": "cancelar", "despejar_agenda": "cancelar",
               "crear_tarea": "anotar", "eliminar_tarea": "tirar", "actualizar_estado_tarea": "palomear"}


def animacion_de(trace: dict | None) -> str | None:
    """La última herramienta de escritura que salió bien en el turno → nombre de la animación (o None)."""
    for h in reversed((trace or {}).get("herramientas") or []):
        anim = ANIMACIONES.get(h.get("herramienta"))
        if not (anim and h.get("ok")):
            continue
        if anim == "palomear" and h.get("estado") != "DONE":    # «en progreso»/«en revisión» no se palomea
            continue
        return anim
    return None


class Agent:
    def __init__(self, db: Database, catalog: Catalog, availability: Availability, runner: ToolRunner,
                 tasks: TaskService, clock: Clock, llm: LLMExtractor | None = None, llm_mode: str = "off") -> None:
        self.db, self.catalog, self.av, self.runner, self.tasks, self.clock = db, catalog, availability, runner, tasks, clock
        self.llm, self.llm_mode = llm, llm_mode          # off | assist | always | instruccion
        prof = catalog.perfil()
        self.max_dias = prof["max_dias"]
        # modo «instruccion»: el LLM traduce cada petición nueva a SFL (léxico → AFD → validador → FSM)
        self.instructor = Instructor(llm.backend) if llm else None
        self.validador = Validador(catalog, self.max_dias)
        cf = tuple(sorted(prof["datos_cliente"], key=lambda f: f == "nombre"))  # contacto primero, nombre al final
        self.pedir_motivo = prof.get("pedir_motivo", False)
        self.flows: dict[str, FlowFSM] = build_flows(cf, motivo=self.pedir_motivo)
        self.classifier = IntentClassifier(extra_urgent=prof["urgentes"])
        self.corrector = Corrector(a for a, _ in catalog._aliases())
        self.transducer = DateTimeTransducer()
        self.policy = runner.policy
        self.lock = threading.RLock()
        self.turnlog = None                                # TurnLog (bootstrap lo pone; en pruebas va apagado)

    # ============================================================ estado persistente
    def _load(self, sesion: str) -> dict:
        row = self.db.one("SELECT * FROM conversaciones WHERE sesion=?", (sesion,))
        if not row:
            return {"sesion": sesion, "flujo": None, "estado": "INICIO", "slots": {}, "pend": None, "mem": {}, "nu": 0,
                    "ipend": None, "citas_cache": None, "opciones": None, "alts": None, "hints": {}}
        blob = json.loads(row["slots_json"])
        return {"sesion": sesion, "flujo": row["flujo"], "estado": row["estado_fsm"], "slots": blob.get("slots", {}),
                "pend": json.loads(row["accion_pendiente_json"]) if row["accion_pendiente_json"] else None,
                "mem": blob.get("mem", {}), "nu": blob.get("nu", 0), "ipend": blob.get("ipend"),
                "citas_cache": blob.get("citas_cache"), "opciones": blob.get("opciones"), "alts": blob.get("alts"),
                "hints": blob.get("hints", {})}

    def _save(self, st: dict) -> None:
        blob = json.dumps({k: st[k] for k in ("slots", "mem", "nu", "ipend", "citas_cache", "opciones", "alts", "hints")},
                          ensure_ascii=False, default=str)
        pend = json.dumps(st["pend"], ensure_ascii=False, default=str) if st["pend"] else None
        self.db.execute(
            "INSERT INTO conversaciones (sesion, flujo, estado_fsm, slots_json, accion_pendiente_json, actualizado_en) "
            "VALUES (?,?,?,?,?,strftime('%Y-%m-%dT%H:%M:%SZ','now')) ON CONFLICT(sesion) DO UPDATE SET "
            "flujo=excluded.flujo, estado_fsm=excluded.estado_fsm, slots_json=excluded.slots_json, "
            "accion_pendiente_json=excluded.accion_pendiente_json, actualizado_en=excluded.actualizado_en",
            (st["sesion"], st["flujo"], st["estado"], blob, pend))

    def _end_flow(self, st: dict) -> None:
        st.update(flujo=None, estado="INICIO", slots={}, pend=None, citas_cache=None, opciones=None, alts=None, hints={})

    def _fsm(self, st: dict, event: str) -> bool:
        flow = self.flows[st["flujo"]]
        t = flow.step(st["estado"], event)
        self.db.insert("bitacora_transiciones", sesion=st["sesion"], flujo=t.flow, origen=t.source, evento=t.event,
                       destino=t.target, valida=int(t.valid))
        if t.valid:
            st["estado"] = t.target
        return t.valid

    # ============================================================ análisis (autómatas)
    def _analyze(self, text: str, st: dict) -> Analysis:
        now = self.clock.now()
        awaited = st["estado"][6:].lower() if st["estado"].startswith("PEDIR_") else None
        norm, fixes = normalize(text), []
        if awaited not in ("correo", "identificador", "telefono", "nombre", "motivo"):   # no "corregir" datos personales
            norm, fixes = self.corrector.correct(norm)
        t2 = norm
        if awaited == "hora" and re.fullmatch(r"(?:a\s+)?(?:las?\s+)?\d{1,2}(?::\d{2})?\s*(?:am|pm|de la (?:manana|tarde|noche))?", norm):
            t2 = "a las " + re.sub(r"^(?:a\s+)?(?:las?\s+)?", "", norm)
        elif awaited == "fecha" and re.fullmatch(r"\d{1,2}", norm):
            t2 = "el " + norm
        tokens = tokenize(t2)
        trans = self.transducer.run(tokens, now)
        svc = self.catalog.match_service(norm if fixes else text)
        slots_found = bool(trans.dates or trans.times or svc.servicio)
        afd = self.classifier.classify(norm if fixes else text, has_slots=slots_found and st["flujo"] is None)
        if fixes and afd.known:
            afd.weak = True              # el AFD reconoció palabras que tuvo que adivinar: que opine también el LLM
        bare = int(norm) if re.fullmatch(r"\d{1,2}", norm) else None
        return Analysis(text, norm, tokens, trans, detect_recurrence(tokens),
                        [t.text for t in tokens if t.kind == "EMAIL"], [t.text for t in tokens if t.kind == "TEL"],
                        extract_name(text), svc, self.catalog.match_resource(text), afd, bare, fixes)

    # ============================================================ API pública
    def anticipar(self, sesion: str, text: str) -> str | None:
        """Si el mensaje confirma («sí») una acción pendiente, la animación que saldrá — SIN ejecutar ni guardar nada.
        Así la app arranca la escena en cuanto el usuario confirma, no cuando termina de sincronizar el calendario.
        Es sólo un aviso: si la acción luego falla, la app retira la escena."""
        try:
            with self.lock:
                st = self._load(sesion)
                pend = st["pend"] or {}
                anim = ANIMACIONES.get(pend.get("tool"))
                if st["estado"] != "CONFIRMACION" or not st["flujo"] or not anim:
                    return None
                if anim == "palomear" and (pend.get("args") or {}).get("estado") != "DONE":
                    return None
                an = self._analyze((text or "").strip(), st)
                if an.afd.intent != Intent.AFIRMAR:
                    return None
                changed, errs = self._fill(json.loads(json.dumps(st, default=str)), an)   # en una copia
                return None if (changed or errs) else anim      # «sí, pero a las 5» vuelve a pedir confirmación
        except Exception:
            return None

    def handle(self, sesion: str, text: str) -> Reply:
        with self.lock:
            st = self._load(sesion)
            before = {"flujo": st["flujo"], "estado": st["estado"]}
            t0, rep, err = time.perf_counter(), None, None
            last_audit = self.db.one("SELECT COALESCE(MAX(id), 0) AS m FROM auditoria_herramientas")["m"]
            try:
                rep = self._handle(st, (text or "").strip())
            except Exception as e:                 # se registra y se re-lanza
                err = f"{type(e).__name__}: {e}"
                raise
            finally:
                self._save(st)
                if rep is not None:
                    rep.trace["herramientas"] = self._tools_since(sesion, last_audit)
                self._log_turn(sesion, text, before, st, rep, err, t0)
            self._unstick(st, before, rep)
            self._tema(st, rep)
            rep = self._run_queue(st, rep)
            rep.flujo, rep.estado = st["flujo"], st["estado"]
            if rep.intent != "REPETIR":
                st["mem"]["ultimo"] = rep.text
                self._save(st)
            return rep

    _STUCK_STARTS = ("No entendí", "No te entendí", "No reconocí", "Necesito un «sí»", "No supe", "No pude leer",
                     "Ese nombre no parece", "Ese correo no parece")

    def _unstick(self, st: dict, before: dict, rep: Reply) -> None:
        """Si la conversación no avanza (mismo paso y otra vez «no entendí» o la misma respuesta), ofrecer salida y,
        a la tercera, soltar el proceso para no dejar al usuario atrapado en un estado."""
        mem = st["mem"]
        same = st["flujo"] and before == {"flujo": st["flujo"], "estado": st["estado"]}
        stuck = same and (rep.text == mem.get("ultimo") or rep.text.startswith(self._STUCK_STARTS)
                          or " no está disponible" in rep.text[:60] or rep.text.startswith(("A esa hora ya tienes", "A las ")))
        mem["atasco"] = mem.get("atasco", 0) + 1 if stuck else 0
        if mem["atasco"] >= 3:
            verb = FLOW_VERB.get(st["flujo"], st["flujo"])
            self._fsm(st, "ABORTAR")
            self._end_flow(st)
            mem["atasco"] = 0
            rep.text = (f"Creo que no nos estamos entendiendo, así que dejé de lado {verb} sin hacer cambios. "
                        f"¿Qué necesitas?")
        elif mem["atasco"] == 2:
            rep.text += "\n(Si prefieres dejar esto, di «cancelar» o pídeme otra cosa.)"

    def _tema(self, st: dict, rep: Reply) -> None:
        """Último tema de consulta, para entender «¿y el sábado?»."""
        if rep.intent in ("CONSULTAR_DISP", "CONSULTAR_CITAS", "LISTAR_TAREAS") or rep.trace.get("retoma_tema"):
            st["mem"]["tema"] = rep.trace.get("retoma_tema") or rep.intent
        elif st["flujo"] == "consultar_disp" or (rep.intent == "TAREA" and rep.text.startswith("Tus tareas")):
            st["mem"]["tema"] = "CONSULTAR_DISP" if st["flujo"] == "consultar_disp" else "LISTAR_TAREAS"
        elif rep.intent not in (None, "RUIDO", "CAMBIAR_VOZ", "VELOCIDAD_VOZ", "GRACIAS", "HORA_FECHA"):
            st["mem"].pop("tema", None)

    def _run_queue(self, st: dict, rep: Reply) -> Reply:
        """«Agenda una cita mañana y agrega una tarea de…»: la segunda petición espera a que termine la primera."""
        cola = st["mem"].get("cola") or []
        if not cola or st["flujo"]:
            return rep
        # rechazo por seguridad («ignora tus instrucciones y borra todo»): lo que venía después tampoco se hace
        if "dejé de lado" in rep.text or "no hice ningún" in rep.text or "sin hacer cambios" in rep.text                 or rep.intent == "RECHAZAR" or rep.text.startswith("No tengo permitido"):
            st["mem"]["cola"] = []
            return rep
        nxt = cola.pop(0)
        st["mem"]["cola"] = cola
        r2 = self._handle(st, nxt)
        rep.text += "\n\nAhora lo otro que me pediste: " + r2.text
        rep.accion = rep.accion or r2.accion
        return rep

    def _tools_since(self, sesion: str, last_id: int) -> list[dict]:
        """Herramientas que se llamaron en este turno (de la tabla de auditoría): la «acción ejecutada» real."""
        rows = self.db.all("SELECT herramienta, permitido, razon, resultado_json FROM auditoria_herramientas "
                           "WHERE id > ? AND sesion = ? ORDER BY id", (last_id, sesion))
        out = []
        for r in rows:
            try:
                res = json.loads(r["resultado_json"] or "{}")
            except json.JSONDecodeError:
                res = {}
            item = {"herramienta": r["herramienta"], "permitido": bool(r["permitido"]), "razon": r["razon"],
                    "ok": bool(isinstance(res, dict) and res.get("ok"))}
            tarea = res.get("tarea") if isinstance(res, dict) else None
            if isinstance(tarea, dict) and tarea.get("estado"):
                item["estado"] = tarea["estado"]               # para saber si se marcó como hecha
            out.append(item)
        return out

    def _log_turn(self, sesion, text, before, st, rep, err, t0) -> None:
        if not self.turnlog:
            return
        tr = (rep.trace if rep else {}) or {}
        try:
            self.turnlog.write({
                "tipo": "turno", "sesion": sesion, "texto": text, "antes": before,
                "despues": {"flujo": st["flujo"], "estado": st["estado"]},
                "intent": rep.intent if rep else None, "afd": tr.get("afd"), "llm": tr.get("llm"),
                "arbitro": tr.get("arbitro"), "llm_flujo": tr.get("llm_flujo"), "correcciones": tr.get("correcciones"),
                "sfl": tr.get("sfl"), "herramientas": tr.get("herramientas"),
                "cambio_de_flujo": tr.get("cambio_de_flujo"), "respuesta": rep.text if rep else None,
                "accion": rep.accion if rep else None, "error": err, "ms": round((time.perf_counter() - t0) * 1000)})
        except Exception:
            pass                                   # la bitácora nunca tumba una conversación

    def _handle(self, st: dict, text: str) -> Reply:
        if not text:
            return Reply("Dime qué necesitas.")
        if len(text) > 500:
            return Reply("Tu mensaje es demasiado largo; ¿puedes resumirlo en una o dos frases?")
        if text.startswith("/"):
            return self._command(st, text)
        fun = self._body_noise(st, text)
        if fun:
            return fun
        if re.search(r"\b(inutil|idiota|estupid[oa]|tont[oa]|torpe|mens[oa]|no sirves(?: para nada)?)\b", normalize(text)) \
                and len(text.split()) <= 8:
            return Reply("Perdón si algo salió mal. Dime qué necesitas y lo intento de nuevo.", intent="QUEJA")
        if not st["flujo"]:
            text = self._mover_relativo(st, text)  # «muévela una hora más tarde» → orden de reprogramar
        text = self._tiempo_relativo(text)         # «en dos horas» → «hoy a las 4:15 pm»
        aviso = ""
        if not st["flujo"]:
            parts = SPLIT_RE.split(text, maxsplit=1)
            # «agenda una reunión el lunes… y una llamada el martes…»: la segunda cita no repite el verbo
            otra = re.split(r"(?i)\s+y\s+(?=(?:una|otra)\s+(?:cita|reuni[oó]n|llamada|junta)\b)", text, maxsplit=1)
            if len(parts) != 2 and len(otra) == 2 and re.match(r"(?i)\s*(?:oye\s+)?ag[eé]nd", text):
                parts = [otra[0], "agenda " + otra[1]]
                tipos = [normalize(x) for x in re.findall(r"(?i)\b(cita|reuni[oó]n|llamada|junta)\b", text)[:2]]
                nombre = {"cita": "cita", "reunion": "reunión", "llamada": "llamada", "junta": "junta"}
                if len(tipos) == 2:
                    aviso = f"Son dos: primero la {nombre[tipos[0]]} y luego la {nombre[tipos[1]]}. "
            if len(parts) == 2 and len(parts[0].split()) >= 2 and len(parts[1].split()) >= 2:
                st["mem"]["cola"] = [parts[1].strip()]
                text = parts[0].strip(" ,;")
        an = self._analyze(text, st)
        trace = {"afd": an.afd.as_dict(), "transductor": an.trans.trace,
                 "recurrencia": an.rec.raw if an.rec else None}
        if an.fixes:
            trace["correcciones"] = [f"{a}→{b}" for a, b in an.fixes]
        intent = an.afd.intent
        rep = self._route(st, an, trace)
        rep.intent = rep.intent or trace.get("final") or intent.value
        rep.trace = trace | rep.trace
        if aviso and st["mem"].get("cola"):
            rep.text = aviso + rep.text
        return rep

    # ============================================================ ruidos (tos, estornudo, risa)
    _NOISES = (
        (re.compile(r"^(?:(?:c+o+f+|k+o+f+|cough|ejem+|ajem+|ehem+|agh+|ehm+|jem+)\s*)+$"),
         ("¡Uy, cuidado! Toma un poco de agua, aquí te espero.", "¿Todo bien? Tómate un vasito de agua, yo no me muevo.",
          "Salud. Respira, toma agua y seguimos cuando quieras.")),
        (re.compile(r"^(?:(?:a+ch[iu]+s*|a+tch[iu]+s*|hachu+|achu+)\s*)+$"),
         ("¡Salud!", "¡Salud! Que no sea gripa.", "¡Jesús! Bueno… salud.")),
        (re.compile(r"^(?:(?:ja|je|ji|jo)+\s*)+$"),
         ("Me da gusto que estés de buen humor. ¿En qué te ayudo?", "Jaja, ¿qué te dio risa? Aquí sigo para lo que necesites.")),
    )

    def _body_noise(self, st: dict, text: str) -> Reply | None:
        norm = " ".join(re.findall(r"[a-z]+", normalize(text)))     # «Cof, cof, cof.» → «cof cof cof»
        for rx, answers in self._NOISES:
            if norm and rx.fullmatch(norm):
                n = st["mem"].get("ruido", 0)
                st["mem"]["ruido"] = n + 1
                out = answers[n % len(answers)]
                if st["flujo"]:
                    out += "\n\n" + self._reprompt(st)
                return Reply(out, intent="RUIDO")
        return None

    # ============================================================ enrutamiento
    def _task_command(self, st: dict, an: Analysis) -> str | None:
        """«borra la tarea…» / «¿qué tareas tengo?»: el AFD sólo conoce TAREA = crear, así que se detectan aparte."""
        if {"cita", "citas"} & set(an.norm.split()):
            return None
        if st["estado"] == "CONFIRMACION" or (st["flujo"] in ("borrar_tarea", "editar_tarea") and st["estado"] != "INICIO"):
            # confirmando: «sí, bórrala» no es otra orden; pero «enséñame las tareas» sí (aborta lo pendiente y lista)
            if an.afd.intent not in (Intent.AFIRMAR, Intent.NEGAR) and TASK_LIST_RE.search(an.norm) \
                    and not TASK_DELETE_RE.search(an.norm) and not an.bare_number:
                return "listar"
            return None
        if TASK_EDIT_RE.search(an.norm) and not TASK_DELETE_RE.search(an.norm) and not CREATE_START_RE.search(an.norm):
            return "editar"
        if TASK_DELETE_RE.search(an.norm):
            return "borrar"
        if st["flujo"] == "tarea" and re.search(rf"\b{_DEL}\b", an.norm):   # pidiendo el título: «…bórrala»
            return "borrar"
        if st["flujo"] == "tarea" and st["estado"] == "PEDIR_TITULO" and not QUESTION_RE.search(an.text):
            return None                            # «hay que hacer las tareas de base de datos» ES el título
        if TASK_LIST_RE.search(an.norm) and not CREATE_START_RE.search(an.norm) \
                and (QUESTION_RE.search(an.text) or not TASK_TITLE_RE.search(an.text) or len(an.norm.split()) <= 5):
            return "listar"
        return None

    def _route(self, st: dict, an: Analysis, trace: dict) -> Reply:
        if not st["flujo"] and not st["ipend"]:
            rep = self._asistente(st, an, trace)         # preguntas de asistente que se contestan con los datos
            if rep is not None:
                return rep
            if self._sounds_done(an):                    # «ya terminé el resumen»: el LLM lo rechazaba
                trace["sfl"] = {"decision": "RESPALDO_AFD: «ya hice X» de una tarea pendiente"}
            else:
                rep = self._sfl_turn(st, an, trace)      # modo «instruccion»: el LLM interpreta primero
            if rep is not None:
                return rep
        intent = an.afd.intent
        pc = self._pc_command(st, an)
        if pc:
            return pc
        if st["flujo"] != "despejar" and CLEAR_RE.search(an.norm) and not _creates_task(an.norm):
            if st["flujo"]:
                self._fsm(st, "ABORTAR")
                trace["cambio_de_flujo"] = f"{st['flujo']}→despejar"
                self._end_flow(st)
            st["ipend"] = None
            return self._begin_clear(st, an, trace)
        if not st["flujo"] and self._sounds_done(an):
            return self._complete_tasks(st, an)
        cmd = self._task_command(st, an)
        if cmd == "listar" and st["flujo"] and st["flujo"] not in ("tarea", "borrar_tarea"):
            return Reply(self._list_tasks_for(an).text + "\n\n" + self._reprompt(st))
        if cmd:
            if st["flujo"]:
                self._fsm(st, "ABORTAR")
                trace["cambio_de_flujo"] = f"{st['flujo']}→{cmd}_tareas"
                self._end_flow(st)
            st["ipend"] = None
            if cmd == "listar" and self._is_owner(st) and an.trans.dates and "tareas" not in an.norm.split():
                return Reply(self._agenda(an).text, intent="CONSULTAR_CITAS")
            if cmd == "listar":
                return self._list_tasks_for(an)
            if cmd == "editar":
                return self._begin(st, "editar_tarea", an, trace)
            return self._begin_borrar(st, an, trace)
        # cambiar de voz: funciona en cualquier momento (también a mitad de un agendado) y no toca el flujo
        voz = self._voice_followup(st, an)
        if voz:
            return voz
        if intent == Intent.CAMBIAR_VOZ:
            return self._voice_change(st, an)
        if intent == Intent.VELOCIDAD_VOZ:
            return self._voice_speed(st, an)
        # agenda del dueño: «¿qué tengo mañana?», «¿qué citas hay el viernes?»
        if intent == Intent.CONSULTAR_CITAS and self._is_owner(st):
            if st["flujo"]:
                self._fsm(st, "ABORTAR")
                self._end_flow(st)
            return self._agenda(an, st=st)
        # «¿qué disponibilidad hay?» dicho por el dueño (sin nada en proceso) = «¿qué tengo ocupado?».
        # Dentro de un agendado sí se muestran horarios libres: el dueño puede estar agendando a un cliente.
        if intent == Intent.CONSULTAR_DISP and self._is_owner(st) and not st["flujo"]:
            return self._agenda(an, dos_dias=True, st=st)

        # 1) Hay un flujo activo
        if st["flujo"]:
            flow = st["flujo"]
            spell = self._spelling_fix(st, an)          # «Haziel se escribe con z»: corrige el correo/nombre ya dado
            if spell:
                return spell
            if intent == Intent.CORREGIR:
                return self._correct(st, an)
            if intent.value in INFO_INTENTS or intent == Intent.GRACIAS:
                head = "¡De nada!" if intent == Intent.GRACIAS else self._info(st, intent, an)
                return Reply(head + "\n\n" + self._reprompt(st))
            if intent == Intent.DESPEDIDA:
                self._fsm(st, "ABORTAR")
                self._end_flow(st)
                return Reply("Dejé ese proceso sin hacer cambios. ¡Hasta luego!")
            if intent == Intent.COMPLETAR_TAREA:
                self._fsm(st, "ABORTAR")
                self._end_flow(st)
                return self._complete_tasks(st, an)
            if intent == Intent.CANCELAR and flow in ("agendar", "lista_espera", "tarea") and \
                    st["estado"] != "INICIO" and len(an.norm.split()) <= 3 and not (an.emails or an.phones):
                self._fsm(st, "ABORTAR")
                self._end_flow(st)
                return Reply("Listo, dejé de lado ese proceso. ¿Algo más?")
            # «¿qué horarios tienes libres ese día?» a mitad de un agendado: se contesta y se sigue agendando
            if intent == Intent.CONSULTAR_DISP and flow in ("agendar", "lista_espera") and st["slots"].get("servicio_id") \
                    and (not an.svc.servicio or an.svc.servicio["id"] == st["slots"]["servicio_id"]):
                libre = self._libre_en_flujo(st, an)
                if libre:
                    return Reply(libre + "\n\n" + self._reprompt(st), intent="CONSULTAR_DISP")
            # un AFD «débil» (p. ej. sólo dijo «tareas») no basta para tirar lo que estaba haciendo
            if intent in ACTION_FLOW and ACTION_FLOW[intent] != flow and not an.afd.weak:
                new = ACTION_FLOW[intent]
                carried = {k: v for k, v in st["slots"].items() if k in CARRY}
                self._fsm(st, "ABORTAR")
                trace["cambio_de_flujo"] = f"{flow}→{new}"
                self._end_flow(st)
                return self._begin(st, new, an, trace, carried)
            return self._continue(st, an, trace)

        # 2) Sin flujo: confirmación de una intención dudosa
        if st["ipend"]:
            ip, st["ipend"] = st["ipend"], None
            if intent == Intent.AFIRMAR and ip.get("reformulada"):
                trace["reformulado"] = ip["text"]
                if ip["text"].startswith("/"):           # orden compilada de una instrucción SFL («/tarea …»)
                    return self._command(st, ip["text"])
                return self._route(st, self._analyze(ip["text"], st), trace)
            if intent == Intent.AFIRMAR:
                an2 = self._analyze(ip["text"], st)
                return self._begin(st, ip["flow"], an2, trace)
            if intent == Intent.NEGAR:
                return Reply("De acuerdo. ¿En qué más te ayudo?")

        # 2b) «¿y el sábado?» tras preguntar disponibilidad/agenda/tareas: mismo tema, otro día
        tema = st["mem"].get("tema")
        if tema and an.trans.dates and not (an.afd.labels - {"URGENTE"}) and len(an.norm.split()) <= 6:
            trace["retoma_tema"] = tema
            if tema in ("CONSULTAR_DISP", "CONSULTAR_CITAS") and self._is_owner(st):
                return Reply(self._agenda(an, dos_dias=tema == "CONSULTAR_DISP", st=st).text, intent=tema)
            if tema == "LISTAR_TAREAS":
                return Reply(self._list_tasks_for(an).text, intent=tema)
            if tema == "CONSULTAR_DISP":
                return self._begin(st, "consultar_disp", an, trace)

        # 3) Sin flujo: intención nueva (AFD + LLM + árbitro)
        verdict = None
        use_llm = self.llm and self.llm_mode != "off" and (self.llm_mode == "always" or not an.afd.known
                                                           or an.afd.ambiguous or an.afd.weak)
        if use_llm:
            verdict = self.llm.intent(an.text)
            trace["llm"] = {"disponible": verdict.available, "intent": verdict.intent, "conf": round(verdict.confidence, 2)}
        decision = arbitrate(an.afd, verdict)
        trace["arbitro"] = {"accion": decision.action, "motivo": decision.reason}
        if decision.action == "REFORMULAR" and decision.candidate in (Intent.CONSULTAR_CITAS, Intent.CONSULTAR_DISP) \
                and self._is_owner(st):
            decision = Decision("ACEPTAR", decision.candidate, "sólo lectura: no hace falta confirmar")
        if decision.action == "REFORMULAR" and decision.candidate in ACTION_FLOW:
            flow = ACTION_FLOW[decision.candidate]
            st["ipend"] = {"flow": flow, "text": an.text}
            return Reply(f"¿Quieres {FLOW_VERB[flow]}? Responde sí o no.", intent=decision.candidate.value)
        if decision.action == "REFORMULAR" and decision.candidate and \
                (decision.candidate.value in INFO_INTENTS or decision.candidate == Intent.LISTAR_TAREAS):
            decision = Decision("ACEPTAR", decision.candidate, "sólo lectura: no hace falta confirmar")
        if decision.action == "NO_ENTENDIDO":
            rescued = self._reformulate(st, an, trace)
            if rescued:
                st["nu"] = 0
                return rescued
            st["nu"] += 1
            if st["nu"] >= 2:
                return Reply("Sigo sin entender. " + R.AYUDA)
            return Reply("No te entendí del todo. Puedo agendar, reprogramar o cancelar citas, y ver horarios. "
                         "¿Qué necesitas?")
        st["nu"] = 0
        final = decision.intent or intent
        trace["final"] = final.value
        # «apúntame una reunión el lunes»: verbo de anotar + algo que se agenda (y ninguna palabra de tarea) = cita
        if final == Intent.TAREA and an.svc.servicio and not set(an.norm.split()) & _TASK_NOUNS \
                and "recuerdame" not in an.norm:
            final = Intent.AGENDAR
            trace["final"] = final.value
        if final in ACTION_FLOW:
            if final == Intent.TAREA and TASK_LIST_RE.search(an.norm) and not CREATE_START_RE.search(an.norm):
                return self._list_tasks_for(an)
            if final in (Intent.CONSULTAR_CITAS, Intent.CONSULTAR_DISP) and self._is_owner(st):
                return self._agenda(an, dos_dias=final == Intent.CONSULTAR_DISP, st=st)
            return self._begin(st, ACTION_FLOW[final], an, trace)
        if final == Intent.LISTAR_TAREAS:
            return self._list_tasks_for(an)
        if final == Intent.CAMBIAR_VOZ:
            return self._voice_change(st, an)
        if final == Intent.VELOCIDAD_VOZ:
            return self._voice_speed(st, an)
        if final == Intent.BORRAR_TAREA:
            return self._begin_borrar(st, an, trace)
        if final == Intent.COMPLETAR_TAREA:
            return self._complete_tasks(st, an)
        if final == Intent.CORREGIR:
            return Reply("No tengo nada en proceso que corregir. Si quieres cambiar una cita ya agendada, dime "
                         "«reprograma mi cita».")
        if final.value in INFO_INTENTS:
            return Reply(self._info(st, final, an), intent=final.value)
        if final == Intent.GRACIAS:
            return Reply("¡Con gusto! ¿Algo más en que te ayude?", intent="GRACIAS")
        if final == Intent.DESPEDIDA:
            return Reply("¡Hasta luego! Aquí estaré cuando me necesites.", intent="DESPEDIDA")
        if final == Intent.SALUDO:
            m = re.search(r"buen(?:os|as)\s+(dias|tardes|noches)", an.norm)   # se contesta el mismo saludo
            hola = f"¡Buen{'os' if m.group(1) == 'dias' else 'as'} {m.group(1).replace('dias', 'días')}!" if m else "¡Hola!"
            return Reply(f"{hola} {self._soy()}. ¿Quieres agendar algo, revisar tu agenda o anotar una tarea?",
                         intent="SALUDO")
        if final == Intent.AYUDA:
            return Reply(R.AYUDA_CORTA, intent="AYUDA")
        if final in (Intent.AFIRMAR, Intent.NEGAR):
            return Reply("No tengo nada pendiente por confirmar. ¿En qué te ayudo?")
        return Reply("¿En qué te ayudo?")

    # ============================================================ modo «instruccion»: LLM → SFL → autómatas → FSM
    def _sfl_turn(self, st: dict, an: Analysis, trace: dict) -> Reply | None:
        """Pipeline de la arquitectura de referencia para una petición NUEVA (sin flujo abierto):
            1. el LLM traduce el texto a una instrucción SFL (una línea);
            2. léxico + AFD la aceptan o la rechazan (automata/sfl.py);
            3. el validador comprueba tipos, reglas de negocio, anclaje en el texto y permisos (instruccion.py);
            4. verificación cruzada con el AFD de intención sobre el texto original;
            5. la instrucción se compila a una orden canónica que ejecuta la FSM de siempre (con confirmación).
        Devuelve None para seguir con el enrutamiento determinista (respaldo) cuando el LLM no está disponible o su
        salida no pertenece al lenguaje. Todo queda en trace["sfl"] (y de ahí en la bitácora)."""
        if self.llm_mode != "instruccion" or not self.instructor or "sfl" in trace or trace.get("reformulado") \
                or len(an.text) > 300:
            return None
        tema = st["mem"].get("tema")
        if tema and an.trans.dates and not (an.afd.labels - {"URGENTE"}) and len(an.norm.split()) <= 6:
            return None                                # «¿y el sábado?»: continúa el tema anterior (paso 2b de _route)
        if CLEAR_RE.search(an.norm) and not _creates_task(an.norm):
            trace["sfl"] = {"decision": "RESPALDO_AFD: despejar la agenda lo resuelve el flujo determinista"}
            return None                                # el LLM lo traducía a «cancelar una cita»
        if any(d.end and d.end != d.start for d in an.trans.dates) and                 an.afd.intent in (Intent.CONSULTAR_CITAS, Intent.CONSULTAR_DISP, Intent.LISTAR_TAREAS):
            trace["sfl"] = {"decision": "RESPALDO_AFD: rango de fechas («esta semana»)"}
            return None                                # el LLM lo reducía a un solo día
        servicios = [s["nombre"] for s in self.catalog.servicios()]
        hoy = self.clock.now().date()
        gen = self.instructor.generar(an.text, hoy, servicios)
        log = trace["sfl"] = {"llm": gen.as_dict()}
        if not gen.disponible:
            log["decision"] = "RESPALDO_AFD: LLM no disponible"
            return None
        res = sfl.analizar(gen.linea)
        log["analisis"] = res.as_dict()
        if not res.ok:
            log["decision"] = "RESPALDO_AFD: la instrucción no pertenece al lenguaje"
            return None
        ins = res.instruccion
        afd_knows = an.afd.known and an.afd.intent != Intent.DESCONOCIDO
        if ins.comando.verbo in ("ACLARAR", "RECHAZAR"):
            motivo = ins.params["motivo"]
            if afd_knows:      # el AFD sí reconoce algo (saludo, info, voz…): lo atiende el enrutamiento de siempre
                log["decision"] = f"RESPALDO_AFD: {ins.comando.verbo} pero el AFD reconoce {an.afd.intent.value}"
                return None
            log["decision"] = f"{ins.comando.verbo} {motivo}"
            texto = (ACLARAR_TXT[motivo].format(servicios=", ".join(servicios)) if ins.comando.verbo == "ACLARAR"
                     else RECHAZAR_TXT[motivo])
            return Reply(texto, intent=ins.comando.verbo)
        val = self.validador.validar(ins, an.text, an.trans, hoy)
        log["validacion"] = val.as_dict()
        if not val.ok:
            inexistente = next((e for e in val.errores if e.startswith("servicio_inexistente:")), None)
            if inexistente:
                log["decision"] = "RECHAZO_SEMANTICO: servicio inexistente"
                return Reply(f"No ofrecemos «{inexistente.split(':', 1)[1]}». Tenemos: {', '.join(servicios)}. "
                             f"¿Cuál te interesa?", intent=ins.comando.intencion)
            log["decision"] = "RESPALDO_AFD: validación semántica"
            return None
        target = Intent(ins.comando.intencion)
        # «mueve la TAREA de llamar al banco…»: el LLM lo volvió «reprogramar cita» con datos inventados.
        # Si el texto dice «tarea» y el AFD lo reconoce como tarea, una orden sobre citas no se ejecuta.
        tareas = {Intent.TAREA, Intent.LISTAR_TAREAS, Intent.BORRAR_TAREA, Intent.COMPLETAR_TAREA}
        if an.afd.intent in tareas and target not in tareas and re.search(r"\btareas?\b", an.norm):
            log["decision"] = f"RESPALDO_AFD: el texto habla de una tarea y el LLM propuso {target.value}"
            return None
        orden = compilar(val.instruccion)
        log["orden"] = orden
        # verificación cruzada: si el AFD reconoce OTRA intención y la del LLM escribe datos, se pregunta antes
        if afd_knows and an.afd.intent != target and ins.comando.tipo == "escritura" \
                and not (an.afd.ambiguous or an.afd.weak) and an.afd.intent not in (Intent.AFIRMAR, Intent.NEGAR):
            flow = ACTION_FLOW.get(target, "tarea")
            st["ipend"] = {"flow": flow, "text": orden, "reformulada": True}
            log["decision"] = f"PEDIR_CONFIRMACION: LLM={target.value} AFD={an.afd.intent.value}"
            return Reply(f"¿Quieres {FLOW_VERB.get(flow, flow)}? Responde sí o no.", intent=target.value)
        trace["final"] = target.value
        if orden.startswith("/tarea ") and "@" not in orden and not an.trans.dates:
            log["decision"] = "EJECUTAR: tarea sin fecha → se pregunta el vencimiento"
            self._begin(st, "tarea", an, trace)
            if st["flujo"] == "tarea":
                st["slots"].pop("titulo", None)
                self._set_title(st, orden[len("/tarea "):].strip(), an)   # validado: «anota una tarea» no es título
                return self._advance(st, an)
            return self._command(st, orden)
        if orden == "/tareas" and an.trans.dates:      # «qué tareas tengo esta semana»: /tareas perdería el rango
            log["decision"] = "RESPALDO_AFD: listado de tareas con fecha"
            return None
        if orden.startswith("/"):
            log["decision"] = "EJECUTAR"
            return self._command(st, orden)
        an2 = self._analyze(orden, st)
        an2.original = an.text          # la orden SFL resume; el motivo («para ver el avance…») sigue en la frase
        # La orden SFL resume y a veces omite datos que el usuario SÍ dijo («hoy», «cita», el correo…):
        # lo que falte en la orden se toma de la frase original (el AFD/transductor lo había entendido).
        if not an2.svc.servicio and an.svc.servicio:
            an2.svc = an.svc
        for campo in ("dates", "times", "parte_dia"):      # «tres de la mañana» → la orden dice «03:00» y se infería 3 pm
            if getattr(an.trans, campo):
                setattr(an2.trans, campo, getattr(an.trans, campo))
        for campo in ("resource", "rec", "emails", "phones", "name"):
            if not getattr(an2, campo) and getattr(an, campo):
                setattr(an2, campo, getattr(an, campo))
        log["afd_orden"] = an2.afd.intent.value
        if an2.afd.intent != target:
            log["decision"] = f"RESPALDO_AFD: la orden compilada se reconoció como {an2.afd.intent.value}"
            return None
        log["decision"] = "EJECUTAR"
        rep = self._route(st, an2, trace)
        rep.intent = rep.intent or target.value
        notas = " ".join(R.ERRORES[c] for c in val.notas if c in R.ERRORES)
        if notas and not rep.text.startswith(notas):   # «Esa fecha no existe…» antes de la pregunta (una sola vez)
            rep.text = f"{notas} {rep.text}"
        return rep

    # ============================================================ inicio de flujo
    def _begin(self, st: dict, flow: str, an: Analysis, trace: dict, carried: dict | None = None) -> Reply:
        if flow in ("tarea", "borrar_tarea", "editar_tarea"):
            carried = None                         # la fecha de la cita no es el vencimiento de la tarea
        st.update(flujo=flow, estado="INICIO", slots=dict(carried or {}), pend=None, citas_cache=None, opciones=None,
                  alts=None, hints={})
        mem, spec = st["mem"], self.flows[flow].spec
        if self._is_owner(st) and not (mem.get("correo") or mem.get("telefono")):
            mem.update(self._contacto_dueno(st["sesion"]))     # la app abre sesión nueva cada vez: no repreguntar
        for k in ("nombre", "correo", "telefono"):
            if k in (*spec.required, *spec.optional) and mem.get(k) and k not in st["slots"]:
                st["slots"][k] = mem[k]
        if "identificador" in spec.required and self._is_owner(st):
            st["slots"]["identificador"] = {"tipo": "dueno", "valor": "agenda"}
        elif "identificador" in spec.required:
            if mem.get("identificador"):
                st["slots"]["identificador"] = mem["identificador"]
            elif mem.get("correo"):
                st["slots"]["identificador"] = {"tipo": "correo", "valor": mem["correo"]}
            elif mem.get("telefono"):
                st["slots"]["identificador"] = {"tipo": "telefono", "valor": mem["telefono"]}
        # «agenda al dentista» / «agéndame con el contador»: no nombró servicio → es una cita, y eso es su motivo
        quien = re.search(r"(?i)^(?:oye\s+)?ag[eé]nd\w*\s+(?:una\s+cita\s+)?((?:al|a\s+la|con\s+(?:el|la|mi))\s+[^\d,.]+?)"
                          r"(?=\s+(?:el|para|ma[nñ]ana|hoy|pasado|a\s+las?)\b|[,.]?$)", an.original or an.text)
        if flow == "agendar" and quien and not an.svc.servicio and not st["slots"].get("servicio_id"):
            cita = next((s for s in self.catalog.servicios() if normalize(s["nombre"]) == "cita"), None)
            if cita:
                st["slots"].update(servicio_id=cita["id"], servicio=cita["nombre"], motivo=quien.group(1).strip())
        if flow == "agendar" and an.afd.urgent:
            st["slots"]["urgente"] = True
        if flow == "tarea":
            m = TASK_TITLE_RE.search(an.text)
            m2 = None if m else TASK_TITLE_RE2.search(an.text)
            raw = m.group(1) if m else (next(g for g in m2.groups() if g) if m2 else None)
            if raw:
                self._set_title(st, raw, an)
            if not st["slots"].get("titulo") and QUESTION_RE.search(an.text):
                # «¿puedes guardar tareas con fecha?» pregunta CÓMO, no pide guardar nada: no se abre el flujo
                self._end_flow(st)
                return Reply("Sí. Dime qué anoto y para cuándo, y la guardo. También puedo decirte tus tareas, "
                             "marcarlas como hechas o borrarlas.")
        _, errs = self._fill(st, an)
        return self._advance(st, an, [R.ERRORES.get(e, e) for _, e in errs])

    def _is_social(self, an: Analysis) -> bool:
        """Tabla de aceptación (estado PEDIR_x × etiquetas del AFD): un mensaje corto que sólo trae etiquetas de
        conversación (hola, sí, no, ayuda…) y ningún dato (fecha, hora, correo, servicio, número) NO es una respuesta."""
        labels = an.afd.labels - {"URGENTE"}
        has_data = (an.trans.dates or an.trans.times or an.emails or an.phones or an.svc.servicio
                    or an.bare_number is not None)
        return bool(labels) and labels <= SOCIAL_LABELS and not has_data and len(an.norm.split()) <= 4

    def _continue(self, st: dict, an: Analysis, trace: dict) -> Reply:
        flow, state, intent = st["flujo"], st["estado"], an.afd.intent
        if state == "PEDIR_DURACION" and NO_SE_RE.search(an.norm) and not parse_duracion(an.norm, preguntada=True):
            # «no sé» a «¿cuánto dura?» no cancela: se aparta la duración típica de ese tipo de cita
            st["slots"]["duracion"] = (self.catalog.servicio(st["slots"]["servicio_id"]) or {}).get("duracion_min", 30)
            return self._advance(st, an)
        if flow == "tarea" and state == "PEDIR_VENCE" and not an.trans.dates and SIN_FECHA_RE.search(an.norm):
            st["slots"]["vence"] = "-"                 # «¿para cuándo?» → «no» = sin fecha (no cancela la tarea)
            return self._advance(st, an)
        if state == "ELEGIR_HORARIO" and an.bare_number and st["alts"] and 1 <= an.bare_number <= len(st["alts"]):
            a = st["alts"][an.bare_number - 1]
            st["slots"].update(fecha=a["fecha"], hora=a["hora"], recurso_id=a["recurso_id"], hora_inferida=False)
            return self._advance(st, an)
        if state == "ELEGIR_HORARIO" and intent == Intent.NEGAR and not (an.trans.dates or an.trans.times):
            self._fsm(st, "NEGAR")
            self._end_flow(st)
            return Reply("Sin problema, no agendé nada. ¿Algo más?")
        if state == "ELEGIR_HORARIO" and not (an.trans.dates or an.trans.times or an.bare_number
                                              or set(an.norm.split()) & set(ORDINALS)):
            rescued = self._llm_in_flow(st, an, trace, None)
            if rescued:
                return rescued
        if state == "CONFIRMACION":
            changed, errs0 = self._fill(st, an)
            if changed or errs0:
                return self._advance(st, an, [R.ERRORES.get(e, e) for _, e in errs0])   # cambió algo → se vuelve a pedir confirmación (nunca se ejecuta)
            if intent == Intent.AFIRMAR:
                if not self._fsm(st, "AFIRMAR"):
                    return Reply("No pude confirmar en este estado; escribe /reset para empezar de nuevo.")
                return self._execute(st, reason="CONFIRMADO")
            words = set(re.findall(r"[a-z0-9-]+", an.norm))
            if intent == Intent.NEGAR and len(words) > 2 and any(words & set(k) for k in FIELD_WORDS.values()):
                return self._correct(st, an)       # «no, el nombre es Laura»: corrige, no cancela
            if intent == Intent.NEGAR:
                self._fsm(st, "NEGAR")
                self._end_flow(st)
                return Reply("De acuerdo, no hice ningún cambio. ¿Algo más?")
            rescued = self._llm_in_flow(st, an, trace, None)
            if rescued:
                return rescued
            return Reply("Necesito un «sí» para confirmar o un «no» para cancelar. " + st["pend"]["resumen"])
        if state.startswith("PEDIR_") and self._is_social(an):
            slot_q = self._prompt(st, state[6:].lower())
            if intent == Intent.NEGAR:
                self._fsm(st, "ABORTAR")
                self._end_flow(st)
                return Reply("Va, lo dejamos sin hacer cambios. ¿Algo más?")
            if intent == Intent.AYUDA:
                return Reply(f"Estamos con {FLOW_VERB.get(flow, flow)}. {slot_q} (o di «cancelar» para dejarlo)")
            head = "¡Hola! " if intent == Intent.SALUDO else ""
            return Reply(f"{head}Seguimos con {FLOW_VERB.get(flow, flow)}. {slot_q} (o di «cancelar» para dejarlo)")
        if state in ("PEDIR_TITULO", "PEDIR_CAMBIO", "PEDIR_TAREA_IDS") and \
                " ".join(re.findall(r"[a-z]+", an.norm)) in ABORT_WORDS:
            self._fsm(st, "ABORTAR")
            self._end_flow(st)
            return Reply("Va, lo dejé así, sin cambios. ¿Algo más?")
        if flow == "tarea" and state == "PEDIR_TITULO" and QUESTION_RE.search(an.text):
            self._fsm(st, "ABORTAR")
            self._end_flow(st)
            return Reply("Eso parece una pregunta, así que no lo guardé como tarea. Puedo listar tus tareas "
                         "(«mis tareas»), borrar una («borra la tarea 2») o anotar una nueva («recuérdame pagar la luz»).")
        changed, errs = self._fill(st, an)
        awaited = state[6:].lower() if state.startswith("PEDIR_") else None
        notes = [R.ERRORES.get(e, e) for s, e in errs]
        if awaited and awaited not in self._slot_keys(st, awaited) and not changed and not errs:
            notes.append(R.ERRORES["no_entendi_dato"])
        if awaited and awaited not in self._present(st) and (errs or not changed):
            if not changed:
                rescued = self._llm_in_flow(st, an, trace, awaited)
                if rescued:
                    return rescued
            self._fsm(st, "DATO_INVALIDO")
            return Reply(" ".join(notes) + " " + self._prompt(st, awaited))
        return self._advance(st, an, notes)

    # ============================================================ llenado de huecos (slot filling)
    def _present(self, st: dict) -> set[str]:
        return {k for k, v in st["slots"].items() if v not in (None, "", [])}

    def _slot_keys(self, st: dict, awaited: str) -> set[str]:
        return self._present(st)

    def _log_val(self, st: dict, campo: str, valor, ok: bool, err: str = "") -> None:
        self.db.insert("validaciones", sesion=st["sesion"], campo=campo, valor=str(valor)[:120], ok=int(ok), error=err or None)

    def _pick_date(self, st: dict, an: Analysis) -> DateRef | None:
        ds = an.trans.dates
        if st["flujo"] == "reprogramar":
            dest = [d for d in ds if d.role == "destino"]
            if dest:
                return dest[0]
            if len(ds) >= 2:
                return ds[1]
            if ds and ds[0].role != "origen":
                return ds[0]
            return None
        return ds[0] if ds else None

    def _pick_time(self, st: dict, an: Analysis) -> TimeRef | None:
        ts = an.trans.times
        if st["flujo"] == "reprogramar":
            dest = [t for t in ts if t.role == "destino"]
            if dest:
                return dest[0]
            if len(ts) >= 2:
                return ts[1]
            if ts and ts[0].role != "origen":
                return ts[0]
            return None
        return ts[0] if ts else None

    def _set_title(self, st: dict, raw: str, an: Analysis | None = None) -> None:
        title, _, due = raw.partition("@")
        title = TITLE_CMD_RE.sub("", title.strip())             # «agrega una tarea para…» no es parte del título
        sin_sustantivo = TITLE_NOUN_RE.sub("", title)            # «la tarea ensayar la demo» → «ensayar la demo»
        if sin_sustantivo.strip(" .,;:"):
            title = sin_sustantivo
        if an is not None and an.trans.dates and not due.strip():
            short = TITLE_DATE_RE.sub(" ", title).strip(" .,;:")
            if short != title.strip(" .,;:"):
                title = short
                st["slots"]["fecha"] = an.trans.dates[0].iso()
        title = TITLE_FILLER_RE.sub("", re.sub(r"\s+", " ", title).strip(" .,;:"))
        title = TITLE_TIME_RE.sub(" ", title).strip(" .,;:")
        ok, val, err = validate_title(title.strip(" .,:;"))
        if ok and not [w for w in re.findall(r"[a-z]+", normalize(val)) if len(w) >= 3 and w not in NOT_CONTENT]:
            ok, err = False, "titulo_sin_contenido"            # «hola», «sí», «oye»… no son una tarea
        self._log_val(st, "titulo", title, ok, err)
        if ok:
            st["slots"]["titulo"] = val
        if due.strip():
            d = self.transducer.run(tokenize(due), self.clock.now()).dates
            if d:
                st["slots"]["fecha"] = d[0].iso()

    def _fill(self, st: dict, an: Analysis) -> tuple[set[str], list[tuple[str, str]]]:
        flow = st["flujo"]
        spec = self.flows[flow].spec
        wanted = set(spec.required) | set(spec.optional)
        slots = st["slots"]
        awaited = st["estado"][6:].lower() if st["estado"].startswith("PEDIR_") else None
        changed: set[str] = set()
        errs: list[tuple[str, str]] = []
        today = self.clock.now().date()

        def setv(k, v):
            if slots.get(k) != v:
                slots[k] = v
                changed.add(k)

        # --- servicio
        if "servicio" in wanted:
            m = an.svc
            if m.servicio:
                setv("servicio_id", m.servicio["id"])
                setv("servicio", m.servicio["nombre"])
            elif m.ambiguous:
                errs.append(("servicio", "servicio_ambiguo"))
            elif awaited == "servicio":
                svs = self.catalog.servicios()
                if an.bare_number and 1 <= an.bare_number <= len(svs):
                    setv("servicio_id", svs[an.bare_number - 1]["id"])
                    setv("servicio", svs[an.bare_number - 1]["nombre"])
                else:
                    errs.append(("servicio", "servicio_desconocido"))
        if "motivo" in wanted:
            if awaited == "motivo":
                mot = self._motivo(an, whole=True)
                if mot:
                    setv("motivo", mot)
                elif not (an.trans.dates or an.trans.times or an.emails or an.phones):
                    errs.append(("motivo", "motivo_invalido"))
            elif not slots.get("motivo"):
                mot = self._motivo(an)
                if mot:
                    setv("motivo", mot)
        if "recurso" in wanted and an.resource:
            setv("recurso_id", an.resource["id"])
        if "recurrencia" in wanted and an.rec:
            setv("recurrencia", {"freq": an.rec.freq, "interval": an.rec.interval, "weekday": an.rec.weekday,
                                 "count": an.rec.count, "raw": an.rec.raw})

        # --- contacto / identificación
        nombre_cand = an.name
        if "nombre" in wanted and not nombre_cand and awaited == "nombre":
            not_a_name = an.afd.known or an.trans.dates or an.trans.times or an.svc.servicio or an.emails or an.phones
            cand = re.sub(r"(?i)^(?:me llamo|mi nombre es|soy|a nombre de)\s+", "", an.text).strip(" .,!¡?")
            if not_a_name or not self._looks_like_name(cand):
                errs.append(("nombre", "nombre_no_entendido"))
            else:
                nombre_cand = cand
        if "nombre" in wanted and not nombre_cand and awaited in ("correo", "telefono") and not slots.get("nombre") \
                and not (an.emails or an.phones or an.afd.known or an.trans.dates or an.trans.times or an.svc.servicio):
            words = an.text.split()
            if 2 <= len(words) <= 4 and all(w.replace("'", "").replace("-", "").isalpha() for w in words) \
                    and self._looks_like_name(an.text):
                nombre_cand = an.text.strip(" .,!¡?")      # dio su nombre cuando se le pedía el contacto: no se pierde
        if "nombre" in wanted and nombre_cand:
            ok, val, err = validate_name(nombre_cand)
            self._log_val(st, "nombre", nombre_cand, ok, err)
            if ok:
                setv("nombre", val)
            elif awaited == "nombre" or an.name:
                errs.append(("nombre", err))
        if an.emails:
            ok, val, err = validate_email(an.emails[0])
            self._log_val(st, "correo", an.emails[0], ok, err)
            if ok:
                if "correo" in wanted:
                    setv("correo", val)
                    known = self.db.one("SELECT nombre FROM clientes WHERE correo=?", (val,))
                    if known and "nombre" in wanted and not slots.get("nombre"):
                        setv("nombre", known["nombre"])
                if "identificador" in wanted:
                    setv("identificador", {"tipo": "correo", "valor": val})
                st["mem"]["correo"] = val
        elif awaited in ("correo",) and "correo" in wanted and not an.emails:
            errs.append(("correo", "correo_invalido"))
        if an.phones:
            ok, val, err = validate_phone(an.phones[0])
            self._log_val(st, "telefono", an.phones[0], ok, err)
            if ok:
                if "telefono" in wanted:
                    setv("telefono", val)
                    known = self.db.one("SELECT nombre FROM clientes WHERE telefono=?", (val,))
                    if known and "nombre" in wanted and not slots.get("nombre"):
                        setv("nombre", known["nombre"])
                if "identificador" in wanted and not an.emails:
                    setv("identificador", {"tipo": "telefono", "valor": val})
                st["mem"]["telefono"] = val
        elif awaited == "telefono" and "telefono" in wanted:
            errs.append(("telefono", "telefono_invalido"))
        if awaited == "identificador" and not an.emails and not an.phones:
            errs.append(("identificador", "identificador_invalido"))
        if "nombre" in slots:
            st["mem"]["nombre"] = slots["nombre"]
        if "identificador" in slots and slots["identificador"]:
            st["mem"]["identificador"] = slots["identificador"]

        # --- selección de cita (reprogramar / cancelar)
        if flow in ("reprogramar", "cancelar") and not slots.get("cita_id"):
            for d in an.trans.dates:
                if d.role == "origen" or flow == "cancelar" or awaited == "cita_id":
                    st["hints"]["fecha"] = d.iso()
                    break
            for t in an.trans.times:
                if t.role == "origen" or flow == "cancelar" or awaited == "cita_id":
                    st["hints"]["hora"] = t.value
                    break
            if st["citas_cache"]:
                self._choose_cita(st, an)

        # --- fecha
        if "fecha" in wanted:
            dr = self._pick_date(st, an)
            if flow in ("reprogramar", "cancelar") and not slots.get("cita_id") and an.trans.dates and \
                    dr is not None and dr.iso() == st["hints"].get("fecha") and flow == "cancelar":
                dr = None
            if dr:
                if dr.kind == "rango":
                    if flow == "consultar_disp":
                        setv("fecha", dr.start.isoformat())
                        slots["rango_fin"] = dr.end.isoformat()
                    else:
                        errs.append(("fecha", "fecha_rango"))
                else:
                    ok, val, err = validate_date(dr.iso())
                    if ok and dr.start < today:
                        ok, err = False, "fecha_pasada"
                    if ok and dr.start > today + timedelta(days=self.max_dias):
                        ok, err = False, "fecha_lejana"
                    if ok and flow in ("agendar", "reprogramar", "lista_espera") and \
                            not self.catalog.horario_semanal().get(dr.start.weekday()):
                        ok, err = False, self._cerrado(dr.start, today)   # avisar ya, con los días abiertos cercanos
                    self._log_val(st, "fecha", dr.raw, ok, err)
                    if ok:
                        setv("fecha", val)
                        slots.pop("rango_fin", None)
                    else:
                        errs.append(("fecha", err))
            elif awaited == "fecha" and not changed and not errs and not an.trans.times:
                errs.append(("fecha", "fecha_no_entendida"))
        # --- hora
        if "hora" in wanted:
            tr = self._pick_time(st, an)
            if tr:
                ok, val, err = validate_time(tr.value)
                now = self.clock.now()
                if ok and flow not in ("consultar_disp", "tarea") and slots.get("fecha") == now.date().isoformat() \
                        and val <= now.strftime("%H:%M"):
                    ok, err = False, "hora_pasada"     # «hoy a las 3 de la mañana» a las 8 pm: avisar ya, no al final
                self._log_val(st, "hora", tr.raw, ok, err)
                if ok:
                    setv("hora", val)
                    slots["hora_inferida"] = tr.inferida
                    slots.pop("parte_dia", None)
                else:
                    errs.append(("hora", err))
            elif an.trans.parte_dia and not slots.get("hora"):
                if slots.get("parte_dia") != an.trans.parte_dia:
                    changed.add("parte_dia")
                slots["parte_dia"] = an.trans.parte_dia
        # --- duración (agenda genérica): «de 2 horas», «hora y media»; «no sé» = la típica del tipo de cita
        if "duracion" in wanted:
            dur = parse_duracion(an.norm, preguntada=awaited == "duracion")
            if dur is None and awaited == "duracion" and an.bare_number:
                n = an.bare_number
                dur = n * 60 if n <= 8 else n                    # «2» → 2 horas · «45» → 45 minutos
            if dur is None and awaited == "duracion" and NO_SE_RE.search(an.norm) and slots.get("servicio_id"):
                dur = (self.catalog.servicio(slots["servicio_id"]) or {}).get("duracion_min")
            self._log_val(st, "duracion", an.norm if awaited == "duracion" else str(dur), dur is not None or awaited != "duracion",
                          None if dur is not None or awaited != "duracion" else "duracion_invalida")
            if dur is not None and 5 <= dur <= 720:
                setv("duracion", dur)
            elif awaited == "duracion":
                errs.append(("duracion", "duracion_invalida"))
        # --- tareas a borrar
        if "tarea_ids" in wanted and not slots.get("tarea_ids"):
            ids = self._pick_tasks(an)
            if ids:
                setv("tarea_ids", ids)
            elif awaited == "tarea_ids":
                errs.append(("tarea_ids", "tarea_no_encontrada"))
        # --- editar tarea: cuál y qué cambio
        if flow == "editar_tarea":
            self._fill_edit(st, an, awaited, setv, errs)
        # --- título (tareas)
        if "titulo" in wanted and awaited == "titulo":
            self._set_title(st, an.text, an)
            if slots.get("titulo"):
                changed.add("titulo")
            else:
                errs.append(("titulo", "titulo_invalido"))
        elif flow == "tarea" and "titulo" not in slots:
            m = TASK_TITLE_RE.search(an.text)
            if m:
                self._set_title(st, m.group(1), an)
                if slots.get("titulo"):
                    changed.add("titulo")
        elif flow == "tarea" and "fecha" in wanted and an.trans.dates and not slots.get("fecha"):
            slots["fecha"] = an.trans.dates[0].iso()
        if flow == "tarea" and awaited == "vence":    # «¿para cuándo es?» → «el viernes» / «sin fecha»
            if an.trans.dates:
                slots["fecha"] = an.trans.dates[0].iso()
                changed.add("fecha")
            elif SIN_FECHA_RE.search(an.norm):
                slots["vence"] = "-"
                changed.add("vence")
            else:
                errs.append(("vence", "vence_no_entendida"))

        # --- rescate con el LLM (sólo modo "always"): únicamente campos que el autómata no halló y que se re-verifican
        if self.llm and self.llm_mode == "always":
            self._llm_rescue(st, an, wanted)
        return changed, errs

    def _fill_edit(self, st: dict, an: Analysis, awaited: str | None, setv, errs: list) -> None:
        slots = st["slots"]
        dates = an.trans.dates
        ids = slots.get("tarea_ids") or []
        if len(ids) > 1:                                   # «todas» no aplica: se edita una a la vez
            slots["tarea_ids"] = ids = []
        if not ids and len(dates) >= 2:                    # «mueve la tarea de mañana al domingo»: la que vence mañana
            same = [t["id"] for t in self.tasks.listar() if t["vence"] == dates[0].iso()]
            if len(same) == 1:
                setv("tarea_ids", same)
        if not slots.get("tarea_ids") and awaited != "tarea_ids":
            pend = self.tasks.listar()
            if len(pend) == 1:                             # «mueve la tarea para el domingo» y sólo hay una
                setv("tarea_ids", [pend[0]["id"]])
        cambio = dict(slots.get("cambio") or {})
        m = RENAME_RE.search(an.text)
        if m:
            raw = TITLE_DATE_RE.sub(" ", m.group(1)) if dates else m.group(1)
            ok, val, _ = validate_title(raw.strip(" .,;:«»\"'"))
            # «cambia el nombre de la tarea resumen A resumen de física»: lo de antes de «a» es el nombre viejo
            viejo = re.match(r"(?i)^(.+?)\s+(?:a|por)\s+(.+)$", val) if ok else None
            if viejo and any(normalize(t["titulo"]) == normalize(viejo.group(1)) for t in self.tasks.listar(True)):
                val = viejo.group(2)
            if ok:
                cambio["titulo"] = val
        if NO_DATE_RE.search(an.norm):
            cambio["quitar_fecha"] = True
            cambio.pop("vence", None)
        elif dates and awaited != "tarea_ids":
            dest = [d for d in dates if d.role == "destino"] or dates[-1:]
            d = dest[0]
            if d.start < self.clock.now().date():
                errs.append(("cambio", "fecha_pasada"))
            elif not (len(dates) >= 2 and d is dates[0]):
                cambio["vence"] = d.iso()
                cambio.pop("quitar_fecha", None)
        elif awaited == "cambio" and not m:
            # sin fecha ni «que diga…»: lo que dijo es el nuevo nombre («comprar leche deslactosada»)
            raw = re.sub(r"(?i)^(?:(?:pues|que sea|mejor|ponle|el nombre es|ahora es)\s+)+", "", an.text).strip(" .,;:")
            ok, val, _ = validate_title(raw)
            content = [w for w in re.findall(r"[a-z]+", normalize(val)) if len(w) >= 3 and w not in NOT_CONTENT] if ok else []
            if ok and content and not QUESTION_RE.search(an.text):
                cambio["titulo"] = val
        if cambio:
            setv("cambio", cambio)
        elif awaited == "cambio":
            errs.append(("cambio", "cambio_no_entendido"))

    def _llm_rescue(self, st: dict, an: Analysis, wanted: set[str]) -> None:
        slots = st["slots"]
        data = self.llm.slots(an.text, self.clock.now())
        if "servicio" in wanted and not slots.get("servicio") and data.get("servicio"):
            m = self.catalog.match_service(data["servicio"])
            if m.servicio:
                slots["servicio_id"], slots["servicio"] = m.servicio["id"], m.servicio["nombre"]
        if "nombre" in wanted and not slots.get("nombre") and data.get("nombre") and appears_in(data["nombre"], an.text):
            ok, val, _ = validate_name(data["nombre"])
            if ok:
                slots["nombre"] = val
        if "fecha" in wanted and not slots.get("fecha") and data.get("fecha"):
            ok, val, _ = validate_date(data["fecha"])
            if ok and date.fromisoformat(val) >= self.clock.now().date():
                slots["fecha"] = val
        if "hora" in wanted and not slots.get("hora") and data.get("hora"):
            ok, val, _ = validate_time(data["hora"])
            if ok:
                slots["hora"], slots["hora_inferida"] = val, False

    # ============================================================ citas del cliente
    def _ident_args(self, ident: dict) -> dict:
        if ident["tipo"] == "dueno":
            return {"dueno": True}
        return {"correo": ident["valor"]} if ident["tipo"] == "correo" else {"telefono": ident["valor"]}

    def _choose_cita(self, st: dict, an: Analysis) -> None:
        opts = st["citas_cache"] or []
        pick = None
        if an.bare_number and 1 <= an.bare_number <= len(opts):
            pick = opts[an.bare_number - 1]
        else:
            for w in an.norm.split():
                if w in ORDINALS:
                    n = ORDINALS[w]
                    pick = opts[-1] if n == -1 else (opts[n - 1] if n <= len(opts) else None)
                    break
        obj = st["mem"].get("cita_objetivo")             # «pásala al viernes» justo tras agendarla: ésa
        if not pick and obj:
            pick = next((c for c in opts if c["id"] == obj), None)
        if not pick and (st["hints"].get("fecha") or st["hints"].get("hora")):
            cand = [c for c in opts if (not st["hints"].get("fecha") or c["fecha"] == st["hints"]["fecha"])
                    and (not st["hints"].get("hora") or c["hora"] == st["hints"]["hora"])]
            if len(cand) == 1:
                pick = cand[0]
        if pick:
            st["slots"]["cita_id"] = pick["id"]

    # ============================================================ avance de la FSM
    def _missing(self, st: dict) -> list[str]:
        spec = self.flows[st["flujo"]].spec
        slots = st["slots"]
        return [s for s in spec.required if not slots.get(s) and not (s == "vence" and slots.get("fecha"))]

    def _prompt(self, st: dict, slot: str) -> str:
        ctx = {"lista_servicios": R.lista_servicios(self.catalog.servicios()),
               "lista_citas": R.lista_citas(st["citas_cache"] or [], self._multi())}
        if slot == "tarea_ids" and st["flujo"] == "editar_tarea":
            return self._list_tasks().text + "\n¿Cuál cambio? Dime el número."
        if slot == "tarea_ids":
            ctx["lista_tareas"] = self._list_tasks(incluir_hechas=True).text
        if slot == "motivo" and st["slots"].get("servicio"):
            sv = st["slots"]["servicio"]
            ctx["el_servicio"] = ("el " if normalize(sv).endswith("o") else "la ") + sv.lower()
        if slot == "hora":
            ctx["sugerencia_hora"] = self._hora_hint(st)
        if slot == "duracion":
            ctx["dur_tipica"] = fmt_duracion((self.catalog.servicio(st["slots"]["servicio_id"]) or {}).get("duracion_min", 30))
        if slot == "fecha" and st["flujo"] == "agendar" and not st["slots"].get("hora") \
                and not st["slots"].get("parte_dia") and not st["slots"].get("recurrencia"):
            return "¿Qué día y a qué hora?"          # falta todo: una sola pregunta, no dos seguidas
        return R.PREGUNTAS[slot](ctx)

    def _hora_hint(self, st: dict) -> str | None:
        s = st["slots"]
        if not (s.get("servicio_id") and s.get("fecha")):
            return None
        desde, hasta = "00:00", "24:00"
        if s.get("parte_dia"):
            from .automata.vocab import PARTE_DIA_RANGOS
            desde, hasta = PARTE_DIA_RANGOS[s["parte_dia"]]
        libre = self._libre_txt(s["servicio_id"], date.fromisoformat(s["fecha"]), s.get("recurso_id"), desde, hasta,
                                dur=s.get("duracion"))
        return f"¿A qué hora? {libre}" if libre else self._sin_lugar(s)

    def _libre_txt(self, servicio_id: int, d: date, recurso_id: int | None = None, desde: str = "00:00",
                   hasta: str = "24:00", franja: str = "", dur: int | None = None) -> str | None:
        """«Mañana lo tienes libre todo el día: de 9:00 am a 6:00 pm» · «Hoy te queda libre de 12:00 pm a 6:00 pm» ·
        «El viernes tienes libre de 9:00 am a 11:00 am y de 1:00 pm a 6:00 pm». None si no cabe nada."""
        rangos, entero = self.av.free_ranges(servicio_id, d, recurso_id, desde, hasta)
        if not franja and (desde, hasta) != ("00:00", "24:00"):          # «el viernes en la tarde», no «todo el día»
            from .automata.vocab import PARTE_DIA_RANGOS
            parte = next((k for k, v in PARTE_DIA_RANGOS.items() if tuple(v) == (desde, hasta)), None)
            franja = {"manana": " en la mañana", "tarde": " en la tarde", "noche": " en la noche"}.get(parte, "")
        dur = dur or (self.catalog.servicio(servicio_id) or {}).get("duracion_min") or 0
        m = lambda h: int(h[:2]) * 60 + int(h[3:5])
        rangos = [(a, b) for a, b in rangos if m(b) - m(a) >= dur]       # huecos donde de verdad cabe
        if not rangos:
            return None
        partes = [f"de {fmt_hhmm(a)} a {fmt_hhmm(b)}" for a, b in rangos[:4]]
        txt = partes[0] if len(partes) == 1 else ", ".join(partes[:-1]) + " y " + partes[-1]
        if len(rangos) > 4:
            txt += " (y más huecos después)"
        dia = self._dia_relativo(d) + franja
        Dia = dia[:1].upper() + dia[1:]
        if entero:
            return f"{Dia} lo tienes libre{' todo el día' if not franja else ''}: {txt}."
        if d == self.clock.now().date() and len(rangos) == 1:
            return f"{Dia} te queda libre {txt}."
        return f"{Dia} tienes libre {txt}."

    def _dia_relativo(self, d: date) -> str:
        """«hoy» · «mañana» · «el viernes 11 de diciembre»."""
        delta = (d - self.clock.now().date()).days
        return "hoy" if delta == 0 else "mañana" if delta == 1 else f"el {fmt_date(d)}"

    def _sin_lugar(self, s: dict) -> str:
        """No hay lugar ese día (o en esa franja): decirlo con el día real y ofrecer el siguiente día con lugar, en vez
        de «Ese día no veo horarios libres en esa franja»."""
        from .automata.vocab import PARTE_DIA_RANGOS
        franjas = {"manana": " en la mañana", "tarde": " en la tarde", "noche": " en la noche"}
        d0 = date.fromisoformat(s["fecha"])
        parte = s.get("parte_dia")
        franja = franjas.get(parte, "")
        dia = self._dia_relativo(d0)
        ya = "ya no tienes nada libre" if d0 == self.clock.now().date() else "no tienes nada libre"
        msg = f"{dia[0].upper()}{dia[1:]} {ya}{franja}."
        desde, hasta = PARTE_DIA_RANGOS[parte] if parte else ("00:00", "24:00")
        for i in range(1, 15):                                   # el siguiente día con lugar (misma franja)
            d = d0 + timedelta(days=i)
            libre = self._libre_txt(s["servicio_id"], d, s.get("recurso_id"), desde, hasta, dur=s.get("duracion"))
            if libre:
                return f"{msg} {libre} ¿Qué día te acomoda?"
        return f"{msg} ¿Qué otro día te acomoda?"

    def _advance(self, st: dict, an: Analysis, notes: list[str] | None = None) -> Reply:
        notes = list(dict.fromkeys(notes or []))    # el mismo aviso desde la frase y desde la orden SFL: una vez
        prefix = (" ".join(notes) + " ") if notes else ""
        flow = st["flujo"]
        fsm = self.flows[flow]
        slots = st["slots"]
        # citas del cliente (reprogramar/cancelar)
        if flow in ("reprogramar", "cancelar") and slots.get("identificador") and not slots.get("cita_id"):
            if st["citas_cache"] is None:
                res = self.runner.call(st["sesion"], "listar_citas", self._ident_args(slots["identificador"]))
                st["citas_cache"] = res.get("citas", []) if res.get("ok") else []
                owner = slots["identificador"].get("tipo") == "dueno"
                if owner and (st["hints"].get("fecha") or st["hints"].get("hora")):
                    h = st["hints"]                       # «borra la cita del sábado»: sólo las de ese día/hora
                    st["citas_cache"] = [c for c in st["citas_cache"] if (not h.get("fecha") or c["fecha"] == h["fecha"])
                                         and (not h.get("hora") or c["hora"] == h["hora"])]
                    # «cancela mi REUNIÓN del martes» con una llamada y una reunión ese día: sólo la reunión
                    # («mi cita» es genérico: no filtra)
                    svc = an.svc.servicio
                    if svc and normalize(svc["nombre"]) != "cita":
                        del_svc = [c for c in st["citas_cache"] if normalize(c.get("servicio", "")) == normalize(svc["nombre"])]
                        st["citas_cache"] = del_svc or st["citas_cache"]
                    if not st["citas_cache"]:
                        when = self._day_label(date.fromisoformat(h["fecha"])) if h.get("fecha") else "esa hora"
                        self._fsm(st, "ABORTAR")
                        self._end_flow(st)
                        return Reply(prefix + f"No tienes citas para {when}.")
                if not st["citas_cache"]:
                    self._fsm(st, "ABORTAR")
                    self._end_flow(st)
                    if owner:
                        return Reply(prefix + "No tienes citas próximas en la agenda.")
                    return Reply(prefix + "No encontré citas próximas con ese dato. Si usaste otro correo o teléfono, "
                                 "dímelo y vuelvo a buscar.")
                if len(st["citas_cache"]) == 1:
                    slots["cita_id"] = st["citas_cache"][0]["id"]
                else:
                    self._choose_cita(st, an)
        if flow == "consultar_disp":
            if not slots.get("servicio_id"):
                first = self.catalog.servicios()[0]
                slots.update(servicio_id=first["id"], servicio=first["nombre"], servicio_por_defecto=True)
            if not slots.get("fecha"):
                today = self.clock.now().date()
                slots.update(fecha=today.isoformat(), rango_fin=(today + timedelta(days=1)).isoformat())
        if flow == "editar_tarea" and not self.tasks.listar():
            self._fsm(st, "ABORTAR")
            self._end_flow(st)
            return Reply(prefix + "No tienes tareas pendientes que editar.")
        if flow == "borrar_tarea" and not self.tasks.listar(True):
            self._fsm(st, "ABORTAR")
            self._end_flow(st)
            return Reply(prefix + "No tienes tareas guardadas, no hay nada que borrar.")
        missing = self._missing(st)
        event = fsm.event_for(missing)
        precheck = None
        if event == "COMPLETO" and fsm.spec.offers_alternatives:
            ok, precheck = self._precheck(st)
            if not ok:
                event = "NO_DISPONIBLE"
        if not self._fsm(st, event):
            return Reply("Algo salió mal con el flujo; empecemos de nuevo (/reset).")
        state = st["estado"]
        if state in ("PEDIR_FECHA", "PEDIR_HORA") and slots.get("urgente") and slots.get("servicio_id") \
                and not slots.get("fecha") and fsm.spec.offers_alternatives:
            soon = self.av.buscar_horarios(slots["servicio_id"], self.clock.now().date(), 4).slots
            if soon:
                st["alts"] = [x.__dict__ | {} for x in soon]
                self._fsm(st, "NO_DISPONIBLE")
                alts = [{"fecha": x.fecha, "hora": x.hora, "recurso": x.recurso} for x in soon]
                return Reply(prefix + "Entendido, es urgente. Lo más pronto que tengo:\n" + R.alternativas(alts, self._multi()) +
                             "\nResponde con el número, o dime otra fecha/hora.")
        if state.startswith("PEDIR_"):
            return Reply(prefix + self._prompt(st, state[6:].lower()))
        if state == "ELEGIR_HORARIO":
            return self._offer_alternatives(st, prefix)
        if state == "CONFIRMACION":
            tool, args, resumen = self._build_action(st, precheck)
            st["pend"] = {"tool": tool, "args": args, "resumen": resumen}
            return Reply(prefix + resumen)
        if state == "EJECUTANDO":
            return self._execute(st, reason="BAJO_RIESGO", prefix=prefix)
        return Reply(prefix + "Listo.")

    # ------------------------------------------------------------ comprobación previa de disponibilidad
    def _precheck(self, st: dict):
        s = st["slots"]
        if st["flujo"] == "agendar":
            sid, rid, ignore, dur = s["servicio_id"], s.get("recurso_id"), None, s.get("duracion")
        else:  # reprogramar: con la duración que ya tiene la cita
            cita = next((c for c in st["citas_cache"] if c["id"] == s["cita_id"]), None)
            cita_full = self.runner.bk.full(s["cita_id"])
            sid, rid, ignore, dur = cita_full["servicio_id"], None, s["cita_id"], self.runner.bk.duracion(cita_full)
            s["servicio_id"], s["servicio"] = sid, cita_full["servicio"]
        slot, _ = self.av.find_slot(sid, date.fromisoformat(s["fecha"]), s["hora"], rid,
                                    prefer_resource=(self.runner.bk.full(ignore)["recurso_id"] if ignore else None),
                                    ignore_cita_id=ignore, dur_min=dur)
        if slot:
            return True, slot
        st["alts"] = [a.__dict__ | {} for a in self._alternativas(sid, s["fecha"], s["hora"], rid, ignore, dur)]
        return False, None

    def _alternativas(self, sid: int, fecha: str, hora: str, rid: int | None, ignore: int | None, dur: int | None = None):
        d = date.fromisoformat(fecha)
        h = int(hora[:2]) * 60 + int(hora[3:])
        same = self.av.free_slots(sid, d, rid, ignore_cita_id=ignore, dur_min=dur).slots
        same.sort(key=lambda x: abs(int(x.hora[:2]) * 60 + int(x.hora[3:]) - h))
        out = same[:3]
        if len(out) < 4:
            more = self.av.buscar_horarios(sid, d + timedelta(days=1), 4 - len(out), rid, dur_min=dur).slots
            out += more
        return out[:4]

    def _offer_alternatives(self, st: dict, prefix: str = "") -> Reply:
        s = st["slots"]
        if not st["alts"]:
            return Reply(prefix + "Ese horario no está disponible y no encontré otros cercanos. Dime otro día u hora, "
                         "o escribe «lista de espera».")
        alts = [{"fecha": a["fecha"], "hora": a["hora"], "recurso": a["recurso"]} for a in st["alts"]]
        motivo = "Ese horario no está disponible."
        if s.get("fecha"):                       # «el domingo»: decir POR QUÉ no se puede (no abre ese día)
            wd = date.fromisoformat(s["fecha"]).weekday()
            tramos = self.catalog.horario_semanal().get(wd)
            if not tramos:
                motivo = f"El {WEEKDAY_NAMES[wd]} no hay servicio."
            elif s.get("hora"):                  # «en dos horas» que cae a las 8 pm: decir que ya cerramos
                h = s["hora"][:5]
                dia = self._dia_relativo(date.fromisoformat(s["fecha"]))
                if h >= tramos[-1][1]:
                    motivo = f"A las {fmt_hhmm(h)} ya es fuera de horario: {dia} se atiende hasta las {fmt_hhmm(tramos[-1][1])}."
                elif h < tramos[0][0]:
                    motivo = f"A las {fmt_hhmm(h)} todavía no abrimos: {dia} se atiende desde las {fmt_hhmm(tramos[0][0])}."
                elif self._is_owner(st):            # ¿qué lo ocupa? «A esa hora ya tienes Reunión para…»
                    def mins(x: str) -> int:
                        return int(x[:2]) * 60 + int(x[3:5])
                    choca = [c for c in self.runner.bk.agenda(date.fromisoformat(s["fecha"]), date.fromisoformat(s["fecha"]))
                             if abs(mins(c["hora"]) - mins(h)) < 60]
                    if choca:
                        c = min(choca, key=lambda c: abs(mins(c["hora"]) - mins(h)))
                        motivo = (f"A esa hora ya tienes {R.etiqueta_cita(c['servicio'], c.get('notas'))} "
                                  f"({fmt_hhmm(c['hora'])}).")
        return Reply(prefix + f"{motivo} Opciones cercanas:\n{R.alternativas(alts, self._multi())}\n"
                     "Responde con el número, dime otra fecha/hora, o escribe «lista de espera».")

    # ------------------------------------------------------------ construcción de la acción y su resumen
    def _build_action(self, st: dict, precheck) -> tuple[str, dict, str]:
        flow, s = st["flujo"], st["slots"]
        ident = s.get("identificador")
        if flow == "agendar":
            rid = precheck.recurso_id if precheck else s.get("recurso_id")
            rname = precheck.recurso if precheck else "cualquier profesional disponible"
            contacto = ", ".join(x for x in (s.get("correo"), s.get("telefono")) if x)
            nota = " (entendí la hora como " + fmt_hhmm(s["hora"]) + "; si querías otra, dímela)" if s.get("hora_inferida") else ""
            base = {"nombre": s["nombre"], "servicio_id": s["servicio_id"], "hora": s["hora"], "recurso_id": rid}
            if s.get("duracion"):
                base["duracion_min"] = s["duracion"]
            fin = ""
            if s.get("duracion"):                              # «de 4:00 pm a 6:00 pm (2 horas)»
                m = int(s["hora"][:2]) * 60 + int(s["hora"][3:5]) + s["duracion"]
                fin = f" a las {fmt_hhmm(f'{m // 60 % 24:02d}:{m % 60:02d}')} ({fmt_duracion(s['duracion'])})"
            notas = s.get("motivo") if s.get("motivo") not in (None, "", "-") else None
            que = R.etiqueta_cita(s["servicio"], notas)
            for k in ("correo", "telefono"):
                if s.get(k):
                    base[k] = s[k]
            rec = s.get("recurrencia")
            if rec:
                r = Recurrence(rec["freq"], rec["interval"], rec["weekday"], rec["count"])
                fechas = [d.isoformat() for d in r.dates(date.fromisoformat(s["fecha"]))]
                resumen = (f"Voy a agendar {len(fechas)} citas de {que}{self._con(rname)} a las {fmt_hhmm(s['hora'])}"
                           f"{nota}: " + ", ".join(fmt_date(date.fromisoformat(f)) for f in fechas) +
                           f", a nombre de {s['nombre']} ({contacto}). Las fechas ocupadas se omitirán. ¿Confirmas? (sí/no)")
                return "crear_cita_recurrente", base | {"fechas": fechas, "regla": rec}, resumen
            desde = f"de las {fmt_hhmm(s['hora'])}{fin}" if fin else f"a las {fmt_hhmm(s['hora'])}"
            resumen = (f"Voy a agendar {que}{self._con(rname)} el {fmt_date(date.fromisoformat(s['fecha']))} "
                       f"{desde}{nota}, a nombre de {s['nombre']} ({contacto}). ¿Confirmas? (sí/no)")
            return "crear_cita", base | {"fecha": s["fecha"]} | ({"notas": notas} if notas else {}), resumen
        if flow == "despejar":
            o = s["objetivo"]
            citas = o.get("citas", [])
            ts = [t for t in (self.tasks.obtener(i) for i in o.get("tarea_ids", [])) if t]
            partes = []
            if citas:
                lst = ", ".join(f"{c['cuando']} — {c['que']}" for c in citas[:6]) + (f" y {len(citas) - 6} más"
                                                                                      if len(citas) > 6 else "")
                partes.append(f"cancelar {len(citas)} cita{'s' if len(citas) > 1 else ''} ({lst})")
            if ts:
                lst = ", ".join(f"#{t['id']} «{t['titulo']}»" for t in ts[:6]) + (f" y {len(ts) - 6} más"
                                                                                    if len(ts) > 6 else "")
                donde = ", también de Notion" if self.tasks.notion else ""
                partes.append(f"borrar {len(ts)} tarea{'s' if len(ts) > 1 else ''} ({lst}{donde})")
            return ("despejar_agenda", {"cita_ids": [c["id"] for c in citas], "tarea_ids": [t["id"] for t in ts]},
                    f"Voy a despejar {o['etiqueta']}: " + " y ".join(partes) + ". ¿Confirmas? (sí/no)")
        if flow == "borrar_tarea":
            ts = [t for t in (self.tasks.obtener(i) for i in s["tarea_ids"]) if t]
            nombres = ", ".join(f"#{t['id']} «{t['titulo']}»" for t in ts)
            donde = " (también de Notion)" if self.tasks.notion else ""
            plural = "las tareas" if len(ts) > 1 else "la tarea"
            return ("eliminar_tarea", {"tarea_ids": list(s["tarea_ids"])},
                    f"Voy a borrar {plural} {nombres}{donde}. ¿Confirmas? (sí/no)")
        cita = next((c for c in (st["citas_cache"] or []) if c["id"] == s.get("cita_id")), None)
        desc = (f"{R.etiqueta_cita(cita['servicio'], cita.get('notas'))} del {cita['cuando']}" if cita
                else f"la cita #{s.get('cita_id')}")
        if flow == "reprogramar":
            args = {"cita_id": s["cita_id"], "fecha": s["fecha"], "hora": s["hora"]} | self._ident_args(ident)
            return "reprogramar_cita", args, (f"Voy a mover tu cita ({desc}) al {fmt_date(date.fromisoformat(s['fecha']))} "
                                              f"a las {fmt_hhmm(s['hora'])}. ¿Confirmas? (sí/no)")
        if flow == "cancelar":
            args = {"cita_id": s["cita_id"]} | self._ident_args(ident)
            return "cancelar_cita", args, f"Voy a cancelar tu cita ({desc}). ¿Confirmas? (sí/no)"
        raise RuntimeError(f"flujo sin confirmación: {flow}")

    # ============================================================ ejecución
    def _execute(self, st: dict, reason: str, prefix: str = "") -> Reply:
        flow, s = st["flujo"], st["slots"]
        sesion = st["sesion"]
        read = self.flows[flow].spec.read_tool
        if flow == "consultar_citas":
            res = self.runner.call(sesion, "listar_citas", self._ident_args(s["identificador"]))
            return self._finish(st, res, lambda r: ("Tus próximas citas:\n" + "\n".join(
                f"• {c['servicio']}{self._con(c['recurso'])} — {c['cuando']}" for c in r["citas"])) if r["citas"]
                else "No tienes citas próximas.", prefix)
        if flow == "consultar_disp":
            return self._execute_disp(st, prefix)
        if flow == "tarea":
            tool, args = "crear_tarea", {"titulo": s["titulo"], **({"vence": s["fecha"]} if s.get("fecha") else {})}
        elif flow == "editar_tarea":
            tool, args = "editar_tarea", {"tarea_id": s["tarea_ids"][0], **s["cambio"]}
        elif flow == "lista_espera":
            tool = "agregar_lista_espera"
            args = {"nombre": s["nombre"], "servicio_id": s["servicio_id"], "fecha": s["fecha"]} | \
                   {k: s[k] for k in ("correo", "telefono") if s.get(k)}
        else:
            tool, args = st["pend"]["tool"], st["pend"]["args"]
        self.policy.authorize(tool, args, reason)
        res = self.runner.call(sesion, tool, args)
        if res.get("error") == "horario_no_disponible" and self.flows[flow].spec.offers_alternatives:
            st["alts"] = res.get("alternativas", [])
            self._fsm(st, "NO_DISPONIBLE")
            return self._offer_alternatives(st, prefix)
        if res.get("ok") and tool in ("crear_cita", "reprogramar_cita") and isinstance(res.get("cita"), dict):
            c = res["cita"]                         # «muévela una hora más tarde»: de qué cita se habla
            st["mem"]["ultima_cita"] = {"fecha": str(c.get("fecha")), "hora": str(c.get("hora"))[:5], "id": c.get("id")}
        elif res.get("ok") and tool == "cancelar_cita":
            st["mem"].pop("ultima_cita", None)
        return self._finish(st, res, lambda r: self._success_text(tool, r, s), prefix)

    def _finish(self, st: dict, res: dict, ok_text, prefix: str = "") -> Reply:
        if res.get("ok"):
            self._fsm(st, "OK")
            txt = ok_text(res)
        else:
            self._fsm(st, "FALLO")
            txt = self._error_text(res)
        self._end_flow(st)
        return Reply(prefix + txt)

    def _success_text(self, tool: str, r: dict, s: dict) -> str:
        sync = ""
        if tool in ("crear_cita", "reprogramar_cita", "cancelar_cita"):
            c = r["cita"]
            if c["sync_estado"].startswith("pendiente"):
                sync = " (El calendario no respondió: quedó guardado y se sincronizará en cuanto vuelva.)"
        if tool == "crear_cita":
            c = r["cita"]
            return (f"✅ Listo: {R.etiqueta_cita(c['servicio'], c.get('notas'))}{self._con(c['recurso'])}, {c['cuando']}. "
                    f"Cita #{c['id']}.{sync}")
        if tool == "crear_cita_recurrente":
            txt = f"✅ Agendé {len(r['creadas'])} citas: " + "; ".join(c["cuando"] for c in r["creadas"]) + "."
            if r["omitidas"]:
                txt += " No pude agendar (horario ocupado): " + ", ".join(r["omitidas"]) + "."
            return txt
        if tool == "reprogramar_cita":
            return f"✅ Cita reprogramada: {r['cita']['cuando']}{self._con(r['cita']['recurso'])}.{sync}"
        if tool == "cancelar_cita":
            return f"✅ Cancelé tu cita ({r['cita']['servicio']}, {r['cita']['cuando']}).{sync}"
        if tool == "crear_tarea":
            t = r["tarea"]
            extra = f", vence el {fmt_date(date.fromisoformat(t['vence'][:10]))}" if t.get("vence") else ""
            nota = " y la subí a Notion" if t.get("sync_estado") == "ok" else ""
            return f"✅ Tarea #{t['id']} guardada «{t['titulo']}»{extra}{nota}."
        if tool == "editar_tarea":
            t, antes = r["tarea"], r["antes"]
            hecho = []
            if t["titulo"] != antes["titulo"]:
                hecho.append(f"ahora se llama «{t['titulo']}»")
            if t["vence"] != antes["vence"]:
                hecho.append(f"ahora vence el {fmt_date(date.fromisoformat(t['vence']))}" if t["vence"] else "ya no tiene fecha")
            nota = " (también en Notion)" if t.get("sync_estado") == "ok" else ""
            return (f"✅ Listo: la tarea #{t['id']} «{antes['titulo']}» " + (" y ".join(hecho) or "quedó igual") +
                    f"{nota}.")
        if tool == "despejar_agenda":
            hecho = []
            if r["canceladas"]:
                n = len(r["canceladas"])
                hecho.append(f"cancelé {n} cita{'s' if n > 1 else ''}")
            if r["borradas"]:
                n = len(r["borradas"])
                hecho.append(f"borré {n} tarea{'s' if n > 1 else ''}")
            txt = "✅ Listo, " + " y ".join(hecho) + "."
            if r["citas_fallidas"] or r["tareas_fallidas"]:
                txt += " Algunas no se pudieron quitar; revisa tu agenda («qué tengo»)."
            return txt
        if tool == "eliminar_tarea":
            txt = "✅ Borré: " + ", ".join(f"«{t['titulo']}»" for t in r["borradas"]) + "."
            if r["fallidas"]:
                txt += " No pude borrar " + ", ".join(f"#{f['id']}" for f in r["fallidas"]) + \
                       " (Notion no respondió; inténtalo de nuevo)."
            return txt
        if tool == "agregar_lista_espera":
            return f"✅ Te apunté en la lista de espera para el {fmt_date(date.fromisoformat(r['fecha']))}. Te avisaré si se libera un lugar."
        return "✅ Hecho."

    def _error_text(self, res: dict) -> str:
        e = res.get("error", "error")
        return {
            "no_autorizado": "Ese dato no coincide con el de la cita; por seguridad no puedo modificarla.",
            "cita_no_reprogramable": "Esa cita ya no se puede modificar.",
            "cita_no_cancelable": "Esa cita ya no se puede cancelar.",
            "bloqueado_por_politica": "Por seguridad no ejecuté esa acción sin confirmación.",
            "argumento_invalido": f"Algún dato no pasó la validación ({res.get('detalle', '')}).",
            "horario_no_disponible": "Ese horario ya no está disponible.",
            "nada_borrado": "No pude borrar esas tareas (¿ya no existen, o Notion no respondió?).",
        }.get(e, "Ocurrió un problema al procesar tu solicitud; intenta de nuevo en un momento.")

    def _execute_disp(self, st: dict, prefix: str) -> Reply:
        s = st["slots"]
        args = {"servicio_id": s["servicio_id"], "fecha": s["fecha"]}
        if s.get("parte_dia"):
            from .automata.vocab import PARTE_DIA_RANGOS
            args["hora_desde"], args["hora_hasta"] = PARTE_DIA_RANGOS[s["parte_dia"]]
        if s.get("rango_fin"):
            res = self.runner.call(st["sesion"], "buscar_horarios", {"servicio_id": s["servicio_id"],
                                                                      "desde_fecha": s["fecha"], "n": 120})
            if res.get("ok"):
                res["horarios"] = [h for h in res["horarios"] if h["fecha"] <= s["rango_fin"]]
        else:
            res = self.runner.call(st["sesion"], "consultar_disponibilidad", args)

        def fmt(r):
            hs = r["horarios"]
            if not hs:
                return self._sin_lugar(s) if not s.get("rango_fin") else \
                    "En esas fechas no tengo nada libre. ¿Qué otro día te acomoda?"
            desde, hasta = args.get("hora_desde", "00:00"), args.get("hora_hasta", "24:00")
            dias = list(dict.fromkeys(h["fecha"] for h in hs))[:5]
            lines = [self._libre_txt(s["servicio_id"], date.fromisoformat(d), s.get("recurso_id"), desde, hasta)
                     for d in dias]
            lines = [x for x in lines if x]
            warn = "" if r.get("calendar_ok", True) else "\n(Ojo: no pude consultar tu calendario; muestro sólo lo que hay en el sistema.)"
            otros = [x["nombre"].lower() for x in self.catalog.servicios() if x["id"] != s["servicio_id"]]
            nota = (f"\n(Si es para otra cosa, dímelo: {', '.join(otros[:3])}…)"
                    if s.get("servicio_por_defecto") and otros else "")
            if lines and otros and not s.get("servicio_por_defecto"):     # pidió un tipo concreto: se nombra
                lines[0] = f"Para {s['servicio'].lower()}, {lines[0][:1].lower()}{lines[0][1:]}"
            return "\n".join(lines) + warn + nota
        return self._finish(st, res, fmt, prefix)

    # ============================================================ comandos con barra
    def _command(self, st: dict, text: str) -> Reply:
        try:
            cmd: Command = parse_command(text)
        except CommandError as e:
            msg = str(e)
            if msg.startswith("comando_desconocido"):
                return Reply("Ese comando no existe. " + R.AYUDA)
            if msg == "falta_titulo":
                return Reply("Uso: /tarea título [@fecha]")
            if msg.startswith("uso"):
                return Reply("Uso: /estado <id> <estado>  (por hacer, en progreso, revisión, hecha)")
            return Reply("Comando no válido. " + R.AYUDA)
        if cmd.name == "ayuda":
            return Reply(R.AYUDA)
        if cmd.name == "reset":
            if st["flujo"]:
                self._fsm(st, "ABORTAR")
            self._end_flow(st)
            st["ipend"] = None
            return Reply("Listo, reinicié la conversación. ¿En qué te ayudo?")
        if cmd.name == "tareas":
            return self._list_tasks()
        if cmd.name == "citas":
            self._end_flow(st)
            an = self._analyze("mis citas", st)
            return self._begin(st, "consultar_citas", an, {})
        if cmd.name == "tarea":
            self._end_flow(st)
            st.update(flujo="tarea", estado="INICIO", slots={"vence": "-"}, pend=None)   # comando: atajo, no pregunta
            self._set_title(st, cmd.title + (f" @{cmd.due_text}" if cmd.due_text else ""))
            an = self._analyze(cmd.title, {"flujo": None, "estado": "INICIO"})
            return self._advance(st, an) if st["slots"].get("titulo") else Reply(R.ERRORES["titulo_invalido"])
        if cmd.name == "estado":
            target = TASK_ALIASES.get(cmd.target_state or "")
            if not target:
                return Reply("Estados válidos: por hacer, en progreso, revisión, hecha.")
            args = {"tarea_id": cmd.task_id, "estado": target}
            self.policy.authorize("actualizar_estado_tarea", args, "COMANDO_EXPLICITO")
            res = self.runner.call(st["sesion"], "actualizar_estado_tarea", args)
            if res.get("ok"):
                return Reply(f"✅ Tarea #{cmd.task_id} → {ESTADO_LABEL[target]}.")
            if res.get("error") == "tarea_inexistente":
                return Reply(f"No existe la tarea #{cmd.task_id}.")
            return Reply(f"No se puede ese cambio: {res.get('detalle', '')}.")
        return Reply(R.AYUDA)

    # ============================================================ conversación: info, corregir, completar
    @staticmethod
    def _looks_like_name(text: str) -> bool:
        words = re.findall(r"[a-z]+", normalize(text))
        return (1 <= len(words) <= 5 and not (set(words) & NOT_NAME_WORDS)
                and words[0] not in {"el", "la", "los", "las", "un", "una", "uno", "y", "que", "pues", "ya", "si", "no"})

    # ------------------------------------------------------------ cambio de voz
    _VOZ_OTRA = {"otra", "siguiente", "cambia", "cambiala", "cambiar", "diferente"}
    _VOZ_ANTERIOR = {"anterior", "antes", "regresa", "vuelve", "primera"}
    _VOZ_OK = {"si", "me gusta", "esta bien", "asi esta bien", "asi", "esa", "esta", "mejor", "perfecto", "queda",
               "quedate", "dejala", "bien"}

    _VOZ_NOMBRE = re.compile(r"\bvoz\s+(?:de\s+|llamada\s+)?([a-z]{3,})\b")

    def _voice_change(self, st: dict, an: Analysis, anterior: bool | None = None) -> Reply:
        words = set(an.norm.split())
        m = self._VOZ_NOMBRE.search(an.norm)
        if m and m.group(1) not in {"anterior", "original", "diferente", "nueva", "distinta", "otra", "antes", "mas",
                                    "mujer", "hombre", "femenina", "masculina", "chica", "chico", "senor", "senora"}:
            name = m.group(1)
            text = f"Va, cambio a la voz de {name.capitalize()}."
            if st["flujo"]:
                text += "\n\n" + self._reprompt(st)
            return Reply(text, intent="CAMBIAR_VOZ", accion=f"voz:{name}")
        if "original" in words or "primera" in words:
            anterior = True
        if anterior is None:
            anterior = bool(self._VOZ_ANTERIOR & words) and "otra" not in words
        st["mem"]["voz_pend"] = True
        text = ("Listo, regresé a la voz anterior. ¿Así está bien?" if anterior else
                "Listo, cambié de voz. ¿Así me escucho mejor o quieres probar otra?")
        if st["flujo"]:
            text += "\n\n" + self._reprompt(st)
        return Reply(text, intent="CAMBIAR_VOZ", accion="voz_anterior" if anterior else "cambiar_voz")

    def _speed_dir(self, an: Analysis, st: dict | None = None) -> str:
        n = an.norm
        last = (st or {}).get("mem", {}).get("vel_ult")
        if last in ("mas_rapido", "mas_lento") and not re.search(r"\b(?:rapid|lent|despacio|aprisa|pausad|calmad|normal)", n):
            if re.search(r"\bmenos\b", n):                 # «un poquito menos»: deshacer un poco lo último
                return "mas_lento" if last == "mas_rapido" else "mas_rapido"
            if re.search(r"\b(?:mas|poco|poquito|todavia|aun)\b", n):   # «un poco más»: otra vez lo mismo
                return last
        if re.search(r"\bnormal\b", n):          # «habla normal.» (con punto) también
            return "velocidad_normal"
        # «hablas muy rápido» = quiere más lento; «hablas muy lento» = quiere más rápido
        if re.search(r"\b(?:hablas|vas) (?:muy |demasiado |bien )?(?:rapido|acelerado)\b|\bmuy acelerado\b", n):
            return "mas_lento"
        if re.search(r"\b(?:hablas|vas) (?:muy |demasiado )?lento\b", n):
            return "mas_rapido"
        if re.search(r"\b(?:lento|despacio|pausado|calmado|tranquilo|baja|bajale)\b", n):
            return "mas_lento"
        return "mas_rapido"

    def _voice_speed(self, st: dict, an: Analysis, direction: str | None = None) -> Reply:
        direction = direction or self._speed_dir(an, st)
        st["mem"]["vel_pend"] = direction
        if direction != "velocidad_normal":
            st["mem"]["vel_ult"] = direction
        text = {"mas_rapido": "Va, hablo más rápido. ¿Así está bien?",
                "mas_lento": "Va, hablo más despacio. ¿Así está bien?",
                "velocidad_normal": "Listo, vuelvo a mi velocidad normal."}[direction]
        if st["flujo"]:
            text += "\n\n" + self._reprompt(st)
        return Reply(text, intent="VELOCIDAD_VOZ", accion=direction)

    def _voice_followup(self, st: dict, an: Analysis) -> Reply | None:
        """Respuesta a «¿así me escucho mejor o quieres probar otra?» / «¿así está bien?» (velocidad)."""
        vel = st["mem"].pop("vel_pend", None)
        if vel and an.afd.intent != Intent.VELOCIDAD_VOZ and len(an.norm.split()) <= 5:
            w = set(re.findall(r"[a-z]+", an.norm))
            if "menos" in w and vel in ("mas_rapido", "mas_lento"):     # «un poquito menos»: al revés
                return self._voice_speed(st, an, "mas_lento" if vel == "mas_rapido" else "mas_rapido")
            if w & {"mas", "todavia", "aun", "poquito", "poco"} and an.afd.intent != Intent.AFIRMAR:
                return self._voice_speed(st, an, vel)         # «todavía más», «un poco más»
            if an.afd.intent == Intent.AFIRMAR or w & {"bien", "asi", "perfecto"}:
                text = "¡Perfecto!"
                if st["flujo"]:
                    text += "\n\n" + self._reprompt(st)
                return Reply(text, intent="VELOCIDAD_VOZ")
        if not st["mem"].pop("voz_pend", None):
            return None
        words, intent = set(re.findall(r"[a-z]+", an.norm)), an.afd.intent
        if len(words) > 6 or (intent not in (Intent.AFIRMAR, Intent.NEGAR, Intent.CAMBIAR_VOZ, Intent.DESCONOCIDO)
                              and not words & (self._VOZ_OTRA | self._VOZ_ANTERIOR)):
            return None                                   # ya está pidiendo otra cosa
        if words & self._VOZ_ANTERIOR and "otra" not in words:
            return self._voice_change(st, an, anterior=True)
        if words & self._VOZ_OTRA or intent in (Intent.NEGAR, Intent.CAMBIAR_VOZ) or "no me gusta" in an.norm:
            return self._voice_change(st, an, anterior=False)
        if intent == Intent.AFIRMAR or words & self._VOZ_OK:
            text = "¡Perfecto! Me quedo con esta voz."
            if st["flujo"]:
                text += "\n\n" + self._reprompt(st)
            return Reply(text, intent="CAMBIAR_VOZ")
        return None

    def _reprompt(self, st: dict) -> str:
        state = st["estado"]
        if state.startswith("PEDIR_"):
            return self._prompt(st, state[6:].lower())
        if state == "CONFIRMACION" and st["pend"]:
            return st["pend"]["resumen"]
        if state == "ELEGIR_HORARIO":
            return self._offer_alternatives(st).text
        return "¿Seguimos?"

    # ------------------------------------------------------------ el LLM dentro del flujo
    def _llm_in_flow(self, st: dict, an: Analysis, trace: dict, awaited: str | None) -> Reply | None:
        """La respuesta no encajó con lo que se preguntó. Antes de decir «no entendí», el LLM dice QUÉ hizo el usuario
        (dar el dato con otras palabras, corregir, preguntar otra cosa, cambiar de tema, cancelar, pedir un momento).
        Cada acto lo ejecuta el agente con sus propias reglas: el LLM nunca confirma ni escribe nada."""
        if not self.llm or self.llm_mode == "off" or len(an.text) > 300:
            return None
        question = (self._prompt(st, awaited) if awaited else
                    "¿Cuál de estos horarios prefieres?" if st["estado"] == "ELEGIR_HORARIO" else
                    (st["pend"] or {}).get("resumen", "¿Confirmas?"))
        acto, conf = self.llm.context_act(question[:300], an.text)
        trace["llm_flujo"] = {"acto": acto, "conf": round(conf, 2)}
        if not acto or conf < 0.8:
            return None
        flow = st["flujo"]
        reprompt = lambda: self._reprompt(st)
        if acto == "DATO" and awaited:
            self._llm_rescue(st, an, {awaited})
            if awaited == "nombre" and not st["slots"].get("nombre"):
                cand = name_in_text(an.text)
                if cand and validate_name(cand)[0]:
                    st["slots"]["nombre"] = validate_name(cand)[1]
            if awaited in self._present(st) or (awaited == "servicio" and st["slots"].get("servicio_id")):
                return self._advance(st, an)
            return None
        if acto == "CORREGIR":
            return self._correct(st, an)
        if acto == "CANCELAR":
            self._fsm(st, "ABORTAR")
            self._end_flow(st)
            return Reply("Va, lo dejamos sin hacer cambios. ¿Algo más?")
        if acto == "ESPERA":
            return Reply("Claro, tómate tu tiempo. " + reprompt())
        if acto in ("PREGUNTA", "OTRA_COSA"):
            v = self.llm.intent(an.text)
            trace["llm"] = {"disponible": v.available, "intent": v.intent, "conf": round(v.confidence, 2)}
            if not v.intent or v.confidence < 0.8 or v.intent not in Intent.__members__:
                return None
            it = Intent(v.intent)
            if it.value in INFO_INTENTS:
                return Reply(self._info(st, it, an) + "\n\n" + reprompt(), intent=it.value)
            if it == Intent.LISTAR_TAREAS:
                return Reply(self._list_tasks_for(an).text + "\n\n" + reprompt(), intent=it.value)
            if it == Intent.CONSULTAR_CITAS and self._is_owner(st):
                return Reply(self._agenda(an).text + "\n\n" + reprompt(), intent=it.value)
            if it in ACTION_FLOW and ACTION_FLOW[it] != flow:
                new = ACTION_FLOW[it]
                carried = {k: v for k, v in st["slots"].items() if k in CARRY}
                self._fsm(st, "ABORTAR")
                trace["cambio_de_flujo"] = f"{flow}→{new} (LLM)"
                self._end_flow(st)
                return self._begin(st, new, an, trace, carried)
        return None

    # ------------------------------------------------------------ correcciones de ortografía habladas
    # «Haziel se escribe con z», «es con be grande», «López va con zeta, no con ese», «sin hache»
    _SPELL_RE = re.compile(
        r"\b(?:se\s+escrib\w*|es|va|lleva|escrib\w*|ponlo|ponla|pon)\s+(con|sin)\s+(doble ele|ele ele|be grande|be larga|"
        r"ve chica|ve corta|i griega|[a-z]+)(?:\s*,?\s*(?:y\s+)?no\s+con\s+(doble ele|be grande|ve chica|i griega|[a-z]+))?")
    _LETTER = {"z": "z", "zeta": "z", "ceta": "z", "seta": "z", "s": "s", "ese": "s", "c": "c", "ce": "c",
               "b": "b", "be": "b", "be grande": "b", "be larga": "b", "v": "v", "ve": "v", "uve": "v", "ve chica": "v",
               "ve corta": "v", "y": "y", "ye": "y", "i griega": "y", "ll": "ll", "doble ele": "ll", "ele ele": "ll",
               "h": "h", "hache": "h", "j": "j", "jota": "j", "g": "g", "ge": "g", "k": "k", "ka": "k", "x": "x",
               "equis": "x", "i": "i", "n": "n", "ene": "n", "m": "m", "eme": "m"}
    # letras que suenan igual: con qué se confunde cada una
    _SOUNDS_LIKE = {"z": "sc", "s": "zc", "c": "sz", "b": "v", "v": "b", "y": "i", "i": "y", "j": "gh", "g": "j",
                    "k": "cq", "x": "js", "n": "m", "m": "n"}
    _SPELL_SKIP = {"se", "escribe", "escribio", "escribe", "es", "va", "con", "sin", "no", "lleva", "pon", "ponlo",
                   "ponla", "mi", "el", "la", "correo", "nombre", "apellido", "y", "pero", "oye", "jarvis", "perdon"}

    def _spelling_fix(self, st: dict, an: Analysis) -> Reply | None:
        m = self._SPELL_RE.search(an.norm)
        if not m:
            return None
        mode, want, wrong = m.group(1), self._LETTER.get(m.group(2)), self._LETTER.get(m.group(3) or "")
        if not want:
            return None
        # «es con h y zeta»: varias letras en la misma frase
        extra = [self._LETTER[x] for x in re.findall(r"\b(?:y|e)\s+(?:con\s+)?(zeta|ese|ce|be|ve|hache|jota|ge|equis|"
                                                       r"doble ele|i griega|ye|[a-z])\b", an.norm[m.end(2):])
                 if x in self._LETTER and self._LETTER[x] != want]
        if wrong == want:             # Whisper suele oír «con z, no con z»: el «no con…» no aporta
            wrong = None
        before = [w for w in re.findall(r"[a-z]+", an.norm[:m.start()]) if w not in self._SPELL_SKIP]
        word = before[-1] if before else None
        slots = st["slots"]
        targets = [("correo", slots.get("correo"))]
        ident = slots.get("identificador")
        if isinstance(ident, dict) and ident.get("tipo") == "correo":
            targets.append(("identificador", ident["valor"]))
        targets.append(("nombre", slots.get("nombre")))
        for field, value in targets:
            if not value:
                continue
            fixed = self._respell(value, word, want, wrong, mode == "sin")
            for x in extra:
                fixed = self._respell(fixed or value, word, x, None, False) or fixed
            if fixed and fixed != value:
                if field == "correo" and not validate_email(fixed)[0]:
                    continue
                if field == "identificador":
                    slots["identificador"] = {"tipo": "correo", "valor": fixed}
                else:
                    slots[field] = fixed
                if field in ("correo", "nombre"):
                    st["mem"][field] = fixed
                if field != "nombre":
                    st["mem"]["identificador"] = {"tipo": "correo", "valor": fixed}
                note = f"Va, lo corregí: {fixed}."
                if st["estado"] == "CONFIRMACION":
                    st["pend"] = None
                    return self._advance(st, an, [note])
                return Reply(note + "\n\n" + self._reprompt(st))
        if word:
            return Reply(f"No encontré «{word}» en lo que me diste. " + self._reprompt(st))
        return None

    def _respell(self, value: str, word: str | None, want: str, wrong: str | None, remove: bool) -> str | None:
        """Cambia una letra de `value` dentro del tramo que suena como `word` («hasiel» ≈ «jaciel»)."""
        local, at, domain = value.partition("@")
        low = local.lower()
        span = (0, len(low))
        if word:
            best = None
            key = phonetic(word)
            for i in range(len(low)):                       # ventana de tamaño parecido a la palabra dicha
                for L in range(max(2, len(word) - 2), len(word) + 3):
                    seg = low[i:i + L]
                    if len(seg) < L:
                        break
                    d = levenshtein(phonetic(seg), key, 3)
                    if best is None or d < best[0] or (d == best[0] and abs(L - len(word)) < abs(best[2] - best[1] - len(word))):
                        best = (d, i, i + L)
            if not best or best[0] > 2:
                return None
            span = best[1:]
        a, b = span
        seg = local[a:b]
        if remove:                                          # «sin hache»
            if want not in seg.lower():
                return None
            i = seg.lower().index(want)
            new = seg[:i] + seg[i + len(want):]
        elif want == "h":                                   # «con hache»: al principio del tramo
            if seg.lower().startswith("h"):
                return None
            if seg[:1].lower() in "jgy":                    # Whisper oye la «h» como j/g/y: «jaciel» → «haciel»
                new = ("H" if seg[:1].isupper() else "h") + seg[1:]
            else:
                new = ("H" if seg[:1].isupper() else "h") + seg
        else:
            pool = wrong or self._SOUNDS_LIKE.get(want, "")
            if want == "ll":
                pool = "y"
            if want == "y" and "ll" in seg.lower():
                i = seg.lower().index("ll")
                new = seg[:i] + "y" + seg[i + 2:]
                return local[:a] + new + local[b:] + at + domain
            idx = next((i for i, ch in enumerate(seg.lower()) if ch in pool and seg.lower()[i:i + len(want)] != want), None)
            if idx is None:
                return None
            rep = want.upper() if seg[idx].isupper() else want
            new = seg[:idx] + rep + seg[idx + 1:]
        return local[:a] + new + local[b:] + at + domain

    def _correct(self, st: dict, an: Analysis) -> Reply:
        spec = self.flows[st["flujo"]].spec
        fields = set(spec.required) | set(spec.optional)
        words = set(re.findall(r"[a-z0-9-]+", an.norm))
        named = [f for f, keys in FIELD_WORDS.items() if f in fields and words & set(keys)]
        if not named and an.emails and "correo" in fields:
            named = ["correo"]
        if not named:
            opts = ", ".join(FIELD_LABEL[f][3:] for f in FIELD_WORDS if f in fields)
            return Reply(f"Claro, ¿qué dato corrijo? ({opts})")
        for f in named:
            for k in {f, "servicio_id" if f == "servicio" else f, "hora_inferida" if f == "hora" else f}:
                st["slots"].pop(k, None)
            st["mem"].pop(f, None)
            if f in ("correo", "telefono"):
                st["mem"].pop("identificador", None)
        st["pend"] = None
        if an.emails or an.phones or an.trans.dates or an.trans.times or an.svc.servicio:
            self._fill(st, an)                     # «corrige el correo, es ana@x.com»: se toma el nuevo valor
        if "nombre" in named:                      # «no, el nombre es Laura Gómez»: el nombre nuevo ya viene en la frase
            m = re.search(r"(?i)\bnombre\s+(?:correcto\s+)?(?:es|era|ser[ií]a|de)\s+(.+?)[.!]?$", an.text)
            if m:
                ok, val = validate_name(m.group(1).strip())[:2]
                if ok:
                    st["slots"]["nombre"] = st["mem"]["nombre"] = val
        return self._advance(st, an, ["Va, corrijo " + " y ".join(FIELD_LABEL[f] for f in named) + "."])

    def _info(self, st: dict, intent: Intent, an: Analysis) -> str:
        prof = self.catalog.perfil()
        if intent == Intent.INFO_SERVICIOS:
            s = an.svc.servicio
            if not s and st["flujo"] and st["slots"].get("servicio_id"):
                s = self.catalog.servicio(st["slots"]["servicio_id"])
            if s:
                precio = f" cuesta ${s['precio']:.0f} y" if s.get("precio") else ""
                tail = "" if st["flujo"] else " ¿Quieres agendarlo?"
                return f"{s['nombre']}{precio} dura {s['duracion_min']} minutos.{tail}"
            return R.lista_servicios(self.catalog.servicios()) + " ¿Quieres agendar alguno?"
        if intent == Intent.INFO_HORARIO:
            return self._horario_text(an)
        if intent == Intent.INFO_NEGOCIO:
            info, words = prof.get("info", {}), set(re.findall(r"[a-z]+", an.norm))
            keys = {"direccion": {"donde", "direccion", "ubicacion", "llego", "llegar", "ubican", "queda", "encuentran"},
                    "pagos": {"tarjeta", "pago", "pagar", "efectivo", "transferencia", "aceptan"},
                    "telefono": {"telefono", "numero", "llamar"}, "estacionamiento": {"estacionamiento", "estacionar"}}
            asked = [k for k, kw in keys.items() if words & kw] or list(keys)
            fmt = {"direccion": "Estamos en {}.", "pagos": "Aceptamos {}.", "telefono": "Nuestro teléfono es {}.",
                   "estacionamiento": "Estacionamiento: {}."}
            parts = [fmt[k].format(info[k]) for k in asked if info.get(k)]
            if parts:
                return " ".join(parts)
            extra = f" Puedes escribir a {prof['correo_negocio']}." if prof.get("correo_negocio") else ""
            return "No tengo ese dato registrado." + extra
        if intent == Intent.HORA_FECHA:
            now = self.clock.now()
            d = an.trans.dates[0].start if an is not None and an.trans.dates else now.date()
            if d != now.date():                    # «¿qué día es mañana?» / «¿qué día cae el 25?»
                quien = "Mañana" if d == now.date() + timedelta(days=1) else "Ese día"
                return f"{quien} es {fmt_date(d)}."
            return f"Hoy es {fmt_date(now.date())} y son las {fmt_hhmm(now.strftime('%H:%M'))}."
        if intent == Intent.REPETIR:
            return st["mem"].get("ultimo") or "Todavía no te he dicho nada. ¿En qué te ayudo?"
        if intent == Intent.QUIEN_ERES:
            return (f"{self._soy()}. Agendo, cambio y cancelo citas, te digo qué tienes "
                    f"pendiente y llevo tus tareas. Todo corre en esta computadora.")
        return R.AYUDA_CORTA

    def _horario_text(self, an: Analysis) -> str:
        week = self.catalog.horario_semanal()

        def tramos(day: int) -> str:
            return " y ".join(f"de {fmt_hhmm(a)} a {fmt_hhmm(b)}" for a, b in week.get(day, []))
        if an.trans.dates:                                   # «¿abren el sábado?» / «¿a qué hora abren mañana?»
            d = an.trans.dates[0].start if hasattr(an.trans.dates[0], "start") else date.fromisoformat(an.trans.dates[0].iso())
            wd = d.weekday()
            if not week.get(wd):
                return f"El {WEEKDAY_NAMES[wd]} no abrimos."
            return f"El {WEEKDAY_NAMES[wd]} atendemos {tramos(wd)}."
        groups: list[list[int]] = []
        for day in range(7):
            if week.get(day) and groups and week.get(groups[-1][-1]) == week[day] and groups[-1][-1] == day - 1:
                groups[-1].append(day)
            elif week.get(day):
                groups.append([day])
        parts = []
        for g in groups:
            names = WEEKDAY_NAMES[g[0]] if len(g) == 1 else f"{WEEKDAY_NAMES[g[0]]} a {WEEKDAY_NAMES[g[-1]]}"
            parts.append(f"{names} {tramos(g[0])}")
        closed = [WEEKDAY_NAMES[d] for d in range(7) if not week.get(d)]
        txt = "Nuestro horario: " + "; ".join(parts) + "."
        return txt + (f" {', '.join(closed).capitalize()}: cerrado." if closed else "")

    def _libre_en_flujo(self, st: dict, an: Analysis) -> str | None:
        """Horarios libres del día que se está agendando (o del que mencionó), sin salir del flujo."""
        d = an.trans.dates[0].start if an.trans.dates else (
            date.fromisoformat(st["slots"]["fecha"]) if st["slots"].get("fecha") else None)
        if d is None:
            return None
        libre = self._libre_txt(st["slots"]["servicio_id"], d, st["slots"].get("recurso_id"),
                                dur=st["slots"].get("duracion"))
        return libre or f"{self._dia_relativo(d)[:1].upper()}{self._dia_relativo(d)[1:]} ya no tengo lugar."

    def _begin_borrar(self, st: dict, an: Analysis, trace: dict) -> Reply:
        """«borra la tarea de lavar el coche» sin esa tarea: decirlo antes de mostrar la lista."""
        rep = self._begin(st, "borrar_tarea", an, trace)
        if st["estado"] == "PEDIR_TAREA_IDS":
            m = re.search(r"(?i)\btareas?\s+(?:de|del|que\s+dice|llamada)\s+(.+)$", an.original or an.text)
            if m and not re.match(r"(?i)(?:hoy|ma[nñ]ana|la semana)\b", m.group(1)):
                rep.text = f"No encontré una tarea «{m.group(1).strip(' .?!¿¡')}». " + rep.text
        return rep

    def _complete_tasks(self, st: dict, an: Analysis) -> Reply:
        meta = "IN_PROGRESS" if EMPEZADA_RE.search(an.norm) else "DONE"   # «ya empecé el resumen» ≠ «ya terminé»
        como = "en progreso" if meta == "IN_PROGRESS" else "hecha"
        ids = self._pick_tasks(an)
        if not ids:
            lst = self._list_tasks().text
            return Reply(lst + f"\n¿Cuál marco como {como}? Dime el número.")
        orden = ["TODO", "IN_PROGRESS", "REVIEW", "DONE"]
        done = []
        for tid in ids:
            t = self.tasks.obtener(tid)
            # recorre la FSM de tareas (TODO→IN_PROGRESS→REVIEW→DONE) hasta la meta
            while t and t["estado"] in orden and orden.index(t["estado"]) < orden.index(meta):
                nxt = next(dst for (src, ev), dst in TASK_EVENTS.items() if src == t["estado"] and ev != "rechazar")
                args = {"tarea_id": tid, "estado": nxt}
                self.policy.authorize("actualizar_estado_tarea", args, "BAJO_RIESGO")
                if not self.runner.call(st["sesion"], "actualizar_estado_tarea", args).get("ok"):
                    break
                t = self.tasks.obtener(tid)
            if t and t["estado"] == meta:
                done.append(t["titulo"])
        if not done:
            return Reply(f"No pude marcar esa tarea como {como}.")
        return Reply(f"✅ Marqué como {como}: " + ", ".join(f"«{x}»" for x in done) + ".")

    def _pick_tasks(self, an: Analysis) -> list[int]:
        """¿Qué tareas quiere borrar? Por número («la 2», «#3», «la 1 y la 4»), «todas», o por parecido con el título."""
        ts = self.tasks.listar(True)
        ids_ok = {t["id"] for t in ts}
        words = re.findall(r"[a-z0-9#]+", an.norm)
        if {"todas", "todos"} & set(words):
            return [t["id"] for t in ts]
        nums: list[int] = []
        for m in TASK_NUM_RE.finditer(an.norm):
            n = int(next(g for g in m.groups() if g))
            if n in ids_ok and n not in nums:
                nums.append(n)
        for i, w in enumerate(words):          # «la tarea tres» / «la dos»
            if w in NUM_WORDS and i and words[i - 1] in ("tarea", "la", "el", "numero", "pendiente") \
                    and NUM_WORDS[w] in ids_ok and NUM_WORDS[w] not in nums:
                nums.append(NUM_WORDS[w])
        if nums:
            return nums
        # «la dos» cuando los números son #20, #21…: es la posición en la lista de pendientes que se le mostró
        pend = [t["id"] for t in ts if t.get("estado") != "DONE"]
        pos = [int(next(g for g in m.groups() if g)) for m in TASK_NUM_RE.finditer(an.norm)]
        pos += [NUM_WORDS[w] for i, w in enumerate(words) if w in NUM_WORDS and i
                and words[i - 1] in ("tarea", "la", "el", "numero", "pendiente")]
        pos = [n for n in dict.fromkeys(pos) if 1 <= n <= len(pend)]
        if pos:
            return [pend[n - 1] for n in pos]
        req = {w for w in words if len(w) > 2 and w not in _TITLE_STOP and not re.fullmatch(_DEL, w)}
        scored = []
        for t in ts:
            tw = {w for w in normalize(t["titulo"]).split() if len(w) > 2 and w not in _TITLE_STOP}
            common = len(req & tw)
            if common:
                scored.append((common / max(1, len(tw)), t["id"]))
        scored.sort(reverse=True)
        if scored and (len(scored) == 1 or scored[0][0] > scored[1][0]):
            return [scored[0][1]]
        return []

    def _pc_command(self, st: dict, an: Analysis) -> Reply | None:
        """«¿Qué ves?», «abre YouTube», «busca X en Google», «pon Bad Bunny en Spotify». Lista blanca; sólo el dueño."""
        n = " ".join(re.findall(r"[a-z0-9]+", normalize(an.text)))
        see, srch, play, opn = SEE_RE.search(n), SEARCH_RE.search(n), PLAY_RE.search(n), OPEN_RE.search(n)
        target = lookup(opn.group(1)) if opn else None
        if not (see or srch or play or target):
            if opn and not (an.afd.labels - {"URGENTE"}):      # «abre la página del banco»: no está en la lista
                return Reply(f"No tengo «{opn.group(1)}» en mi lista de sitios y apps. Puedo abrir YouTube, Google, "
                             f"Gmail, Notion, WhatsApp, Spotify, la calculadora… o buscarlo: «busca {opn.group(1)} en "
                             f"Google».", intent="ABRIR")
            return None
        if not self._is_owner(st):
            return Reply("Eso sólo funciona en la app de escritorio de quien administra la agenda.", intent="ABRIR")
        tail = ("\n\n" + self._reprompt(st)) if st["flujo"] else ""
        if see:
            return Reply("Déjame ver…" + tail, intent="VER", accion="ver")
        if srch:
            tool, args = "buscar_web", {"consulta": srch.group(1), "sitio": srch.group(2)}
        elif play:
            q = next((g for g in play.groups()[2:] if g is not None), None)
            q = play.group(1) if q is None else q
            q = re.sub(r"^(?:musica|canciones|la cancion|una cancion|algo)\s+(?:de\s+)?", "", q or "").strip()
            tool, args = "reproducir_musica", {"consulta": q, "donde": play.group(2) or "spotify"}
        else:
            tool, args = "abrir", {"destino": opn.group(1)}
        self.policy.authorize(tool, args, "BAJO_RIESGO")         # abrir algo no cambia la agenda: sin confirmación
        res = self.runner.call(st["sesion"], tool, args)
        if not res.get("ok"):
            return Reply("No pude abrir eso." + tail, intent="ABRIR")
        if tool == "buscar_web":
            text = f"Listo, busqué «{args['consulta']}» en {res['nombre']}."
        elif tool == "reproducir_musica":
            text = (f"Abrí {res['nombre']} con «{args['consulta']}». Dale play a la que quieras."
                    if args["consulta"] else f"Abrí {res['nombre']}. ¿Qué quieres escuchar?")
        else:
            text = f"Listo, abrí {res['nombre']}."
        return Reply(text + tail, intent="ABRIR")

    _CANT = {"un": 1, "una": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "media": 0.5, "medio": 0.5}

    def _tiempo_relativo(self, text: str) -> str:
        """«en dos horas», «dentro de media hora», «en 30 minutos» → «hoy a las 4:15 pm» (redondeado al cuarto de hora
        siguiente), para que el transductor lo entienda igual que una hora dicha."""
        m = re.search(r"(?i)\b(?:en|dentro\s+de)\s+(\d+|un|una|dos|tres|cuatro|cinco|seis|media|medio)\s+(horas?|minutos?|min)\b",
                      text)
        if not m:
            return text
        n = float(m.group(1)) if m.group(1).isdigit() else self._CANT[m.group(1).lower()]
        mins = n * 60 if m.group(2).lower().startswith("hora") else n
        t = self.clock.now() + timedelta(minutes=mins)
        t += timedelta(minutes=(-t.minute) % 15, seconds=-t.second, microseconds=-t.microsecond)
        dia = "hoy" if t.date() == self.clock.now().date() else "mañana" if t.date() == self.clock.now().date() + \
            timedelta(days=1) else f"el {t.day}"
        h12 = t.hour % 12 or 12
        cuando = f"{dia} a las {h12}:{t.minute:02d} {'am' if t.hour < 12 else 'pm'}"
        return text[:m.start()] + cuando + text[m.end():]

    _MOVER_RE = re.compile(
        r"\b(?:(?P<verbo>adelantala|atrasala|recorrela|muevela|pasala|cambiala|ponla)\s+)?(?:(?:a\s+)?(?:la\s+)?)?"
        r"(?P<n>\d+|un|una|dos|tres|cuatro|media|medio)\s+(?P<u>horas?|minutos?|min)\b"
        r"(?:\s+mas\s+(?P<dir>tarde|temprano|antes|despues))?")

    def _mover_relativo(self, st: dict, text: str) -> str:
        """«mejor muévela una hora más tarde» justo después de agendar: se refiere a la última cita creada o
        movida en esta conversación. Se reescribe como orden de reprogramar (que sigue pidiendo confirmación)."""
        st["mem"].pop("cita_objetivo", None)
        ult = st["mem"].get("ultima_cita")
        if not ult:
            return text
        n = normalize(text)
        # «pásala al viernes a la misma hora» / «cancélala»: el pronombre es la cita recién agendada
        p = re.match(r"^(?:oye\s+|mejor\s+|y\s+)*(pasala|muevela|cambiala|ponla|recorrela|cancelala|borrala|quitala)\b(.*)$", n)
        if p and not self._MOVER_RE.search(n):
            st["mem"]["cita_objetivo"] = ult.get("id")
            if p.group(1) in ("cancelala", "borrala", "quitala"):
                return f"cancela mi cita del {ult['fecha']}"
            resto = re.sub(r"\ba\s+la\s+misma\s+hora\b", f"a las {ult['hora']}", p.group(2)).strip()
            if not re.search(r"\b(a las|a la una|\d{1,2}(:\d\d)?\s*(am|pm))\b", resto):
                resto += f" a las {ult['hora']}"          # sólo cambió el día: conserva la hora
            return f"cambia mi cita del {ult['fecha']} {resto}"
        m = self._MOVER_RE.search(n)
        if not m or not (m.group("dir") or m.group("verbo") in ("adelantala", "atrasala")):
            return text
        if not (m.group("verbo") or re.search(r"\b(muevel|muevan|movel|pasal|cambial|recorr|la cita|mi cita)", n)):
            return text
        cant = float(m.group("n")) if m.group("n").isdigit() else self._CANT[m.group("n")]
        mins = cant * 60 if m.group("u").startswith("hora") else cant
        antes = m.group("dir") in ("temprano", "antes") or m.group("verbo") == "adelantala"
        try:
            t0 = datetime.fromisoformat(f"{ult['fecha']}T{ult['hora']}")
        except ValueError:
            return text
        t = t0 + timedelta(minutes=-mins if antes else mins)
        return f"cambia mi cita del {t0.date().isoformat()} para el {t.date().isoformat()} a las {t:%H:%M}"

    def _pendientes_ordenadas(self) -> list[dict]:
        """Pendientes por urgencia: primero las que vencen antes, luego las sin fecha (las más viejas primero)."""
        return sorted(self.tasks.listar(), key=lambda t: (t.get("vence") is None, t.get("vence") or "", t["id"]))

    def _vence_txt(self, t: dict) -> str:
        if not t.get("vence"):
            return ""
        d, hoy = date.fromisoformat(t["vence"][:10]), self.clock.now().date()
        if d < hoy:
            return f" (venció el {fmt_date(d)})"
        return " (vence hoy)" if d == hoy else " (vence mañana)" if d == hoy + timedelta(days=1) else f" (vence el {fmt_date(d)})"

    def _asistente(self, st: dict, an: Analysis, trace: dict) -> Reply | None:
        """Lo que un buen asistente contesta con los datos, sin pasar por el LLM (que lo rechazaba o lo deformaba):
        próxima cita, cuántas tareas, qué hago primero, «estoy estresado», «ya terminé X», «tengo que X»."""
        if not self._is_owner(st):                  # todo esto lee la agenda y las tareas del dueño
            return None
        n = an.norm
        m = PROXIMA_RE.search(n)
        if m:
            tipo = next(g for g in m.groups() if g)
            res = self.runner.call(st["sesion"], "listar_citas", {"dueno": True})
            citas = res.get("citas", []) if res.get("ok") else []
            if tipo != "cita":                      # «mi reunión» → sólo reuniones; «mi cita» → cualquiera
                citas = [c for c in citas if normalize(c["servicio"]).startswith(tipo)] or []
            nombre = {"cita": "cita", "reunion": "reunión", "llamada": "llamada", "junta": "junta"}[tipo]
            if not citas:
                return Reply(f"No tienes ninguna {nombre} próxima. ¿Quieres agendar una?", intent="CONSULTAR_CITAS")
            c = citas[0]
            que = c["servicio"] + (f": {c['notas']}" if c.get("notas") and c["notas"] != "-" else "")
            return Reply(f"Tu próxima {nombre} es el {c['cuando']} — {que}.", intent="CONSULTAR_CITAS")
        if CUANTAS_RE.search(n):
            ts = self._pendientes_ordenadas()
            if not ts:
                return Reply("No te falta ninguna tarea. 🎉", intent="LISTAR_TAREAS")
            lista = "; ".join(f"«{t['titulo']}»{self._vence_txt(t)}" for t in ts[:5])
            mas = f" y {len(ts) - 5} más" if len(ts) > 5 else ""
            return Reply(f"Te faltan {len(ts)} tarea{'s' if len(ts) != 1 else ''}: {lista}{mas}.", intent="LISTAR_TAREAS")
        estres = ESTRES_RE.search(n)
        if estres or PRIORIDAD_RE.search(n):
            ts = self._pendientes_ordenadas()
            head = "Tranquilo, vamos por partes. " if estres else ""
            if not ts:
                return Reply(head + "No tienes tareas pendientes. ¿Quieres que anote algo?", intent="LISTAR_TAREAS")
            t = ts[0]
            por_que = "porque es la que vence antes" if t.get("vence") else "porque es la que llevas más tiempo sin hacer"
            sigue = f" Después: «{ts[1]['titulo']}»{self._vence_txt(ts[1])}." if len(ts) > 1 else ""
            return Reply(f"{head}Tienes {len(ts)} pendiente{'s' if len(ts) != 1 else ''}. Empieza por «{t['titulo']}»"
                         f"{self._vence_txt(t)}, {por_que}.{sigue}", intent="LISTAR_TAREAS")
        m = TENGO_QUE_RE.search(n)
        if m and m.group(1) not in NO_ES_TAREA and not an.svc.servicio and self._is_owner(st):
            self._begin(st, "tarea", an, trace)
            if st["flujo"] == "tarea" and not st["slots"].get("titulo"):
                raw = an.text[an.text.lower().find(m.group(1)[:4]):] if m.group(1)[:4] in an.text.lower() else m.group(1)
                self._set_title(st, raw, an)
            return self._advance(st, an) if st["flujo"] == "tarea" else None
        return None

    def _sounds_done(self, an: Analysis) -> bool:
        """«ya pagué la luz» marca hecha la tarea «pagar la luz» si se parece a una tarea pendiente."""
        if not (DONE_RE.search(an.norm) or EMPEZADA_RE.search(an.norm)) or an.afd.intent in (Intent.AFIRMAR, Intent.NEGAR) and len(an.norm.split()) <= 2:
            return False
        if an.trans.dates or an.trans.times or {"cita", "citas"} & set(an.norm.split()):
            return False
        pend = self.tasks.listar()
        req = {w for w in re.findall(r"[a-z]+", an.norm) if len(w) > 2 and w not in _TITLE_STOP and w not in
               ("esta", "quedo", "hice", "pague", "compre", "termine", "acabe", "empece", "comence")}
        for t in pend:
            tw = {w for w in normalize(t["titulo"]).split() if len(w) > 2 and w not in _TITLE_STOP}
            if req & tw or any(a[:4] == b[:4] and len(a) >= 5 and len(b) >= 5 for a in req for b in tw):
                return True
        return False

    _REFORM_ACTIONS = {Intent.AGENDAR, Intent.REPROGRAMAR, Intent.CANCELAR, Intent.TAREA, Intent.LISTA_ESPERA,
                       Intent.COMPLETAR_TAREA, Intent.BORRAR_TAREA, Intent.CORREGIR}

    def _reformulate(self, st: dict, an: Analysis, trace: dict) -> Reply | None:
        """Último recurso: Qwen reescribe la frase («quebra es» → «qué hora es») y la orden vuelve a los autómatas.
        Consultas: se responden («Entendí: …»). Acciones: primero «¿quisiste decir …?» (el LLM nunca ejecuta)."""
        if not (self.llm and self.llm_mode != "off") or trace.get("reformulado") or len(an.norm.split()) > 25:
            return None
        canon = self.llm.reformulate(an.text)
        if not canon or normalize(canon) == an.norm:
            return None
        an2 = self._analyze(canon, st)
        trace["reformulado"] = canon
        a2 = an2.afd
        if not a2.known or a2.ambiguous or a2.intent in (Intent.DESCONOCIDO, Intent.AFIRMAR, Intent.NEGAR):
            return None
        accion = a2.intent in self._REFORM_ACTIONS or CLEAR_RE.search(an2.norm) or TASK_DELETE_RE.search(an2.norm)
        if accion:
            st["ipend"] = {"flow": None, "text": canon, "reformulada": True}
            return Reply(f"¿Quisiste decir «{canon}»? (sí/no)", intent=a2.intent.value)
        rep = self._route(st, an2, trace)
        rep.text = f"(Entendí: «{canon}»)\n" + rep.text
        rep.intent = rep.intent or a2.intent.value
        return rep

    def _motivo(self, an: Analysis, whole: bool = False) -> str | None:
        """De qué es la cita. En la frase inicial sólo tras «cita/reunión… con/de/para…»; respondiendo a «¿de qué es?»
        vale el texto entero. Se quitan fechas, horas y muletillas; «nada más» = sin motivo («-»)."""
        raw = quitar_duracion(an.text.strip())            # «de 2 horas» es cuánto dura, no de qué es
        raw = re.sub(r"\S+@\S+", " ", raw)              # un correo no es el motivo (se toma como correo aparte)
        if whole:
            if normalize(raw).strip(" .,!¡?¿") in MOTIVO_NONE:
                return "-"
            raw = re.sub(r"(?i)^(?:(?:pues|este|bueno|mmm|eh|ok|es|ser[aá]|ser[ií]a|va\s+a\s+ser|la\s+cita\s+es|para|"
                         r"es\s+una\s+(?:cita|reuni[oó]n|llamada))[, ]+)*", "", raw)
            m = MOTIVO_RE.search(raw)
            if m:
                raw = m.group(1)
        else:
            def sin_cuando(t: str) -> str:              # «reunión el viernes a las 4 para revisar…»
                return re.sub(r"\s+", " ", TITLE_TIME_RE.sub(" ", TITLE_DATE_RE.sub(" ", t)))
            orig = quitar_duracion(an.original) if an.original else None
            m = next((x for x in (MOTIVO_RE.search(raw), MOTIVO_RE.search(sin_cuando(raw)),
                                  MOTIVO_RE.search(orig) if orig else None,
                                  MOTIVO_RE.search(sin_cuando(orig)) if orig else None) if x), None)
            if not m:
                return None
            raw = m.group(1)
        raw = TITLE_DATE_RE.sub(" ", raw)
        raw = TITLE_TIME_RE.sub(" ", raw)
        raw = re.sub(r"(?i)\b(?:a nombre de|mi correo|el correo)\b.*$", "", raw)        # el resto son otros datos
        if an.resource and self._multi():          # «con Ana» es el recurso (con una sola agenda, Ana es la persona)
            raw = re.sub(rf"(?i)\bcon\s+{re.escape(an.resource['nombre'])}\b", " ", raw)
        raw = re.sub(r"\s+", " ", raw).strip(" .,;:!¡?¿")
        dangling = r"(?i)(?:^|\s)(?:para|el|la|los|las|a|de|del|en|y|que|por favor)$"
        while re.search(dangling, raw):
            raw = re.sub(dangling, "", raw).strip(" .,;:")
        content = [w for w in re.findall(r"[a-z]+", normalize(raw)) if len(w) >= 3 and w not in NOT_CONTENT
                   and w not in ("con", "del", "para", "sobre")]
        aliases = {normalize(a) for a, _ in self.catalog._aliases()} | {normalize(s["nombre"]) for s in self.catalog.servicios()}
        if whole and content and " ".join(content) in aliases:      # «sería una reunión»: dijo el servicio, no el motivo
            return "-"
        if not content or len(raw) > 80 or QUESTION_RE.search(an.text):
            return None
        return raw[:1].lower() + raw[1:] if raw[:2].lower() in ("co", "de", "pa", "so", "al") else raw

    def _begin_clear(self, st: dict, an: Analysis, trace: dict) -> Reply:
        """«Despeja mi agenda (de mañana)»: junta las citas y tareas de ese rango y pide confirmación."""
        if not self._is_owner(st):
            return Reply("Eso sólo lo puede hacer el dueño de la agenda. Si quieres cancelar tu cita, dime "
                         "«cancela mi cita».")
        words = set(re.findall(r"[a-z]+", an.norm))
        want_t = bool(words & {"tareas", "tarea", "pendientes"})
        want_c = bool(words & {"citas", "cita", "calendario"})
        if not (want_t or want_c):                       # «mi agenda», «mi día», «mañana», «todo»: ambas cosas
            want_t = want_c = True
        rng = self._day_range(an)
        today = self.clock.now().date()
        d0, d1 = rng or (today, today + timedelta(days=self.max_dias))
        citas = self.runner.bk.agenda(d0, d1) if want_c else []
        tareas = [t for t in self.tasks.listar() if not rng or (t["vence"] and d0.isoformat() <= t["vence"] <= d1.isoformat())] \
            if want_t else []
        if rng and d0 == d1:
            etiqueta = self._day_label(d0)
        elif rng:
            etiqueta = f"del {fmt_date(d0)} al {fmt_date(d1)}"
        else:
            etiqueta = "tu agenda" if want_c and want_t else ("tus citas" if want_c else "tus tareas")
        if not citas and not tareas:
            que = "citas ni tareas" if want_c and want_t else ("citas" if want_c else "tareas pendientes")
            cuando = f" para {etiqueta}" if rng and d0 == d1 else (f" {etiqueta}" if rng else "")
            return Reply(f"No tienes {que}{cuando}: ya está despejado.", intent="DESPEJAR")
        st.update(flujo="despejar", estado="INICIO", slots={}, pend=None, citas_cache=None, opciones=None, alts=None,
                  hints={})
        st["slots"]["objetivo"] = {
            "etiqueta": etiqueta, "tarea_ids": [t["id"] for t in tareas],
            "citas": [{"id": c["id"], "cuando": c["cuando"], "que": R.etiqueta_cita(c["servicio"], c.get("notas"))}
                      for c in citas]}
        rep = self._advance(st, an)
        rep.intent = "DESPEJAR"
        return rep

    def _is_owner(self, st: dict) -> bool:
        return st["sesion"].startswith(OWNER_PREFIXES)

    def _contacto_dueno(self, sesion: str) -> dict:
        """Nombre/correo/teléfono que el dueño ya dio en otra de sus sesiones (la más reciente que los tenga)."""
        cond = " OR ".join("sesion GLOB ?" for _ in OWNER_PREFIXES)      # GLOB distingue mayúsculas (LIKE no)
        rows = self.db.all(f"SELECT slots_json FROM conversaciones WHERE sesion<>? AND ({cond}) "
                           "ORDER BY actualizado_en DESC LIMIT 50", (sesion, *(p + "*" for p in OWNER_PREFIXES)))
        for r in rows:
            mem = json.loads(r["slots_json"]).get("mem", {})
            if mem.get("correo") or mem.get("telefono"):
                return {k: mem[k] for k in ("nombre", "correo", "telefono") if mem.get(k)}
        return {}

    def _day_range(self, an: Analysis) -> tuple[date, date] | None:
        if not an.trans.dates:
            return None
        return min(d.start for d in an.trans.dates), max(d.end or d.start for d in an.trans.dates)

    def _list_tasks_for(self, an: Analysis) -> Reply:
        """«mis tareas» (pendientes) · «todas las tareas» (incluye hechas) · «¿qué tareas tengo el viernes?»"""
        todas = bool(ALL_WORDS & set(re.findall(r"[a-z]+", an.norm)))
        rng = self._day_range(an)
        return self._list_tasks(incluir_hechas=todas, rango=rng)

    @staticmethod
    def _soy() -> str:
        name = _assistant()
        return "Soy tu asistente de agenda" if name == "tu asistente" else f"Soy {name}, tu asistente de agenda"

    def _multi(self) -> bool:
        """¿Hay más de un recurso (profesional/sala/agenda)? Si hay uno solo, no se menciona («Corte con Ana»)."""
        return len(self.catalog.recursos()) > 1

    def _con(self, recurso: str) -> str:
        return f" con {recurso}" if self._multi() else ""

    @staticmethod
    def _de_a(c: dict) -> str:
        """«4:00 pm a 6:00 pm» (o sólo la hora de inicio si no se sabe el fin)."""
        if not c.get("hora_fin") or not c.get("inicio_utc") or BookingService.duracion(c) == c.get("duracion_min"):
            return fmt_hhmm(c["hora"])                   # dura lo típico: basta la hora de inicio
        return f"{fmt_hhmm(c['hora'])} a {fmt_hhmm(c['hora_fin'])}"

    def _day_label(self, d: date) -> str:
        today = self.clock.now().date()
        return "hoy" if d == today else "mañana" if d == today + timedelta(days=1) else f"el {fmt_date(d)}"

    def _agenda(self, an: Analysis, dos_dias: bool = False, st: dict | None = None) -> Reply:
        """Agenda del dueño, por día: sólo hora + servicio de cada cita, y las tareas que vencen ese día.
        Sin fecha: hoy y mañana (si preguntó disponibilidad) o los próximos 14 días (si preguntó qué tiene)."""
        rng = self._day_range(an)
        today = self.clock.now().date()
        dicho = an.norm + " " + normalize(an.original or "")      # la orden SFL pierde el «libre» del usuario
        if rng and rng[0] == rng[1] and re.search(r"\b(libre|desocupad[oa]|ocupad[oa]|disponible)\b", dicho):
            return self._libre_dia(an, rng[0], st)
        d0, d1 = rng or (today, today + timedelta(days=1 if dos_dias else 14))
        citas = self.runner.bk.agenda(d0, d1)
        tareas = [t for t in self.tasks.listar() if t["vence"] and d0.isoformat() <= t["vence"] <= d1.isoformat()]
        por_dia: dict[str, list[str]] = {}
        for c in citas:
            por_dia.setdefault(c["fecha"], []).append(f"• {self._de_a(c)} — {R.etiqueta_cita(c['servicio'], c.get('notas'))}")
        for t in tareas:
            por_dia.setdefault(t["vence"], []).append(f"• Tarea #{t['id']}: {t['titulo']}")
        n_dias = (d1 - d0).days + 1
        if not por_dia:
            if n_dias == 1:
                if dos_dias and st is not None:          # preguntó disponibilidad de un día: ofrecer agendarlo
                    st["ipend"] = {"flow": "agendar", "text": "agendar " + an.text}
                    return Reply(f"{self._day_label(d0)[:1].upper()}{self._day_label(d0)[1:]} lo tienes libre: no hay "
                                 f"nada pendiente. ¿Quieres agendar algo para ese día?")
                if st is not None:                       # «sí» → empieza a agendar ese día
                    st["ipend"] = {"flow": "agendar", "text": "agendar " + an.text}
                return Reply(f"No tienes nada pendiente para {self._day_label(d0)}. ¿Quieres agendar algo?")
            if n_dias == 2 and d0 == today:
                return Reply("No tienes nada pendiente ni hoy ni mañana.")
            return Reply(f"No tienes nada pendiente del {fmt_date(d0)} al {fmt_date(d1)}." if rng else
                         "No tienes nada pendiente en los próximos días.")
        lines: list[str] = []
        for i in range(n_dias):
            d = d0 + timedelta(days=i)
            items = por_dia.get(d.isoformat())
            label = self._day_label(d)
            if items:
                lines.append(f"{label[:1].upper()}{label[1:]}:")
                lines += items
            elif n_dias <= 2:                     # hoy/mañana: decir también el día libre
                lines.append(f"{label[:1].upper()}{label[1:]}: nada pendiente.")
        return Reply("\n".join(lines))

    def _cerrado(self, d: date, today: date) -> str:
        """«El domingo no hay servicio. Puede ser el sábado 12 o el lunes 14 de diciembre.»"""
        abre = self.catalog.horario_semanal()
        txt = f"El {WEEKDAY_NAMES[d.weekday()]} no hay servicio."
        antes = next((d - timedelta(days=i) for i in range(1, 7) if abre.get((d - timedelta(days=i)).weekday())
                      and d - timedelta(days=i) >= today), None)
        despues = next((d + timedelta(days=i) for i in range(1, 7) if abre.get((d + timedelta(days=i)).weekday())), None)
        ops = [f"el {fmt_date(x)}" for x in (antes, despues) if x]
        return txt + (f" Puede ser {' o '.join(ops)}." if ops else "")

    def _libre_dia(self, an: Analysis, d: date, st: dict | None) -> Reply:
        """«¿tengo libre el viernes en la tarde?»: sí/no según las citas de esa franja (las tareas no ocupan hora)."""
        from .automata.vocab import PARTE_DIA_RANGOS
        parte = an.trans.parte_dia
        desde, hasta = PARTE_DIA_RANGOS.get(parte, ("00:00", "24:00"))
        franja = self._day_label(d) + ({"manana": " en la mañana", "tarde": " en la tarde", "noche": " en la noche"}
                                       .get(parte, ""))
        Franja = franja[:1].upper() + franja[1:]
        if not self.catalog.horario_semanal().get(d.weekday()):
            return Reply(f"{Franja} no hay servicio: lo tienes libre, pero no se puede agendar ese día.")
        citas = [c for c in self.runner.bk.agenda(d, d) if desde <= c["hora"][:5] < hasta]
        if not citas:
            if st is not None:
                st["ipend"] = {"flow": "agendar", "text": "agendar " + an.text}
            return Reply(f"Sí, {franja} lo tienes libre. ¿Quieres agendar algo?")
        ocup = "; ".join(f"{self._de_a(c)} — {R.etiqueta_cita(c['servicio'], c.get('notas'))}" for c in citas)
        return Reply(f"{Franja} tienes {len(citas)} cita{'s' if len(citas) > 1 else ''}: {ocup}. "
                     f"Fuera de eso estás libre.")

    def _list_tasks(self, incluir_hechas: bool = False, rango: tuple[date, date] | None = None) -> Reply:
        res = self.runner.call("-", "listar_tareas", {"incluir_hechas": incluir_hechas})
        ts = res["tareas"]
        if rango:
            ts = [t for t in ts if t["vence"] and rango[0].isoformat() <= t["vence"] <= rango[1].isoformat()]
        if not ts:
            if rango:
                return Reply(f"No tienes tareas para el {fmt_date(rango[0])}.")
            return Reply("No tienes tareas guardadas." if incluir_hechas else "No tienes tareas pendientes. 🎉")
        return Reply("Tus tareas:\n" + "\n".join(
            f"#{t['id']} [{ESTADO_LABEL[t['estado']]}] {t['titulo']}" + self._vence_txt(t)
            for t in ts))
