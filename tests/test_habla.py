"""El texto que se dice en voz alta no debe leer símbolos («guion», «min», «arroba» de fechas, «IN_PROGRESS»)."""
from datetime import date

import pytest

from schedflow.voice.habla import frases, para_hablar

HOY = date(2026, 12, 7)


def h(t: str) -> str:
    return para_hablar(t, HOY)


@pytest.mark.parametrize("texto, esperado", [
    ("Puedo apartar: 1) Consulta (30 min, $500); 2) Revisión (10 min).",
     "Puedo apartar: 1, Consulta, 30 minutos, 500 pesos; 2, Revisión, 10 minutos."),
    ("Libres el 10/12/2026: 9:00 - 9:30, 10:00–10:30", "Libres el 10 de diciembre: 9 a 9 y media, 10 a 10 y media"),
    ("de 9:00 a 14:00", "de 9 a 2 de la tarde"),
    ("Duración: 10-30 min", "Duración: de 10 a 30 minutos"),
    ("a las 1:15 pm o a las 5 pm", "a la una y cuarto de la tarde o a las 5 de la tarde"),
    ("el viernes a las 11:00 am.", "el viernes a las 11 de la mañana."),
    ("12:30 pm", "12 y media del mediodía"),
    ("7:15 pm, ¿confirmas?", "7 y cuarto de la noche, ¿confirmas?"),
    ("8:05 am", "8 y 5 de la mañana"),
    ("Cita #3 (sí/no)", "Cita número 3"),
    ("¿Confirmas? sí/no", "¿Confirmas? sí o no"),
    ("Te escribo a demo.user@ejemplo.com", "Te escribo a demo punto user arroba ejemplo punto com"),
    ("Tu teléfono es 5512345678", "Tu teléfono es 55, 12, 34, 56, 78"),
    ("/tarea pagar luz @2026-12-10", "tarea pagar luz para el 10 de diciembre"),
    ("vence 2027-01-05", "vence 5 de enero de 2027"),
    ("/estado 1 IN_PROGRESS", "estado 1 en progreso"),
    ("✅ Tarea #2 → En progreso.", "Tarea número 2 a En progreso."),
    ("No tienes tareas pendientes. 🎉", "No tienes tareas pendientes."),
    ("Total: $1,500.50", "Total: 1500 pesos con 50 centavos"),
    ("**Listo**", "Listo"),
])
def test_para_hablar(texto, esperado):
    assert h(texto) == esperado


def test_lista_de_citas_en_renglones():
    t = h("Encontré estas citas:\n1) Reunión — lun 08/12 11:00 am\n2) Llamada — miércoles 10 de diciembre, 12:00 pm\n"
          "¿Cuál? Responde con el número.")
    assert t == ("Encontré estas citas: 1, Reunión, lunes 8 de diciembre 11 de la mañana. 2, Llamada, miércoles 10 de "
                 "diciembre, 12 del mediodía. ¿Cuál? Responde con el número.")


def test_tareas_sin_corchetes_ni_fechas_iso():
    t = h("Tus tareas:\n#2 [En progreso] pagar luz (vence 2026-12-10)\n#3 [Por hacer] barrer")
    assert t == "Tus tareas: número 2, En progreso, pagar luz, vence 10 de diciembre. número 3, Por hacer, barrer"


def test_no_quedan_simbolos_que_se_lean_literal():
    t = h("Horarios libres de Reunión:\nlunes 8 de diciembre: 9:00 am, 9:30 am …\n(Si es para otra cosa, dímelo: "
          "llamada, consulta…)\n• 4:00 pm — Junta · [REVIEW]")
    for s in "()[]{}#@/—–-·•…→":
        assert s not in t, (s, t)
    assert "9 de la mañana, 9 y media de la mañana." in t


def test_palabras_con_am_no_son_horas():
    assert h("Tengo 5 amigos") == "Tengo 5 amigos"


def test_frases_no_corta_a_media_frase():
    t = h("Horarios libres de Reunión:\nlunes 8 de diciembre: 9:00 am, 9:30 am, 10:00 am, 10:30 am, 11:00 am.\n"
          "martes 9 de diciembre: 4:00 pm, 4:30 pm. ¿Cuál te late?")
    partes = frases(t)
    assert " ".join(partes) == t
    assert all(p.endswith((".", "?", "!")) for p in partes)


def test_frases_primera_corta_y_resto_agrupado():
    t = "Uno. " * 3 + "Esta es una frase un poco más larga para llenar el trozo. " * 8
    partes = frases(t.strip(), primera=40, resto=200)
    assert len(partes[0]) <= 40 and all(len(p) <= 200 for p in partes)
    assert " ".join(partes) == t.strip()


def test_frase_sola_muy_larga_se_corta_en_coma():
    t = ", ".join(["9 y media de la mañana"] * 30) + "."
    partes = frases(t, primera=100, resto=100)
    assert all(len(p) <= 100 for p in partes) and len(partes) > 1


def test_primer_trozo_no_parte_una_frase_normal():
    from schedflow.voice.tts import clean_for_speech
    t = clean_for_speech("Horarios libres de Reunión:\nlunes 8 de diciembre: 9:00 am, 9:30 am, 10:00 am, 4:00 pm\n"
          "martes 9 de diciembre: 11:00 am, 12:30 pm")
    partes = frases(t, primera=90, resto=220)
    assert all(p.endswith((".", "?", "!")) for p in partes) and " ".join(partes) == t
