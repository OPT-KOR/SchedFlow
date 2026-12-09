"""Conversaciones reales que fallaban en la app de voz, y lo nuevo que entiende el agente."""
from test_voice_api_mcp_eval import mk


def talk(app, *msgs, sid="c1"):
    r = None
    for m in msgs:
        r = app.agent.handle(sid, m)
    return r


# ---------------------------------------------------------------- bugs reportados (capturas)
def test_correction_is_not_taken_as_a_name():
    app = mk()
    r = talk(app, "quiero un corte con Ana el jueves a las 10 de la mañana", "ana@gmail.com")
    assert r.estado == "PEDIR_NOMBRE"
    r = talk(app, "El correo que te envié está mal lo puedes reescribir.")
    assert r.estado == "PEDIR_CORREO" and "corrijo el correo" in r.text
    r = talk(app, "ana.lopez@gmail.com", "Ana López")
    assert r.estado == "CONFIRMACION" and "ana.lopez@gmail.com" in r.text and "Ana López" in r.text


def test_long_sentence_is_never_a_name():
    app = mk()
    talk(app, "quiero un corte con Ana el jueves a las 10 de la mañana", "ana@gmail.com")
    r = talk(app, "oye no se que poner aqui")
    assert r.estado == "PEDIR_NOMBRE"


def test_pending_appointments_is_not_a_task():
    app = mk()
    r = talk(app, "Que citas hay pendientes.")
    assert r.flujo == "consultar_citas" and r.estado == "PEDIR_IDENTIFICADOR"
    assert not app.tasks.listar(True)


def test_questions_are_not_saved_as_task_titles():
    app = mk()
    r = talk(app, "nueva tarea")               # abre «nueva tarea» y pide el título…
    assert r.estado == "PEDIR_TITULO"
    r = talk(app, "¿Qué tareas hay?")          # …pero una pregunta no es un título
    assert "No tienes tareas" in r.text and not app.tasks.listar(True)
    talk(app, "nueva tarea")
    r = talk(app, "¿qué pongo aquí?")
    assert "no lo guardé" in r.text and not app.tasks.listar(True)
    talk(app, "nueva tarea")
    talk(app, "¿qué tengo para hoy?")                    # ahora es «ver mi agenda», tampoco es un título
    assert not app.tasks.listar(True)


# ---------------------------------------------------------------- tareas: listar, borrar, completar
def test_list_delete_and_complete_tasks():
    app = mk()
    talk(app, "recuérdame pagar la luz el viernes", "/tarea comprar tinte", "/tarea llamar al proveedor")
    ts = app.tasks.listar(True)
    assert [t["titulo"] for t in ts] == ["pagar la luz", "comprar tinte", "llamar al proveedor"]
    assert ts[0]["vence"] == "2026-10-16"                       # la fecha va al campo, no al título
    r = talk(app, "¿qué tareas tengo?")
    assert "#1" in r.text and "#3" in r.text
    r = talk(app, "borra la tarea 2")
    assert r.estado == "CONFIRMACION" and "comprar tinte" in r.text
    r = talk(app, "sí")
    assert "Borré" in r.text and [t["id"] for t in app.tasks.listar(True)] == [1, 3]
    r = talk(app, "la tarea de llamar al proveedor bórrala")     # por título (así lo dicta Whisper)
    assert "llamar al proveedor" in r.text and r.estado == "CONFIRMACION"
    talk(app, "no")
    assert len(app.tasks.listar(True)) == 2                     # «no» no borra nada
    r = talk(app, "marca la 1 como hecha")
    assert "pagar la luz" in r.text and app.tasks.obtener(1)["estado"] == "DONE"


def test_delete_asks_which_and_accepts_all():
    app = mk()
    talk(app, "/tarea comprar pan", "/tarea lavar toallas")
    r = talk(app, "elimina una tarea")
    assert r.estado == "PEDIR_TAREA_IDS" and "¿Cuál borro?" in r.text
    r = talk(app, "todas")
    assert r.estado == "CONFIRMACION" and "#1" in r.text and "#2" in r.text
    talk(app, "sí")
    assert not app.tasks.listar(True)


def test_delete_with_no_tasks():
    app = mk()
    assert "no hay nada que borrar" in talk(app, "borra la tarea 1").text


# ---------------------------------------------------------------- información y conversación
def test_business_info_answers():
    app = mk()
    assert "$150" in talk(app, "¿cuánto cuesta un corte?").text
    assert "Barba" in talk(app, "¿qué servicios tienen?").text
    h = talk(app, "¿a qué hora abren?").text
    assert "lunes de 9:00 am" in h and "martes a sábado" in h and "Domingo: cerrado" in h
    assert "no abrimos" in talk(app, "¿abren el domingo?").text
    assert "tarjeta" in talk(app, "¿aceptan tarjeta?").text
    assert "Av." in talk(app, "¿dónde están?").text
    assert "10:00 am" in talk(app, "¿qué hora es?").text
    last = talk(app, "¿qué día es hoy?").text
    assert talk(app, "repite").text == last
    assert "asistente" in talk(app, "¿quién eres?").text
    assert "Con gusto" in talk(app, "gracias").text


