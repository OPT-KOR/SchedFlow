"""Comprensión robusta: corrector fonético, AFD «débil» → LLM, comandos de voz, ruidos y agenda genérica."""
import json

from schedflow.automata.arbiter import LLMVerdict, arbitrate
from schedflow.automata.corrector import Corrector, levenshtein, phonetic
from schedflow.automata.intent import Intent, IntentClassifier
from schedflow.automata.text import normalize
from schedflow.bootstrap import build_app
from schedflow.llm.backends import FakeBackend
from schedflow.llm.extractor import LLMExtractor
from schedflow.services.clock import FixedClock
from test_conversacion import talk
from test_voice_api_mcp_eval import mk
from conftest import CFG, NOW


# ---------------------------------------------------------------- corrector
def test_phonetic_key_merges_spanish_homophones():
    assert phonetic("vorra") == phonetic("borra")
    assert phonetic("sita") == phonetic("cita") == phonetic("zita")
    assert phonetic("ora") == phonetic("hora")
    assert phonetic("questa") == phonetic("cuesta")
    assert levenshtein("kasa", "kosa") == 1 and levenshtein("abc", "abcdef", limit=2) == 3


def test_corrector_fixes_misheard_words_but_not_real_ones():
    c = Corrector(["corte", "barba"])
    fix = lambda t: c.correct(normalize(t))[0]
    assert fix("vorra la tare 3") == "borra la tarea 3"
    assert fix("ke ora es") == "que hora es"
    assert fix("mis tares") == "mis tareas"                      # plural con plural, no «tarea» ni «tardes»
    assert fix("disponivilidad para el sabado") == "disponibilidad para el sabado"
    assert fix("ajenda un korte el biernes") == "agenda un corte el viernes"
    # palabras reales que no son del vocabulario se quedan como están
    for t in ("hacer una base de datos", "pagar la luz", "comprar navajas", "quisiera apartar",
              "pueden atenderme", "ana punto lopez"):
        assert fix(t) == normalize(t)


def test_weak_afd_lets_a_confident_llm_decide():
    clf = IntentClassifier()
    assert clf.classify("el viernes a las 5", has_slots=True).weak            # AGENDAR implícito
    assert clf.classify("mas tareas").weak                                    # «tarea» sin verbo de crear
    assert not clf.classify("anota comprar pan").weak
    assert clf.classify("no puedo el martes lo pasamos al jueves").weak       # «no» al inicio de frase larga
    assert not clf.classify("si asi esta bien").weak
    afd = clf.classify("mas tareas")
    d = arbitrate(afd, LLMVerdict(True, "LISTAR_TAREAS", 0.95))
    assert d.action == "ACEPTAR" and d.intent == Intent.LISTAR_TAREAS
    strong = clf.classify("cancela mi cita")
    assert arbitrate(strong, LLMVerdict(True, "AGENDAR", 0.95)).action == "REFORMULAR"


def test_misheard_delete_command_opens_delete_flow_not_new_task():
    app = mk()
    talk(app, "/tarea comprar tinte", "/tarea pagar la luz")
    r = talk(app, "vorra la tare 2")
    assert r.flujo == "borrar_tarea" and r.estado == "CONFIRMACION" and "pagar la luz" in r.text
    assert len(app.tasks.listar(True)) == 2
    r = talk(app, "listame mas tareas")
    assert r.flujo is None and "comprar tinte" in r.text


def test_llm_is_asked_when_afd_guessed():
    calls = []

    def fake(prompt, options):
        calls.append(prompt)
        return {"LISTAR_TAREAS": 0.97}
    app = mk()
    app.agent.llm, app.agent.llm_mode = LLMExtractor(FakeBackend(intent_fn=lambda *_: None)), "assist"
    app.agent.llm.backend.choose = fake
    talk(app, "/tarea comprar tinte")
    r = talk(app, "y los pendientes que onda")
    assert calls and r.flujo is None and "comprar tinte" in r.text


