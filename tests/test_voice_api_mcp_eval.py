import asyncio
import json
import math
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from schedflow.api import create_api
from schedflow.automata.intent import IntentClassifier
from schedflow.bootstrap import build_app
from schedflow.eval.dataset import LABELS, evaluate, evaluate_pipeline, export_finetune_jsonl, generate
from schedflow.eval.holdout import HOLDOUT
from schedflow.llm.backends import FakeBackend
from schedflow.llm.extractor import LLMExtractor
from schedflow.mcp_server import build_tools, make_server
from schedflow.services.clock import FixedClock
from schedflow.voice.loop import VoiceSession
from schedflow.voice.stt import EndpointDetector, normalize_spoken, normalize_spoken_email
from schedflow.voice.tts import clean_for_speech

CFG = str(Path(__file__).resolve().parent.parent / "config" / "negocio.ejemplo.json")
NOW = datetime(2026, 10, 14, 10, 0)


def mk():
    return build_app(negocio=CFG, clock=FixedClock(NOW))


# ------------------------------------------------------------------ voz
def tone(n, amp):  # frame de n muestras con amplitud (RMS≈amp)
    return [amp * math.sin(i / 3) * math.sqrt(2) for i in range(n)]


def test_endpoint_detector_detects_end_of_utterance():
    d = EndpointDetector(frame_ms=30, silence_s=0.6, min_speech_s=0.3)
    for _ in range(10):
        assert d.feed(tone(480, 0.0)) == "ESPERANDO"
    for _ in range(15):
        d.feed(tone(480, 0.1))
    assert d.state == "HABLANDO"
    states = [d.feed(tone(480, 0.0)) for _ in range(30)]
    assert states[-1] == "LISTO" and d.heard_speech


def test_endpoint_detector_gives_up_if_nobody_speaks_and_caps_long_speech():
    d = EndpointDetector(wait_s=1.0)
    for _ in range(40):
        d.feed(tone(480, 0.0))
    assert d.state == "LISTO" and not d.heard_speech
    d = EndpointDetector(max_s=1.0)
    for _ in range(60):
        d.feed(tone(480, 0.1))
    assert d.state == "LISTO"


@pytest.mark.parametrize("heard,expected", [
    ("mi correo es ana arroba correo punto com", "mi correo es ana@correo.com"),
    ("ana punto lopez arroba gmail punto com", "ana.lopez@gmail.com"),
    ("mi teléfono es cinco cinco uno dos tres cuatro cinco seis siete ocho", "mi teléfono es 5512345678"),
    ("a las cinco", "a las cinco"),
    ("dos cortes", "dos cortes"),
])
def test_normalize_spoken(heard, expected):
    assert normalize_spoken(heard) == expected


def test_clean_for_speech():
    t = clean_for_speech("✅ Listo: Corte ($150).\nCita #3 (sí/no)")
    assert "✅" not in t and "150 pesos" in t and "número 3" in t and "\n" not in t


def test_clean_for_speech_reads_hours_naturally():
    assert "11 de la mañana" in clean_for_speech("el viernes a las 11:00 am.")
    assert "12 y media del mediodía" in clean_for_speech("a las 12:30 pm")
    assert "7 y cuarto de la noche" in clean_for_speech("7:15 pm, ¿confirmas?")
    assert "9:00" not in clean_for_speech("de 9:00 a 14:00")


class FakeSTT:
    def __init__(self, lines): self.lines = list(lines)
    def transcribe(self, audio): return self.lines.pop(0)


class FakeTTS:
    def __init__(self): self.said = []
    def speak(self, t): self.said.append(t)


def test_voice_turn_end_to_end_with_dictated_email():
    app = mk()
    vs = VoiceSession(app.agent, FakeSTT([]), FakeTTS())
    r, done = vs.turn_text("quiero un corte mañana a las cinco de la tarde")
    assert "correo" in r and not done
    r, _ = vs.turn_text("ana arroba correo punto com")
    assert "nombre" in r.lower()
    vs.turn_text("Ana López")
    r, _ = vs.turn_text("sí")
    assert "✅" in r and app.db.one("SELECT COUNT(*) n FROM citas")["n"] == 1
    assert vs.turn_text("adiós")[1] is True
    assert vs.turn_text("   ")[0].startswith("No te escuché")


