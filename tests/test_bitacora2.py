"""Regresión con frases REALES de la segunda prueba por voz (bitácora del 14-oct-2026, 23:02–23:13)."""
import json
from pathlib import Path

from schedflow.automata.corrector import phonetic
from schedflow.bootstrap import build_app
from test_conversacion import talk
from test_voice_api_mcp_eval import NOW, FixedClock, mk

OWNER = "app-dueno"
GENERIC = json.loads((Path(__file__).resolve().parents[1] / "config" / "negocio.local.json").read_text(encoding="utf-8"))


def mk_generic():
    """La agenda genérica (Cita / Reunión / Llamada) que usa la app: pide de qué es cada cita."""
    return build_app(negocio=GENERIC, clock=FixedClock(NOW))


def book(app, frase, motivo=None, sid=OWNER):
    msgs = [frase] + ([motivo] if motivo else []) + ["no sé", "ana@gmail.com", "Haziel", "sí"]   # «no sé» = dura lo típico
    return talk(app, *msgs, sid=sid)


# ---------------------------------------------------------------- tareas: nunca con un título que no se dijo
def test_task_whose_only_words_are_the_date_asks_for_the_title():
    app = mk()
    r = talk(app, "agrega una tarea para mañana.", sid=OWNER)
    assert r.flujo == "tarea" and r.estado == "PEDIR_TITULO", r.text
    assert app.tasks.listar(True) == []
    r = talk(app, "comprar pan", sid=OWNER)
    t = app.tasks.listar(True)[-1]
    assert t["titulo"] == "comprar pan" and t["vence"] == "2026-10-15", r.text


# ---------------------------------------------------------------- citas: «¿de qué es la cita?»
def test_generic_appointment_asks_what_it_is_about():
    app = mk_generic()
    r = talk(app, "Agenda una cita para mañana a las cinco de la tarde.", sid=OWNER)
    assert r.estado == "PEDIR_MOTIVO" and "¿De qué es la cita?" in r.text, r.text
    r = talk(app, "con el dentista", sid=OWNER)
    assert r.estado == "PEDIR_DURACION" and "¿Cuánto va a durar" in r.text, r.text
    r = talk(app, "media hora", "ana@gmail.com", "Haziel", sid=OWNER)
    assert r.estado == "CONFIRMACION" and "Cita con el dentista" in r.text, r.text
    r = talk(app, "sí", sid=OWNER)
    assert "Cita con el dentista" in r.text
    assert "5:00 pm — Cita con el dentista" in talk(app, "qué hay en el calendario", sid=OWNER).text


def test_motive_given_up_front_is_not_asked_again():
    app = mk_generic()
    r = talk(app, "agenda una reunión con el contador el viernes a las 10 de la mañana", sid=OWNER)
    assert r.estado == "PEDIR_DURACION", r.text
    r = talk(app, "una hora", "ana@gmail.com", "Haziel", sid=OWNER)
    assert "Reunión con el contador" in r.text


def test_motive_can_be_skipped():
    app = mk_generic()
    r = talk(app, "agenda una llamada mañana a las 11 de la mañana", "nada más", "un cuarto de hora", "ana@gmail.com",
             "Haziel", sid=OWNER)
    assert r.estado == "CONFIRMACION" and "Voy a agendar Llamada el" in r.text, r.text


def test_barber_profile_does_not_ask_for_a_motive():
    app = mk()
    r = talk(app, "quiero un corte el jueves a las 10 de la mañana")
    assert r.estado == "PEDIR_CORREO"


# ---------------------------------------------------------------- comprensión
def test_add_an_appointment_to_the_calendar_books_it():
    app = mk_generic()
    for frase in ("Agrega una cita en el calendario para mañana a las cinco de la tarde.",
                  "Agregue una cita en el calendario para mañana a las cinco de la tarde."):
        r = talk(app, frase, sid=OWNER)
        assert r.flujo == "agendar", (frase, r.text)
        talk(app, "/reset", sid=OWNER)


def test_delete_verb_with_cita_is_cancel_even_if_misheard():
    app = mk()
    r = talk(app, "quiero un corte con Ana el sábado a las 9 de la mañana", "otra@correo.com", "Pedro Pérez", "sí", sid="web-x")
    r = talk(app, "el borra de esa cita, el tablón.", sid=OWNER)
    assert r.flujo == "cancelar", r.text


def test_all_tasks_with_a_preposition():
    app = mk()
    talk(app, "/tarea comprar pan", "/tarea pagar luz", sid=OWNER)
    r = talk(app, "borra las tareas", sid=OWNER)
    assert r.estado == "PEDIR_TAREA_IDS"
    r = talk(app, "De todas.", sid=OWNER)
    assert r.estado == "CONFIRMACION" and "comprar pan" in r.text and "pagar luz" in r.text, r.text
    assert "tarea_no_encontrada" not in r.text


def test_unknown_task_error_is_human():
    app = mk()
    talk(app, "/tarea comprar pan", sid=OWNER)
    r = talk(app, "borra una tarea", "la del perro", sid=OWNER)
    assert "tarea_no_encontrada" not in r.text


