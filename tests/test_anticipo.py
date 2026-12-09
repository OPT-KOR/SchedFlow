"""La animación arranca en cuanto el usuario confirma (antes de que la acción termine), sin ejecutar nada de más."""
import json
from pathlib import Path

from fastapi.testclient import TestClient

from schedflow.api import create_api
from schedflow.voice.service import VoiceService
from test_voice_api_mcp_eval import mk
from test_voice_service import ScriptSTT


def talk(app, *msgs, sid="a1"):
    r = None
    for m in msgs:
        r = app.agent.handle(sid, m)
    return r


def test_anticipa_la_escena_solo_al_confirmar_y_sin_ejecutar():
    app = mk()
    app.tasks.crear("comprar tinte")
    assert talk(app, "borra la tarea 1").estado == "CONFIRMACION"
    assert app.agent.anticipar("a1", "sí") == "tirar"
    assert app.agent.anticipar("a1", "no") is None
    assert app.agent.anticipar("a1", "qué hora es") is None
    assert len(app.tasks.listar(True)) == 1                      # anticipar no borró nada
    assert talk(app, "sí").estado == "INICIO" and not app.tasks.listar(True)
    assert app.agent.anticipar("a1", "sí") is None               # ya no hay nada pendiente


def test_si_pero_con_otro_dato_no_se_anticipa():
    app = mk()
    r = talk(app, "quiero un corte con Ana el jueves a las 10 de la mañana", "ana@gmail.com", "Ana López")
    assert r.estado == "CONFIRMACION"
    assert app.agent.anticipar("a1", "sí, confirmo") == "agendar"
    assert app.agent.anticipar("a1", "sí, pero a las 12") is None   # vuelve a pedir confirmación


def test_chat_en_dos_tiempos():
    app = mk()
    app.tasks.crear("comprar tinte")
    c = TestClient(create_api(app, voice=False))
    c.post("/api/chat", json={"session_id": "web-1", "message": "borra la tarea 1"})
    r = c.post("/api/chat?stream=1", json={"session_id": "web-1", "message": "sí"})
    assert "ndjson" in r.headers["content-type"]
    lineas = [json.loads(x) for x in r.text.strip().split("\n")]
    assert lineas[0] == {"anticipo": "tirar"} and lineas[-1]["animacion"] == "tirar"
    r = c.post("/api/chat?stream=1", json={"session_id": "web-1", "message": "hola"})
    assert len(r.text.strip().split("\n")) == 1                  # sin confirmación: sólo el resultado
    assert "texto" in c.post("/api/chat", json={"session_id": "web-1", "message": "hola"}).json()   # sin stream: igual que antes


def test_voz_anticipa_con_las_mismas_reglas_del_nombre():
    app = mk()
    app.tasks.crear("comprar tinte")
    s = VoiceService(app.agent, "Jarvis", ScriptSTT(), Path("voices"))
    s.handle_heard("v1", "Jarvis, borra la tarea 1", "despertar")
    assert s.anticipar("v1", "Sí.", "conversacion") == "tirar"
    assert s.anticipar("v1", "Sí.", "interrupcion") is None       # hablando y sin el nombre: se ignora
    assert app.tasks.listar(True)


def test_error_en_dos_tiempos_no_filtra_detalles():
    app = mk()
    c = TestClient(create_api(app, voice=False))
    def boom(*a, **k):
        raise RuntimeError("C:/ruta/secreta token=abc")
    app.agent.handle = boom
    r = c.post("/api/chat?stream=1", json={"session_id": "web-1", "message": "hola"})
    err = json.loads(r.text.strip().split("\n")[-1])["error"]
    assert "secreta" not in err and "token" not in err