# ------------------------------------------------------------------ API
def test_api_chat_admin_and_security():
    app = mk()
    c = TestClient(create_api(app, admin_key="clave-secreta", rate_per_min=5))
    assert c.get("/").status_code == 200 and c.get("/admin").status_code == 200
    r = c.post("/api/chat", json={"session_id": "s1", "message": "hola"})
    assert r.status_code == 200 and "asistente de agenda" in r.json()["texto"] and "trace" not in r.json()
    assert c.post("/api/chat", json={"session_id": "../etc", "message": "hola"}).status_code == 422
    assert c.get("/api/admin/citas").status_code == 401
    assert c.get("/api/admin/citas", headers={"X-Admin-Key": "mala"}).status_code == 401
    assert c.get("/api/admin/citas", headers={"X-Admin-Key": "clave-secreta"}).status_code == 200
    for _ in range(6):
        last = c.post("/api/chat", json={"session_id": "spam", "message": "hola"})
    assert last.status_code == 429


def test_admin_disabled_without_key():
    c = TestClient(create_api(mk(), admin_key=""))
    assert c.get("/api/admin/citas", headers={"X-Admin-Key": ""}).status_code == 403


def test_api_full_booking_and_admin_batch():
    app = mk()
    c = TestClient(create_api(app, admin_key="k"))
    say = lambda m: c.post("/api/chat", json={"session_id": "w", "message": m}).json()
    say("corte mañana a las 5 pm, soy Ana Ruiz, a@x.com")
    assert "✅" in say("sí")["texto"]
    citas = c.get("/api/admin/citas", headers={"X-Admin-Key": "k"}).json()
    assert citas[0]["cliente"] == "Ana Ruiz"
    ana = app.db.one("SELECT id FROM recursos WHERE nombre='Ana'")["id"]
    r = c.post("/api/admin/lote", headers={"X-Admin-Key": "k"}, json={"recurso_id": ana, "fecha": "2026-10-15"})
    assert r.status_code == 200 and r.json()["ok"]
    assert c.get("/api/admin/auditoria", headers={"X-Admin-Key": "k"}).json()[0]["permitido"] == 1


def test_api_analizar_shows_keywords_and_states():
    c = TestClient(create_api(mk(), admin_key="k"))
    j = c.get("/api/analizar", params={"texto": "quiero cancelar mi cita el viernes a las 5 pm"}).json()
    assert j["intencion"]["intent"] == "CANCELAR" and "CANCELAR" in j["palabras_clave"]
    assert j["estados_afd"][0]["etiquetas_nuevas"] == ["CANCELAR"]
    assert j["fechas"][0]["iso"] == "2026-10-16" and j["horas"][0]["hora"] == "17:00"


# ------------------------------------------------------------------ MCP
def test_mcp_exposes_reads_and_chat_but_no_writes():
    app = mk()
    tools = build_tools(app)
    assert set(tools) == {"listar_servicios", "consultar_disponibilidad", "buscar_horarios", "listar_citas",
                          "listar_tareas", "obtener_hora", "analizar_texto", "chat"}
    assert not {"crear_cita", "cancelar_cita", "reprogramar_cita"} & set(tools)
    registered = {t.name for t in asyncio.run(make_server(app).list_tools())}
    assert registered == set(tools)
    assert tools["listar_servicios"]()["servicios"][0]["nombre"] == "Corte"
    assert tools["consultar_disponibilidad"](1, "2026-10-15")["horarios"]
    r = tools["chat"]("x", "corte mañana a las 5 pm, soy Ana Ruiz, a@x.com")
    assert r["estado"] == "CONFIRMACION" and app.db.one("SELECT COUNT(*) n FROM citas")["n"] == 0
    assert "✅" in tools["chat"]("x", "sí")["texto"]
    assert tools["listar_citas"](correo="a@x.com")["citas"][0]["servicio"] == "Corte"


def test_mcp_read_tool_validates_arguments():
    r = build_tools(mk())["consultar_disponibilidad"](1, "no-es-fecha")
    assert r["ok"] is False and r["error"] == "argumento_invalido"