# ---------------------------------------------------------------- voz: cambiar de voz y velocidad
def test_voice_change_commands_and_followups():
    app = mk()
    for phrase in ("no me gusta tu voz, cámbiala", "probemos otra boz", "cambia de voz"):
        r = talk(app, phrase, sid=f"app-{phrase[:4]}")
        assert r.accion == "cambiar_voz" and "quieres probar otra" in r.text
    r = talk(app, "otra", sid="app-camb")
    assert r.accion == "cambiar_voz"
    r = talk(app, "la anterior", sid="app-camb")
    assert r.accion == "voz_anterior"
    r = talk(app, "sí, así está bien", sid="app-camb")
    assert r.accion is None and "Me quedo con esta voz" in r.text


def test_voice_change_in_the_middle_of_a_booking_keeps_the_flow():
    app = mk()
    r = talk(app, "quiero un corte el jueves a las 10 de la mañana", "cambia de voz")
    assert r.accion == "cambiar_voz" and r.flujo == "agendar" and r.estado == "PEDIR_CORREO"


def test_speed_commands():
    app = mk()
    assert talk(app, "habla más despacio", sid="a").accion == "mas_lento"
    assert talk(app, "todavía más", sid="a").accion == "mas_lento"
    assert talk(app, "hablas muy rápido", sid="b").accion == "mas_lento"
    assert talk(app, "hablas muy lento", sid="c").accion == "mas_rapido"
    assert talk(app, "más rápido porfa", sid="d").accion == "mas_rapido"
    assert talk(app, "habla normal", sid="e").accion == "velocidad_normal"
    # «lo más rápido posible» al agendar sigue siendo agendar
    assert talk(app, "agéndame un corte lo más rápido posible", sid="f").flujo == "agendar"


# ---------------------------------------------------------------- ruidos con humor
def test_cough_and_sneeze_get_a_friendly_answer():
    app = mk()
    r = talk(app, "Cof, cof, cof.")
    assert r.intent == "RUIDO" and "agua" in r.text
    assert talk(app, "¡Achú!").text.startswith("¡Salud!")
    r = talk(app, "quiero un corte el jueves a las 10 de la mañana", "cof cof")
    assert r.flujo == "agendar" and r.estado == "PEDIR_CORREO" and "correo" in r.text   # retoma lo que faltaba


# ---------------------------------------------------------------- agenda genérica de un solo recurso
def test_single_resource_agenda_does_not_name_the_resource(tmp_path):
    cfg = json.loads((CFG / "negocio.ejemplo.json").read_text(encoding="utf-8"))
    cfg["negocio"]["nombre"] = "SchedFlow"
    cfg["servicios"] = [{"nombre": "Reunión", "duracion_min": 60, "alias": ["reunion", "junta"]}]
    cfg["recursos"] = [dict(cfg["recursos"][0], servicios=["Reunión"])]
    path = tmp_path / "agenda.json"
    path.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    app = build_app(negocio=str(path), clock=FixedClock(NOW))
    name = cfg["recursos"][0]["nombre"]
    r = talk(app, "agenda una reunión el jueves a las 10 de la mañana", "ana@gmail.com", "Ana López")
    assert r.estado == "CONFIRMACION" and f"con {name}" not in r.text and "Reunión" in r.text
    assert "barba" not in talk(app, "hola", sid="otro").text.lower()


# ---------------------------------------------------------------- ortografía hablada
def test_spoken_spelling_fixes_the_email_already_given():
    app = mk()
    r = talk(app, "quiero un corte el jueves a las 10 de la mañana", "ramirezramirezhasiel@gmail.com")
    assert r.estado == "PEDIR_NOMBRE"
    # Whisper oye «Jaciel» y «no con z» (en vez de «no con s»): igual se entiende
    r = talk(app, "Jaciel se escribió con z, no con z.")
    assert "ramirezramirezhaziel@gmail.com" in r.text and r.estado == "PEDIR_NOMBRE"
    r = talk(app, "Haziel Ramírez")
    assert r.estado == "CONFIRMACION" and "ramirezramirezhaziel@gmail.com" in r.text