def test_info_question_keeps_the_booking_flow():
    app = mk()
    r = talk(app, "quiero un corte con Ana el jueves a las 10 de la mañana")
    assert r.estado == "PEDIR_CORREO"
    r = talk(app, "oye, ¿cuánto cuesta?")
    assert "$150" in r.text and "correo" in r.text and r.estado == "PEDIR_CORREO"


def test_correct_time_at_confirmation():
    app = mk()
    r = talk(app, "quiero un corte con Ana el jueves a las 10 de la mañana", "ana@gmail.com", "Ana López")
    assert r.estado == "CONFIRMACION" and "10:00 am" in r.text
    r = talk(app, "me equivoqué en la hora, mejor a las 12")
    assert r.estado == "CONFIRMACION" and "12:00 pm" in r.text
    assert "Listo" in talk(app, "sí").text


def test_goodbye_in_the_middle_aborts_without_changes():
    app = mk()
    talk(app, "quiero un corte con Ana el jueves a las 10 de la mañana")
    r = talk(app, "eso es todo, adiós")
    assert r.flujo is None and "Hasta luego" in r.text


def test_dictated_task_title_is_cleaned():
    app = mk()
    talk(app, "Agrega uno tarea para el sábado. Hay que hacer uno base de datos")
    t = app.tasks.listar(True)[-1]
    assert t["titulo"] == "hacer uno base de datos" and t["vence"] == "2026-10-17"
    talk(app, "nueva tarea")
    talk(app, "agrega una tarea de comprar navajas para mañana")
    t = app.tasks.listar(True)[-1]
    assert t["titulo"] == "comprar navajas" and t["vence"] == "2026-10-15"


def test_delete_word_while_asking_title_does_not_create_a_task():
    app = mk()
    talk(app, "/tarea hacer base de datos")
    talk(app, "nueva tarea")
    r = talk(app, "mañana de hacer uno base de datos bórrala")
    assert "hacer base de datos" in r.text and r.estado == "CONFIRMACION"
    assert len(app.tasks.listar(True)) == 1


# ---------------------------------------------------------------- agenda del dueño, disponibilidad, tareas por día
def test_owner_agenda_by_day_includes_appointments_and_tasks():
    app = mk()
    talk(app, "quiero un corte con Ana el jueves a las 10 de la mañana", "ana@gmail.com", "Ana López", "sí", sid="web-1")
    talk(app, "recuérdame comprar navajas el jueves", sid="app-dueno")
    r = talk(app, "¿qué tengo el jueves?", sid="app-dueno")
    assert "10:00 am — Corte" in r.text and "comprar navajas" in r.text and "Ana López" not in r.text
    assert "No tienes nada pendiente para el sábado" in talk(app, "¿qué citas hay el sábado?", sid="app-dueno").text
    r = talk(app, "¿qué citas hay pendientes?", sid="app-dueno")      # sin día: próximos días
    assert "Mañana:" in r.text and "10:00 am — Corte" in r.text
    # el canal del cliente (chat web) no ve la agenda de otros: pide identificarse
    r = talk(app, "¿qué citas hay el jueves?", sid="web-2")
    assert r.estado == "PEDIR_IDENTIFICADOR" and "Ana López" not in r.text


def test_owner_availability_lists_what_is_booked_today_and_tomorrow():
    app = mk()
    r = talk(app, "¿qué disponibilidad hay?", sid="app-dueno")
    assert r.text == "No tienes nada pendiente ni hoy ni mañana."
    r = talk(app, "¿hay lugar el viernes?", sid="app-dueno")
    assert r.text == ("El viernes 16 de octubre lo tienes libre: no hay nada pendiente. "
                      "¿Quieres agendar algo para ese día?")
    r = talk(app, "sí", sid="app-dueno")                       # acepta: abre el agendado con el viernes ya puesto
    assert r.flujo == "agendar" and r.estado == "PEDIR_SERVICIO"
    assert "viernes 16" in talk(app, "corte", sid="app-dueno").text     # la fecha ya quedó: pasa a pedir la hora
    talk(app, "/reset", sid="app-dueno")
    talk(app, "quiero un corte con Ana mañana a las 11 de la mañana", "ana@gmail.com", "Ana López", "sí", sid="web-1")
    talk(app, "recuérdame comprar navajas mañana", sid="app-dueno")
    r = talk(app, "¿qué disponibilidad hay?", sid="app-dueno")
    assert r.text == "Hoy: nada pendiente.\nMañana:\n• 11:00 am — Corte\n• Tarea #1: comprar navajas"


def test_availability_defaults_to_today_and_tomorrow():
    app = mk()
    r = talk(app, "¿qué disponibilidad hay?")
    assert "Horarios libres de Corte" in r.text and "miércoles 14" in r.text and "jueves 15" in r.text
    assert "Si es para otra cosa" in r.text and "barba" in r.text
    r = talk(app, "¿hay lugar el viernes para barba?")
    assert "Barba" in r.text and "viernes 16" in r.text and "jueves 15" not in r.text