# ------------------------------------------------------------------ dataset y evaluación
def test_generated_dataset_is_balanced_and_deterministic():
    d1, d2 = generate(240), generate(240)
    assert d1 == d2 and {l for _, l in d1} == set(LABELS)
    assert all(t.strip() and "<" not in t for t, _ in d1)


def test_afd_on_synthetic_dataset_covers_its_own_vocabulary():
    rep = evaluate(IntentClassifier(), generate(600))
    assert rep["exactitud"] >= 0.97       # OJO: dataset de la misma "familia" que el vocabulario (cobertura, no generalización)


def test_holdout_is_honest_and_llm_pipeline_improves_it():
    clf = IntentClassifier()
    base = evaluate(clf, HOLDOUT)["exactitud"]
    gold = dict(HOLDOUT)
    oracle = LLMExtractor(FakeBackend(lambda p: (gold[p.rsplit("Mensaje: «", 1)[1].rsplit("» →", 1)[0]], 0.95)))
    rep = evaluate_pipeline(clf, oracle, HOLDOUT)
    assert abs(rep["exactitud_afd"] - base) < 0.01
    assert rep["exactitud_afd_llm"] > base + 0.2
    assert evaluate_pipeline(clf, None, HOLDOUT)["exactitud_afd_llm"] <= rep["exactitud_afd_llm"]


def test_export_finetune_jsonl(tmp_path):
    p = tmp_path / "ft.jsonl"
    export_finetune_jsonl(generate(30), str(p))
    rows = [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 30 and rows[0]["messages"][2]["role"] == "assistant"
    assert json.loads(rows[0]["messages"][2]["content"])["intent"] in LABELS


# ------------------------------------------------------------------ CLI
def test_cli_analizar_and_automatas(capsys, monkeypatch, tmp_path):
    from schedflow import cli
    monkeypatch.setenv("SCHEDFLOW_DB", str(tmp_path / "t.db"))
    assert cli.main(["analizar", "cancela mi cita mañana"]) == 0
    assert '"CANCELAR"' in capsys.readouterr().out
    assert cli.main(["automatas"]) == 0
    out = capsys.readouterr().out
    assert "stateDiagram-v2" in out and "FSM «agendar»" in out
    assert cli.main(["evaluar", "--holdout"]) == 0


@pytest.mark.parametrize("heard, email", [
    # frases reales que transcribió Whisper en la primera prueba de voz
    ("Ramírez Ramírez Casiel, arroba gmail.com", "ramirezramirezcasiel@gmail.com"),
    ("Ramírez, Ramírez, hacien, arrobajimein.com", "ramirezramirezhacien@gmail.com"),
    ("Ramírez, Ramírez Hacienda, robajimil.com", "ramirezramirezhacienda@gmail.com"),
    # deletreo: así se corrigen nombres que Whisper no conoce
    ("Ramírez Ramírez, hache a zeta i e ele, arroba gmail punto com", "ramirezramirezhaziel@gmail.com"),
    ("mi correo es ana punto lopez arroba hotmail punto com", "ana.lopez@hotmail.com"),
    ("juan guion bajo perez arroba yimeil", "juan_perez@gmail.com"),
    ("ana arroba itesi punto edu punto mx", "ana@itesi.edu.mx"),
])
def test_normalize_spoken_email(heard, email):
    assert normalize_spoken_email(heard) == email


def test_voice_session_uses_email_mode_only_when_asked():
    app = mk()
    vs = VoiceSession(app.agent, None, None)
    vs.turn_text("quiero un corte el viernes a las 11 de la mañana")
    assert vs.estado == "PEDIR_CORREO"
    reply, _ = vs.turn_text("Ramírez, Ramírez, Gaciel, Arroba.")   # sin dominio → inválido → pide escribirlo
    assert vs.estado == "PEDIR_CORREO" and "Escríbelo abajo" in reply
    reply, _ = vs.turn_text("Ramírez Ramírez, hache a zeta i e ele, arroba jimeil punto com")
    assert vs._last_email == "ramirezramirezhaziel@gmail.com" and vs.estado == "PEDIR_NOMBRE"
    assert "Escríbelo abajo" not in reply
    vs.turn_text("Haziel Ramírez")                                  # el nombre ya no se trata como correo
    assert vs._last_email is None