def test_spoken_spelling_in_confirmation_rebuilds_the_summary():
    app = mk()
    r = talk(app, "quiero un corte el jueves a las 10 de la mañana", "ana.lopes@gmail.com", "Ana López")
    assert r.estado == "CONFIRMACION"
    r = talk(app, "lopez se escribe con zeta")
    assert r.estado == "CONFIRMACION" and "ana.lopez@gmail.com" in r.text and "¿Confirmas?" in r.text
    r = talk(app, "valdez va con be grande")
    assert "No encontré «valdez»" in r.text


# ---------------------------------------------------------------- a mitad de un agendado (sondas con Qwen real)
def test_name_after_a_relationship_word():
    from schedflow.automata.lexer import extract_name, name_in_text
    assert extract_name("ponle a nombre de mi jefe, Carlos Pérez") == "Carlos Pérez"
    assert extract_name("a nombre de Ana López") == "Ana López"
    assert name_in_text("pues el mío, Haziel") == "Haziel"
    app = mk()
    r = talk(app, "quiero un corte el jueves a las 10 de la mañana", "ana@gmail.com", "ponle a nombre de mi jefe, Carlos Pérez")
    assert r.estado == "CONFIRMACION" and "a nombre de Carlos Pérez" in r.text


def test_questions_mid_booking_keep_the_flow():
    app = mk()
    talk(app, "/tarea comprar tinte")
    r = talk(app, "quiero un corte el jueves a las 10 de la mañana", "¿y cuánto dura?")
    assert r.text.startswith("Corte cuesta $150 y dura 30 minutos.") and r.estado == "PEDIR_CORREO"
    r = talk(app, "¿qué tareas tengo?")
    assert "comprar tinte" in r.text and r.flujo == "agendar" and r.estado == "PEDIR_CORREO"


def test_task_created_mid_booking_does_not_inherit_the_appointment_date():
    app = mk()
    r = talk(app, "quiero un corte el jueves a las 10 de la mañana", "mejor anótame una tarea de comprar café")
    assert r.estado == "PEDIR_VENCE"                          # no toma el jueves de la cita: pregunta
    talk(app, "sin fecha")
    t = app.tasks.listar(True)[-1]
    assert t["titulo"] == "comprar café" and t["vence"] is None


def test_llm_in_flow_acts():
    def fake(acts):
        def choose(prompt, options):
            for k, v in acts.items():
                if prompt.rstrip().endswith(f"Usuario: «{k}» →"):
                    return {v: 0.95}
            return None
        return choose
    app = mk()
    app.agent.llm, app.agent.llm_mode = LLMExtractor(FakeBackend()), "assist"
    app.agent.llm.backend.choose = fake({"a ver, deja lo busco": "ESPERA", "sabes qué, ya no, déjalo así": "CANCELAR",
                                         "pues el mío, Haziel": "DATO", "oye lo que te di antes no era": "CORREGIR"})
    talk(app, "quiero un corte el jueves a las 10 de la mañana")
    assert talk(app, "a ver, deja lo busco").text.startswith("Claro, tómate tu tiempo.")
    r = talk(app, "ana@gmail.com", "pues el mío, Haziel")
    assert r.estado == "CONFIRMACION" and "a nombre de Haziel" in r.text
    r = talk(app, "oye lo que te di antes no era")
    assert r.text.startswith("Claro, ¿qué dato corrijo?") and r.flujo == "agendar"
    r = talk(app, "sabes qué, ya no, déjalo así")
    assert r.flujo is None and "sin hacer cambios" in r.text
    assert app.agent.runner.bk.agenda(NOW.date(), NOW.date().replace(day=30)) == []   # el LLM nunca confirmó nada