def test_list_all_tasks_and_by_day():
    app = mk()
    talk(app, "recuérdame pagar la luz el viernes", "/tarea comprar tinte", "marca la 2 como hecha")
    assert "comprar tinte" not in talk(app, "mis tareas").text              # pendientes
    r = talk(app, "lista todas las tareas")
    assert "comprar tinte" in r.text and "Hecha" in r.text
    r = talk(app, "¿qué tareas tengo para el viernes?")
    assert "pagar la luz" in r.text and "comprar tinte" not in r.text
    assert "No tienes tareas para" in talk(app, "¿qué tareas tengo para el sábado?").text


def test_time_and_date_come_from_the_clock():
    app = mk()                                  # en las pruebas el reloj es fijo; en la app es el de la laptop
    assert "miércoles 14 de octubre" in talk(app, "¿qué día es hoy?").text
    assert "10:00 am" in talk(app, "¿qué hora es?").text


# ---------------------------------------------------------------- «Jarvis, hola» guardado como tarea (bitácora real)
def test_greeting_while_asking_title_is_not_a_task():
    app = mk()
    r = talk(app, "nueva tarea")
    assert r.estado == "PEDIR_TITULO"
    r = talk(app, "hola")                       # la voz quita «Jarvis»: llega «hola»
    assert r.estado == "PEDIR_TITULO" and r.text.startswith("¡Hola!") and not app.tasks.listar(True)
    r = talk(app, "sí")
    assert r.estado == "PEDIR_TITULO" and not app.tasks.listar(True)
    r = talk(app, "comprar pan")
    assert r.estado == "PEDIR_VENCE"
    r = talk(app, "no")                                     # «¿para cuándo?» → «no» = sin fecha, no cancela
    assert app.tasks.listar(True)[0]["titulo"] == "comprar pan"


def test_no_while_asking_a_slot_aborts_without_saving():
    app = mk()
    talk(app, "nueva tarea")
    r = talk(app, "no")
    assert r.flujo is None and "sin hacer cambios" in r.text and not app.tasks.listar(True)


def test_capability_question_does_not_open_a_task():
    app = mk()
    r = talk(app, "¿puedes agendar tareas con fecha?")
    assert r.flujo is None and "Dime qué anoto" in r.text and not app.tasks.listar(True)


def test_title_without_content_is_rejected():
    app = mk()
    talk(app, "nueva tarea")
    r = talk(app, "oye este")
    assert r.estado == "PEDIR_TITULO" and not app.tasks.listar(True)


def test_greeting_while_asking_email_reprompts():
    app = mk()
    talk(app, "quiero un corte con Ana el jueves a las 10 de la mañana")
    r = talk(app, "hola")
    assert r.estado == "PEDIR_CORREO" and "correo" in r.text


def test_tarea_sin_fecha_pregunta_el_vencimiento():
    app = mk()
    r = talk(app, "anota comprar el regalo de mi mamá")
    assert r.estado == "PEDIR_VENCE" and "¿Para cuándo es?" in r.text and not app.tasks.listar(True)
    r = talk(app, "para el viernes")
    t = app.tasks.listar(True)[-1]
    assert t["titulo"] == "comprar el regalo de mi mamá" and t["vence"] is not None


def test_tarea_con_fecha_no_pregunta():
    app = mk()
    talk(app, "anota entregar el reporte el viernes")
    assert app.tasks.listar(True)[-1]["vence"] is not None


# ---------------------------------------------------------------- vistos al probar el tablero en vivo
from schedflow.agent import TITLE_CMD_RE  # noqa: E402
from test_voice_api_mcp_eval import mk  # noqa: E402


def test_sesion_nueva_del_dueno_reusa_su_contacto():
    app = mk()
    st = app.agent._load("app-vieja")
    st["mem"].update(nombre="Haziel", correo="dueno@ejemplo.com")
    app.agent._save(st)
    r = app.agent.handle("app-nueva", "agenda un corte mañana a las 11")
    assert r.estado not in ("PEDIR_CORREO", "PEDIR_NOMBRE", "PEDIR_TELEFONO"), r.text
    assert app.agent._load("app-nueva")["mem"]["correo"] == "dueno@ejemplo.com"
    # un cliente (sesión web) no hereda el contacto del dueño
    assert app.agent._contacto_dueno("app-nueva") and not app.agent._load("web-1")["mem"]


def test_cancelala_no_es_un_nombre():
    assert not mk().agent._looks_like_name("cancélala")


def test_anota_la_tarea_no_va_en_el_titulo():
    assert TITLE_CMD_RE.sub("", "anota la tarea preparar las diapositivas") == "preparar las diapositivas"
    assert TITLE_CMD_RE.sub("", "anota la lista de compras") == "la lista de compras"


def test_anota_la_tarea_con_fecha_no_va_en_el_titulo():
    for msg, titulo in [("anota la tarea ensayar la demo para el viernes", "ensayar la demo"),
                        ("anota tarea lavar el coche para el lunes", "lavar el coche"),
                        ("anota la lista de compras para mañana", "la lista de compras")]:
        app = mk()
        app.agent.handle("t", msg)
        assert app.tasks.listar(True)[0]["titulo"] == titulo
