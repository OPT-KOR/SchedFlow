"""Computadora del dueño (abrir / buscar / música, lista blanca) y visión local (YOLOv10n)."""
from pathlib import Path

import numpy as np
import pytest

from schedflow.integrations.desktop import Desktop, lookup
from schedflow.vision import Detector, describe
from test_conversacion import talk
from test_voice_api_mcp_eval import mk

OWNER = "app-dueno"
MODEL = Path(__file__).resolve().parents[1] / "models" / "yolov10n" / "onnx" / "model.onnx"


def opened(app):
    return app.runner.desktop.opened


def test_open_whitelisted_sites_and_apps():
    app = mk()
    assert talk(app, "abre YouTube", sid=OWNER).text == "Listo, abrí YouTube."
    assert talk(app, "Jarvis, ábreme la pestaña de Gmail por favor", sid=OWNER).text == "Listo, abrí Gmail."
    assert talk(app, "abre la calculadora", sid=OWNER).text == "Listo, abrí la calculadora."
    assert opened(app) == ["https://www.youtube.com", "https://mail.google.com", "calc.exe"]


def test_unknown_target_is_never_opened():
    app = mk()
    r = talk(app, "abre la página del banco", sid=OWNER)
    assert "No tengo «la pagina del banco»" in r.text and opened(app) == []
    assert lookup("cmd /c del *") is None and lookup("powershell") is None


def test_search_and_music():
    app = mk()
    assert "busqué «recetas de pozole» en Google" in talk(app, "busca recetas de pozole en google", sid=OWNER).text
    app.runner.desktop.spotify_app = True
    r = talk(app, "pon Bad Bunny en Spotify", sid=OWNER)
    assert r.text.startswith("Abrí Spotify con «bad bunny»")
    talk(app, "ponme música de Luis Miguel", sid=OWNER)
    talk(app, "reproduce lofi en youtube", sid=OWNER)
    assert opened(app) == ["https://www.google.com/search?q=recetas+de+pozole", "spotify:search:bad%20bunny",
                           "spotify:search:luis%20miguel", "https://www.youtube.com/results?search_query=lofi"]


def test_spotify_web_fallback():
    d = Desktop(spotify_app=False)
    d.reproducir("bad bunny")
    assert d.opened == ["https://open.spotify.com/search/bad%20bunny"]


def test_pc_commands_do_not_steal_agenda_phrases():
    app = mk()
    assert talk(app, "abre mi agenda", sid=OWNER).intent == "CONSULTAR_CITAS"
    assert talk(app, "qué me toca hoy", sid=OWNER).intent != "ABRIR"
    r = talk(app, "pon una cita el viernes a las 10 de la mañana", sid=OWNER)
    assert r.flujo == "agendar"
    assert opened(app) == []


def test_only_the_owner_can_use_the_computer():
    app = mk()
    r = talk(app, "abre YouTube", sid="web-cliente")
    assert "sólo funciona en la app de escritorio" in r.text and opened(app) == []


def test_what_do_you_see_asks_the_page_for_the_camera():
    app = mk()
    r = talk(app, "Jarvis, ¿qué ves?", sid=OWNER)
    assert r.accion == "ver" and r.text == "Déjame ver…"
    r = talk(app, "quiero un corte el jueves a las 10 de la mañana", "¿me ves?", sid=OWNER)
    assert r.accion == "ver" and r.flujo == "agendar"                 # no tira lo que estaba haciendo


def test_describe_in_spanish():
    assert describe([]).startswith("No reconozco nada")
    assert describe([{"clase": 0}]) == "Veo a una persona. Supongo que eres tú. ¡Hola!"
    t = describe([{"clase": 0}, {"clase": 67}, {"clase": 41}, {"clase": 41}])
    assert t.startswith("Veo a una persona, dos tazas y un celular.") and "foto" in t


@pytest.mark.skipif(not MODEL.exists(), reason="sin models/yolov10n")
def test_detector_runs_on_cpu_and_api_validates_size():
    det = Detector(MODEL)
    assert det.detect(np.full((640, 640, 3), 114, np.uint8)) == []        # imagen gris: nada
    with pytest.raises(ValueError):
        det.detect(b"\x00" * 100)
    from fastapi.testclient import TestClient
    from schedflow.api import create_api
    c = TestClient(create_api(mk(), voice=False))
    r = c.post("/api/vision", content=bytes(640 * 640 * 3))
    assert r.status_code == 200 and r.json()["texto"].startswith("No reconozco")
    assert c.post("/api/vision", content=b"123").status_code == 422
