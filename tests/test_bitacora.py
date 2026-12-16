"""Regresión con frases REALES de la bitácora (logs/turnos.jsonl, prueba por voz del 14-oct-2026)."""
from schedflow.automata.corrector import Corrector
from schedflow.automata.text import normalize
from schedflow.voice.stt import normalize_spoken
from test_conversacion import talk
from test_voice_api_mcp_eval import mk

OWNER = "app-dueno"


def booked_saturday_9(app):
    """Una cita hecha antes por otro canal/correo (como la «Llamada» del sábado 9 am de la bitácora)."""
    r = talk(app, "quiero un corte con Ana el sábado a las 9 de la mañana", "otra@correo.com", "Pedro Pérez", "sí", sid="web-viejo")
    assert "Listo" in r.text


def test_owner_cancels_any_appointment_by_day_without_email():
    app = mk()
    booked_saturday_9(app)
    r = talk(app, "borra la cita del sábado", sid=OWNER)
    assert r.flujo == "cancelar" and r.estado == "CONFIRMACION" and "sábado 17" in r.text
    r = talk(app, "sí", sid=OWNER)
    assert "Cancelé" in r.text
    assert "No tienes citas para el sábado" in talk(app, "borra la cita del sábado", sid=OWNER).text


def test_owner_can_move_an_appointment_too():
    app = mk()
    booked_saturday_9(app)
    r = talk(app, "cambia la cita del sábado para el lunes a las 11 de la mañana", sid=OWNER)
    assert r.flujo == "reprogramar" and r.estado == "CONFIRMACION", r.text


def test_choosing_alternatives_is_not_a_trap():
    app = mk()
    booked_saturday_9(app)
    r = talk(app, "agenda un corte con Ana para el sábado a las nueve de la mañana", "ana@gmail.com", "Ana López", sid=OWNER)
    assert r.estado == "ELEGIR_HORARIO", r.text
    r = talk(app, "borra la cita del sábado", sid=OWNER)            # cambia de tema en vez de repetir las opciones
    assert r.flujo == "cancelar"


def test_three_turns_without_progress_release_the_flow():
    app = mk()
    booked_saturday_9(app)
    talk(app, "agenda un corte con Ana para el sábado a las nueve de la mañana", "ana@gmail.com", "Ana López", sid=OWNER)
    talk(app, "borreza citan", sid=OWNER)
    r = talk(app, "que raiz", sid=OWNER)
    assert "cancelar" in r.text and r.flujo == "agendar"             # 2.º: ofrece salida
    r = talk(app, "bu borras atare", sid=OWNER)
    assert r.flujo is None and "no nos estamos entendiendo" in r.text


def test_calendar_and_agenda_words_mean_my_appointments():
    app = mk()
    booked_saturday_9(app)
    for phrase in ("Que hay en el calendario para el sábado.", "El sábado hay algo en el calendario.",
                   "¿Puedes buscar si hay alguna cita para el sábado?", "¿qué hay pendiente para el sábado en el calendario?"):
        r = talk(app, phrase, sid=OWNER)
        assert r.flujo is None and "9:00 am — Corte" in r.text, (phrase, r.text)
    for phrase in ("Que hay en la agenda.", "dime qué hay pendiente en el calendario."):
        r = talk(app, phrase, sid=OWNER)
        assert r.flujo is None and "Corte" in r.text, (phrase, r.text)


def test_follow_up_keeps_the_topic():
    app = mk()
    booked_saturday_9(app)
    talk(app, "¿qué disponibilidad hay?", sid=OWNER)
    r = talk(app, "Y el sábado.", sid=OWNER)
    assert r.flujo is None and "9:00 am — Corte" in r.text
    r = talk(app, "Y disponibilidad, hoy, mañana.", sid="app-otro")
    assert r.text.startswith("No tienes nada pendiente ni hoy ni mañana")


def test_voice_keeps_una_and_titles_drop_the_time():
    assert normalize_spoken("agenda una cita para el sábado") == "agenda una cita para el sábado"
    assert normalize_spoken("cinco cinco uno dos tres cuatro cinco seis siete ocho") == "5512345678"
    app = mk()
    r = talk(app, "recuérdame una tarea para mañana", sid=OWNER)
    assert r.estado == "PEDIR_TITULO"                                  # «una tarea» no es el título
    r = talk(app, "comprar útiles para las cinco de la tarde", sid=OWNER)
    assert "«comprar útiles»" in r.text


def test_article_is_not_a_name():
    app = mk()
    r = talk(app, "quiero un corte el jueves a las 10 de la mañana", "ana@gmail.com", "El paro.")
    assert r.estado == "PEDIR_NOMBRE"


def test_spelling_with_two_letters():
    app = mk()
    talk(app, "quiero un corte el jueves a las 10 de la mañana", "ramirezramirezjaciel@gmail.com")
    r = talk(app, "jacien es con h y zeta.")
    assert "ramirezramirezhaziel@gmail.com" in r.text


def test_voice_by_name_and_original():
    app = mk()
    assert talk(app, "usa la voz de Daniela", sid=OWNER).accion == "voz:daniela"
    assert talk(app, "regresa a la voz original", sid=OWNER).accion == "voz_anterior"


def test_two_requests_in_one_sentence():
    app = mk()
    r = talk(app, "agéndame un corte con Ana para mañana a las diez de la mañana y agrega una tarea de comprar útiles",
             sid=OWNER)
    assert r.flujo == "agendar"
    r = talk(app, "ana@gmail.com", "Ana López", "sí", sid=OWNER)
    assert "Listo" in r.text and "Ahora lo otro que me pediste" in r.text and "¿Para cuándo es?" in r.text
    r = talk(app, "sin fecha", sid=OWNER)                     # la tarea pregunta su vencimiento
    assert "comprar útiles" in r.text


def test_corrector_long_words_can_change_first_sound():
    c = Corrector()
    assert c.correct(normalize("jarvis el talentario"))[0] == "jarvis el calendario"