def test_speed_a_little_less_undoes():
    app = mk()
    assert talk(app, "Habla un poco más rápido.", sid=OWNER).accion == "mas_rapido"
    assert talk(app, "Un poco más.", sid=OWNER).accion == "mas_rapido"
    assert talk(app, "Un poquito menos.", sid=OWNER).accion == "mas_lento"


def test_g_before_e_sounds_like_j():
    assert phonetic("ajena") != phonetic("agenda")
    assert phonetic("jente") == phonetic("gente")


# ---------------------------------------------------------------- despejar
def test_clear_tomorrow_cancels_appointments_and_tasks():
    app = mk_generic()
    book(app, "agenda una cita mañana a las 5 de la tarde", "con el dentista")
    talk(app, "/tarea comprar pan @mañana", "/tarea pagar luz @viernes", sid=OWNER)
    r = talk(app, "Despeja mi agenda de mañana.", sid=OWNER)
    assert r.flujo == "despejar" and r.estado == "CONFIRMACION", r.text
    assert "Cita con el dentista" in r.text and "comprar pan" in r.text and "pagar luz" not in r.text
    r = talk(app, "sí", sid=OWNER)
    assert "cancelé 1 cita y borré 1 tarea" in r.text, r.text
    assert app.booking.agenda(NOW.date(), NOW.date().replace(day=30)) == []
    assert [t["titulo"] for t in app.tasks.listar(True)] == ["pagar luz"]


def test_clear_whole_agenda_and_only_tasks():
    app = mk_generic()
    book(app, "agenda una cita mañana a las 5 de la tarde", "con el dentista")
    talk(app, "/tarea comprar pan", sid=OWNER)
    r = talk(app, "despeja mis tareas", sid=OWNER)
    assert "comprar pan" in r.text and "dentista" not in r.text, r.text
    assert "De acuerdo" in talk(app, "no", sid=OWNER).text
    assert len(app.tasks.listar(True)) == 1                   # sin confirmar, no se borra nada
    r = talk(app, "Despeja mi agenda.", sid=OWNER)
    assert "dentista" in r.text and "comprar pan" in r.text


def test_clear_when_nothing_is_there():
    app = mk_generic()
    r = talk(app, "despeja el sábado", sid=OWNER)
    assert r.flujo is None and "ya está despejado" in r.text, r.text


def test_clear_is_owner_only():
    app = mk_generic()
    r = talk(app, "despeja mi agenda", sid="web-cliente")
    assert r.flujo is None and "dueño" in r.text


def test_task_about_cleaning_is_still_a_task():
    app = mk()
    talk(app, "recuérdame limpiar mi cuarto mañana", sid=OWNER)
    assert app.tasks.listar(True)[-1]["titulo"].startswith("limpiar mi cuarto")


# ---------------------------------------------------------------- reformulación (último recurso, con LLM simulado)
def mk_reform(mapping):
    import json as _j
    from schedflow.llm.backends import FakeBackend

    def json_fn(user):
        for k, v in mapping.items():
            if f"Texto: «{k}»" in user:
                return _j.dumps({"orden": v})
        return '{"orden": null}'
    return build_app(negocio=GENERIC, clock=FixedClock(NOW), llm_backend=FakeBackend(lambda t: None, json_fn),
                     llm_mode="assist")


def test_reformulated_question_is_answered_directly():
    app = mk_reform({"quebra es": "qué hora es"})
    r = talk(app, "quebra es", sid=OWNER)
    assert r.text.startswith("(Entendí: «qué hora es»)") and "son las" in r.text, r.text


def test_reformulated_action_asks_first_and_never_executes_alone():
    app = mk_reform({"vorra sataria del pan": "borra la tarea comprar pan"})
    talk(app, "/tarea comprar pan", sid=OWNER)
    r = talk(app, "vorra sataria del pan", sid=OWNER)
    assert r.text == "¿Quisiste decir «borra la tarea comprar pan»? (sí/no)"
    assert len(app.tasks.listar(True)) == 1
    r = talk(app, "sí", sid=OWNER)
    assert r.flujo == "borrar_tarea" and r.estado == "CONFIRMACION"      # y aún así pide su confirmación normal


def test_reformulation_cannot_invent_numbers_and_null_means_not_understood():
    app = mk_reform({"agenda algo": "agenda una cita mañana a las 5", "pásame el control": None})
    assert app.agent.llm.reformulate("agenda algo") is None                 # «5» no lo dijo el usuario
    r = talk(app, "pásame el control", sid=OWNER)
    assert r.text.startswith("No te entendí")


def test_development_paraphrases_without_llm_do_not_regress():
    from schedflow.eval.parafrasis import PARAFRASIS_DESARROLLO, evaluate_agent
    res = evaluate_agent(mk_generic, PARAFRASIS_DESARROLLO)
    assert res["exactitud"] >= 0.97, res["fallos"]
