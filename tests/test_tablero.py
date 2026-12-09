"""Tablero en vivo (sustituto sin internet de Google Calendar + Notion)."""
from fastapi.testclient import TestClient

from schedflow.api import create_api
from test_voice_api_mcp_eval import mk


def test_tablero_da_citas_de_la_semana_y_tareas():
    app = mk()
    app.tasks.crear("preparar diapositivas")
    c = TestClient(create_api(app, voice=False))
    d = c.get("/api/tablero").json()
    assert d["desde"] == "2026-10-12" and d["dias"] == 7          # lunes de la semana del reloj fijo (mié 14)
    assert [t["titulo"] for t in d["tareas"]] == ["preparar diapositivas"]
    assert d["horario"]["0"] and "6" not in d["horario"]           # domingo cerrado
    assert c.get("/api/tablero?dias=56").status_code == 200
    assert c.get("/tablero/calendario").status_code == 200 and c.get("/tablero").status_code == 200


def test_tablero_solo_desde_esta_computadora():
    c = TestClient(create_api(mk(), voice=False), client=("192.168.1.50", 5000))
    assert c.get("/api/tablero").status_code == 403


def test_tablero_rechaza_host_ajeno_dns_rebinding():
    c = TestClient(create_api(mk(), voice=False))
    assert c.get("/api/tablero", headers={"host": "atacante.example:8000"}).status_code == 403
    assert c.get("/api/tablero", headers={"host": "127.0.0.1:8000"}).status_code == 200


def test_sesion_del_dueno_solo_desde_esta_computadora():
    fuera = TestClient(create_api(mk(), voice=False), client=("192.168.1.50", 5000))
    for sid in ("app-x", "voz", "cli-1"):
        assert fuera.post("/api/chat", json={"session_id": sid, "message": "qué tengo hoy"}).status_code == 403
    assert fuera.post("/api/chat", json={"session_id": "web-1", "message": "hola"}).status_code == 200
    local = TestClient(create_api(mk(), voice=False))
    assert local.post("/api/chat", json={"session_id": "app-x", "message": "hola"}).status_code == 200


def test_sesion_del_dueno_en_mayusculas_tampoco_desde_fuera():
    app = mk()
    fuera = TestClient(create_api(app, voice=False), client=("192.168.1.50", 5000))
    assert fuera.post("/api/chat", json={"session_id": "APP-x", "message": "hola"}).status_code == 403
    st = app.agent._load("APP-plantada")                 # aunque existiera, no se hereda su contacto
    st["mem"].update(correo="falso@ejemplo.com")
    app.agent._save(st)
    assert app.agent._contacto_dueno("app-nueva") == {}
