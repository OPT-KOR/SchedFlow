"""Editar tareas (bitácora del 14-oct-2026, 23:52: «Mueve la tarea para el domingo» creaba tareas nuevas)."""
from test_bitacora2 import OWNER, mk_generic
from test_conversacion import talk
from test_voice_api_mcp_eval import mk


def tasks(app):
    return {t["id"]: (t["titulo"], t["vence"]) for t in app.tasks.listar(True)}


def test_move_the_only_task_to_sunday():
    app = mk()
    talk(app, "/tarea Hacer la base de datos @mañana", sid=OWNER)
    r = talk(app, "Mueve la tarea para el domingo.", sid=OWNER)
    assert r.text.startswith("✅ Listo: la tarea #1 «Hacer la base de datos» ahora vence el domingo 18"), r.text
    assert tasks(app) == {1: ("Hacer la base de datos", "2026-10-18")}


def test_task_number_is_for_sunday():
    app = mk()
    talk(app, "/tarea comprar pan", "/tarea Hacer la base de datos @mañana", sid=OWNER)
    r = talk(app, "Esta tarea, la número 2 es para el domingo.", sid=OWNER)
    assert "ahora vence el domingo" in r.text and tasks(app)[2][1] == "2026-10-18", r.text
    assert len(tasks(app)) == 2                                             # no creó otra


def test_which_task_and_what_change_are_asked():
    app = mk()
    talk(app, "/tarea comprar pan", "/tarea pagar la luz", sid=OWNER)
    r = talk(app, "puedes editar una tarea", sid=OWNER)
    assert r.flujo == "editar_tarea" and r.estado == "PEDIR_TAREA_IDS" and "¿Cuál cambio?" in r.text
    r = talk(app, "la 2", sid=OWNER)
    assert r.estado == "PEDIR_CAMBIO", r.text
    r = talk(app, "que diga pagar la luz y el agua", sid=OWNER)
    assert "ahora se llama «pagar la luz y el agua»" in r.text and tasks(app)[2][0] == "pagar la luz y el agua"


def test_move_by_title_and_from_one_day_to_another():
    app = mk()
    talk(app, "/tarea comprar pan @mañana", "/tarea pagar la luz @viernes", sid=OWNER)
    assert "vence el lunes" in talk(app, "cambia la tarea de pagar la luz para el lunes", sid=OWNER).text
    r = talk(app, "mueve la tarea de mañana al domingo", sid=OWNER)
    assert "«comprar pan» ahora vence el domingo" in r.text, r.text
    r = talk(app, "a la tarea 1 quítale la fecha", sid=OWNER)
    assert "ya no tiene fecha" in r.text and tasks(app)[1][1] is None


def test_rename_task():
    app = mk()
    talk(app, "/tarea comprar pan", "/tarea pagar luz", sid=OWNER)
    r = talk(app, "cámbiale el nombre a la tarea 1 por comprar pan dulce", sid=OWNER)
    assert "ahora se llama «comprar pan dulce»" in r.text, r.text


def test_cancel_words_never_become_a_title():
    app = mk()
    talk(app, "agrega una tarea pendiente para mañana", sid=OWNER)
    r = talk(app, "Cancelada.", sid=OWNER)
    assert r.flujo is None and app.tasks.listar(True) == [], r.text


def test_title_with_the_word_tareas_is_kept():
    app = mk()
    talk(app, "agrega una tarea pendiente para mañana", sid=OWNER)
    talk(app, "Hay que hacer las tareas de base de datos.", sid=OWNER)
    assert app.tasks.listar(True)[0]["titulo"] == "hacer las tareas de base de datos"


def test_service_said_as_motive_is_not_a_motive():
    app = mk_generic()
    r = talk(app, "agenda una cita para mañana por favor.", "Sería una reunión...", "a las diez de la mañana",
             "una hora", "ana@gmail.com", "Haziel", sid=OWNER)
    assert "Voy a agendar Reunión el" in r.text, r.text


def test_logged_pc_phrases():
    app = mk()
    assert talk(app, "¿me puedes abrir Spotify?", sid=OWNER).text == "Listo, abrí Spotify."
    assert talk(app, "abre exploradores archivos.", sid=OWNER).text == "Listo, abrí el explorador de archivos."
    assert talk(app, "puedes ver lo que estoy sujetando.", sid=OWNER).accion == "ver"


def test_la_dos_es_la_segunda_pendiente_cuando_los_numeros_son_altos():
    app = mk()
    for t in ("viejo uno", "viejo dos", "resumen", "barrer", "comprar pan"):
        talk(app, f"/tarea {t}", sid=OWNER)
    app.tasks.eliminar([1, 2])
    r = talk(app, "marca la dos como hecha", sid=OWNER)          # en pantalla: #3 resumen, #4 barrer, #5 comprar pan
    assert r.text == "✅ Marqué como hecha: «barrer».", r.text


def test_renombrar_de_x_a_y():
    app = mk()
    talk(app, "/tarea resumen", sid=OWNER)
    r = talk(app, "cambia el nombre de la tarea resumen a resumen de física", sid=OWNER)
    assert "ahora se llama «resumen de física»" in r.text, r.text
