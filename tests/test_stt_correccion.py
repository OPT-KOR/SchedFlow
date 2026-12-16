"""Corrección de lo que Whisper confunde (casos tomados de pruebas reales del modelo «small»)."""
import pytest

from schedflow.voice.stt import WhisperSTT, corregir_transcripcion as corregir


@pytest.mark.parametrize("oido, esperado", [
    ("Dora, la tarea de comprar leche.", "Borra la tarea de comprar leche."),
    ("Bora, la tarea de comprar leche.", "Borra la tarea de comprar leche."),
    ("Ves programa mi cita para el martes a las once.", "Reprograma mi cita para el martes a las once."),
    ("Ve el programa a mi cita para el martes", "Reprograma mi cita para el martes"),
    ("Te peja mi agenda de mañana.", "Despeja mi agenda de mañana."),
    ("Tendame una reunión", "Agéndame una reunión"),
    ("No apagar la luz para el viernes.", "Anota pagar la luz para el viernes."),
    ("Que temo pendiente para hoy.", "Qué tengo pendiente para hoy."),
    ("Sí, confírenlo.", "Sí, confírmalo."),
    ("Jarvis, bora la tarea dos", "Jarvis, borra la tarea dos"),
])
def test_corrige_verbos_mal_oidos(oido, esperado):
    assert corregir(oido) == esperado


@pytest.mark.parametrize("frase", ["No, mejor déjalo así", "El programa de radio", "Agéndame una cita.",
                                   "anota comprar pan para el viernes"])
def test_no_toca_frases_correctas(frase):
    assert corregir(frase, WhisperSTT.PROMPT) == frase


@pytest.mark.parametrize("ruido", ["¡Suscríbete!", "¿Cuáles son las cuáles son?", "Gracias por ver",
                                   "Cancela, reprograma, borra la tarea, anota, despeja mi agenda"])
def test_descarta_alucinaciones_y_eco_de_la_pista(ruido):
    assert corregir(ruido, WhisperSTT.PROMPT) == ""


def test_bucle_repetido_es_alucinacion_pero_un_no_repetido_no():
    assert corregir("¿Cuáles son mis tareas? ¿Cuáles son mis tareas?") == ""
    assert corregir("Gracias por ver el video.") == ""
    assert corregir("No, no, no.") == "No, no, no."
    assert corregir("Géndame una reunión") == "Agéndame una reunión"


@pytest.mark.parametrize("oido", ["See ya.", "See you.", "Sí.", "si", "Yes.", "Sir.", "Fy."])
def test_si_suelto_en_ingles_es_si(oido):
    assert corregir(oido) == "Sí."


def test_boda_y_ponen_al_inicio():
    assert corregir("Jarvis, boda la tarea de comprar pan.") == "Jarvis, borra la tarea de comprar pan."
    assert corregir("Jarvis, ponen en la lista de espera") == "Jarvis, ponme en la lista de espera"
    assert corregir("La boda de mi hermana") == "La boda de mi hermana"
