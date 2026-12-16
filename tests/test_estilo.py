"""Estilo hablado: las plantillas reales (replies.py) se dicen como frases naturales, sin perder ningún dato."""
from datetime import date

from schedflow import replies as R
from schedflow.voice.estilo import hablado, horas
from schedflow.voice.tts import clean_for_speech

HOY = date(2026, 12, 7)


def h(t: str) -> str:
    return hablado(t, HOY)


def test_horas_dice_el_momento_del_dia_una_vez_por_grupo():
    assert horas(["9:00 am", "9:30 am"]) == "9 o 9 y media de la mañana"
    assert horas(["9:00 am", "9:30 am", "4:00 pm"]) == "9, 9 y media de la mañana o 4 de la tarde"
    assert horas(["1:00 pm"]) == "una de la tarde"


def test_servicios_desde_la_plantilla_real():
    txt = R.lista_servicios([{"nombre": "Cita", "duracion_min": 30}, {"nombre": "Reunión", "duracion_min": 60},
                             {"nombre": "Corte", "duracion_min": 45, "precio": 150}])
    assert h(txt) == "Puedo agendarte una cita de 30 minutos, una reunión de una hora o un corte de 45 minutos por $150."


def test_citas_desde_la_plantilla_real():
    txt = R.lista_citas([{"servicio": "Reunión: ver el avance", "recurso": None, "cuando": "miércoles 9 de diciembre, 11:00 am"},
                         {"servicio": "Llamada", "recurso": None, "cuando": "jueves 10 de diciembre, 4:00 pm"}],
                        con_recurso=False)
    assert h(txt) == ("Encontré 2 citas: la 1, reunión para ver el avance, el miércoles 9 de diciembre a las 11 de la "
                      "mañana; la 2, llamada, el jueves 10 de diciembre a las 4 de la tarde. ¿Cuál? Dime el número.")


def test_alternativas_desde_la_plantilla_real():
    alts = R.alternativas([{"fecha": "2026-12-08", "hora": "10:00", "recurso": None},
                           {"fecha": "2026-12-08", "hora": "16:30", "recurso": None}], con_recurso=False)
    txt = (f"Ese horario no está disponible. Opciones cercanas:\n{alts}\n"
           "Responde con el número, dime otra fecha/hora, o escribe «lista de espera».")
    assert h(txt) == ("Ese horario no está disponible. Te puedo ofrecer: la 1, el martes 8 de diciembre a las 10 de la "
                      "mañana; la 2, el martes 8 de diciembre a las 4 y media de la tarde. Dime el número, otra fecha u "
                      "hora, o di «lista de espera».")


def test_horarios_libres():
    txt = ("Horarios libres de Cita:\nmartes 8 de diciembre: " + R.horarios(
        [{"hora": f"{x}"} for x in ("09:00", "09:15", "09:30", "09:45", "10:00")], False) + " …\n"
        "(Si es para otra cosa, dímelo: reunión, llamada…)")
    assert h(txt) == "El martes 8 de diciembre tengo lugar desde las 9 de la mañana."
    pocos = "Horarios libres de Reunión:\nmartes 8 de diciembre: " + R.horarios([{"hora": "16:00"}, {"hora": "17:30"}], False)
    assert h(pocos) == "Para la reunión, el martes 8 de diciembre tengo libre a las 4 o 5 y media de la tarde."


def test_tareas():
    txt = "Tus tareas:\n#1 [Por hacer] pagar la luz (vence 2026-12-11)\n#2 [Hecha] comprar leche"
    assert h(txt) == ("Tienes 2 tareas: la 1, pagar la luz, vence el viernes 11 de diciembre; la 2, comprar leche, "
                      "ya está hecha.")
    assert h("Tus tareas:\n#4 [En progreso] barrer\n¿Cuál borro? Dime el número (o «todas»).") == \
        "Tienes una tarea: la 4, barrer, va en progreso. ¿Cuál borro? Dime el número (o «todas»)."


def test_agenda_por_dia():
    txt = "Hoy (lunes 7 de diciembre):\n• 9:00 am — Reunión: ver el avance\n• Tarea #3: pagar la luz\nMañana:\n• 1:30 pm — Llamada"
    assert h(txt) == ("Hoy (lunes 7 de diciembre): a las 9 de la mañana, reunión para ver el avance y la tarea pagar la "
                      "luz. Mañana: a la una y media de la tarde, llamada.")


