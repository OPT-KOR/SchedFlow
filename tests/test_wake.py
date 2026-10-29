import pytest

from schedflow.voice.wake import WakeWord

W = WakeWord("Jarvis")


@pytest.mark.parametrize("heard, rest", [
    # transcripciones reales de Whisper (sin y con sesgo de prompt)
    ("Jarvis, agenda un corte para mañana.", "agenda un corte para mañana."),
    ("Carbis, agenda un corte para mañana.", "agenda un corte para mañana."),
    ("Carvis, agenda un corte para mañana.", "agenda un corte para mañana."),
    ("Oye, hardis, cancela mi cita.", "cancela mi cita."),
    ("Oye Jarvis. Cancela mi cita.", "Cancela mi cita."),
    ("Garvis ¿qué horarios hay el viernes?", "¿qué horarios hay el viernes?"),
    ("Jarvis", ""),
])
def test_wake_detected(heard, rest):
    r = W.detect(heard)
    assert r.found and r.rest == rest


@pytest.mark.parametrize("heard", [
    "agenda un corte para mañana",
    "quiero ir al jardín el viernes",          # jardín ≈ jarrin: distancia 2 → no
    "Carlos quiere cancelar",
    "mañana a las cinco con Jarvis",           # el nombre al final no activa
    "",
])
def test_wake_not_detected(heard):
    assert not W.detect(heard).found


def test_other_names_are_configurable():
    assert WakeWord("Nova").detect("Nova, agenda un corte").found
    assert not WakeWord("Nova").detect("no va a poder").found
