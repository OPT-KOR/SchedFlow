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