def test_confirmaciones_de_citas_y_tareas():
    assert h("Voy a agendar Reunión: ver el avance el miércoles 9 de diciembre a las 11:00 am (entendí la hora como "
             "11:00 am; si querías otra, dímela), a nombre de Luis Pérez (luis@correo.com). ¿Confirmas? (sí/no)") == \
        ("Voy a agendar la reunión para ver el avance el miércoles 9 de diciembre a las 11:00 am, a nombre de Luis "
         "Pérez. ¿Lo confirmo? (sí/no)")
    assert h("✅ Listo: Reunión: ver el avance, miércoles 9 de diciembre, 11:00 am. Cita #1.") == \
        "Listo, quedó agendada la reunión para ver el avance, el miércoles 9 de diciembre a las 11 de la mañana."
    assert h("Voy a cancelar tu cita (Llamada del jueves 10 de diciembre, 4:00 pm). ¿Confirmas? (sí/no)") == \
        "¿Cancelo la llamada del jueves 10 de diciembre a las 4 de la tarde? (sí/no)"
    assert h("✅ Tarea #3 guardada «llamar al proveedor», vence 2026-12-12.") == \
        "Listo, anoté «llamar al proveedor» para el sábado 12 de diciembre."
    assert h("Voy a borrar la tarea #2 «comprar leche». ¿Confirmas? (sí/no)") == "¿Borro la tarea «comprar leche»? (sí/no)"


def test_las_preguntas_no_dan_ejemplos():
    assert R.PREGUNTAS["motivo"]({"el_servicio": "la reunión"}) == "¿De qué es la reunión?"
    assert all("ejemplo" not in R.PREGUNTAS[k]({}) for k in ("fecha", "hora", "titulo", "objetivo", "cambio"))


def test_ejemplos_entre_parentesis_no_se_dicen():
    assert h("¿Qué despejo? (por ejemplo: «despeja mañana», «despeja mis tareas»)") == "¿Qué despejo?"
    assert h("¿De qué es? (por ejemplo: entrevista, junta; o di «nada más» si no quieres ponerle nombre)") == \
        "¿De qué es? Si no quieres ponerle nombre, di «nada más»."


def test_ayuda_hablada_sin_comandos():
    t = clean_for_speech(R.AYUDA)
    assert "/" not in t and "Comandos" not in t and t.endswith("¿Qué necesitas?")


def test_lo_desconocido_pasa_igual():
    assert h("¡Con gusto! ¿Algo más en que te ayude?") == "¡Con gusto! ¿Algo más en que te ayude?"


def test_no_se_pierden_datos():
    """Toda hora/fecha de la pantalla aparece también en lo hablado."""
    txt = R.lista_citas([{"servicio": "Cita", "recurso": None, "cuando": "viernes 11 de diciembre, 5:15 pm"}], False)
    dicho = clean_for_speech(txt)
    assert "11 de diciembre" in dicho and "5 y cuarto de la tarde" in dicho


def test_sin_lugar_hoy_dice_el_dia_y_ofrece_el_siguiente():
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from schedflow.bootstrap import build_app
    from schedflow.services.clock import FixedClock
    app = build_app(negocio="config/agenda.ejemplo.json",
                    clock=FixedClock(datetime(2026, 12, 7, 17, 40, tzinfo=ZoneInfo("America/Mexico_City"))))
    for msg in ("Agéndame una reunión", "ver el avance"):
        app.agent.handle("s", msg)
    r = app.agent.handle("s", "para hoy")
    assert r.text == ("Hoy ya no tienes nada libre. Mañana lo tienes libre todo el día: de 9:00 am a 2:00 pm y "
                      "de 3:00 pm a 7:00 pm. ¿Qué día te acomoda?")
    r = app.agent.handle("s", "mañana")
    assert r.text.startswith("¿A qué hora? Mañana lo tienes libre todo el día: de 9:00 am")


def test_tarea_guardada_con_fecha_legible():
    assert h("✅ Tarea #3 guardada «llamar al proveedor», vence el sábado 12 de diciembre.") == \
        "Listo, anoté «llamar al proveedor» para el sábado 12 de diciembre."


def test_tareas_con_vencimiento_en_palabras():
    txt = "Tus tareas:\n#1 [Por hacer] pagar la luz (vence el viernes 11 de diciembre)\n#2 [Por hacer] barrer (vence hoy)"
    assert h(txt) == "Tienes 2 tareas: la 1, pagar la luz, vence el viernes 11 de diciembre; la 2, barrer, vence hoy."
