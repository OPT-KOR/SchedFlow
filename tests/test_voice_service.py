import io
import wave
from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient

from schedflow.api import create_api
from schedflow.voice.service import VoiceService, float_to_wav, is_echo, wav_to_float
from test_voice_api_mcp_eval import mk


class ScriptSTT:
    """Devuelve las frases en orden, como si Whisper las hubiera oído."""
    def __init__(self, *lines): self.lines = list(lines)
    def transcribe(self, audio, extra_prompt=""): return self.lines.pop(0)


def svc(*lines):
    app = mk()
    return app, VoiceService(app.agent, "Jarvis", ScriptSTT(*lines), Path("voices"))


def test_idle_requires_name_then_conversation_does_not():
    _, s = svc()
    assert s.handle_heard("v1", "quiero un corte mañana a las 11", "despertar")["ignorado"]   # sin nombre: ruido
    r = s.handle_heard("v1", "Carbis, quiero un corte mañana a las 11 de la mañana", "despertar")
    assert r["activado"] and r["estado"] == "PEDIR_CORREO"
    # flujo abierto: aunque el cliente diga «despertar», se responde sin nombre
    r = s.handle_heard("v1", "Ramírez, hache a zeta i e ele, arroba gmail punto com", "despertar")
    assert r["modo"] == "conversacion" and r["correo"] == "ramirezhaziel@gmail.com" and r["estado"] == "PEDIR_NOMBRE"


def test_name_alone_acknowledges():
    _, s = svc()
    r = s.handle_heard("v2", "Jarvis.", "despertar")
    assert r["activado"] and r["respuesta"] == "¿Sí? Dime."


def test_interruption_needs_name_and_ignores_echo():
    _, s = svc()
    speaking = "Tengo libre el jueves 15 de octubre: 9 de la mañana, 10 y cuarto de la mañana."
    r = s.handle_heard("v3", "tengo libre el jueves 15 de octubre", "interrupcion", speaking)
    assert r["ignorado"] and r["motivo"] == "eco"
    r = s.handle_heard("v3", "no, espera", "interrupcion", speaking)
    assert r["ignorado"] and r["motivo"] == "sin_nombre"
    r = s.handle_heard("v3", "Jarvis, mejor cancela mi cita", "interrupcion", speaking)
    assert r["activado"] and not r["ignorado"] and r["respuesta"]


def test_is_echo():
    assert is_echo("a nombre de Ana López", "Voy a agendar Corte a nombre de Ana López. ¿Confirmas?")
    assert not is_echo("cancela mi cita", "Voy a agendar Corte a nombre de Ana López.")


def test_wav_roundtrip():
    a = (np.sin(np.linspace(0, 100, 22050)) * 10000).astype(np.int16)
    f = wav_to_float(float_to_wav(a, 22050))      # se re-muestrea a 16 kHz
    assert abs(len(f) - 16000) <= 1 and f.dtype == np.float32


def test_voice_api_endpoints():
    app, s = svc("Jarvis, ¿qué servicios tienen?")
    c = TestClient(create_api(app, voice=s))
    assert c.get("/api/voz/config").json()["asistente"] == "Jarvis"
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(b"\0\0" * 1600)
    r = c.post("/api/voz/escuchar?session_id=api-1&modo=despertar", content=buf.getvalue()).json()
    assert r["activado"] and r["respuesta"]
    assert c.post("/api/voz/escuchar?session_id=../x", content=buf.getvalue()).status_code == 422
    assert c.post("/api/voz/descargar", json={"voz": "../../etc"}).status_code == 422


def test_voice_api_disabled_without_service():
    app = mk()
    c = TestClient(create_api(app))
    assert c.get("/api/voz/config").json() == {"disponible": False}
    assert c.post("/api/voz/hablar", json={"texto": "hola"}).status_code == 503


def test_voces_kokoro_aparecen_primero_si_esta_el_modelo(tmp_path, monkeypatch):
    import importlib.util
    (tmp_path / "es_MX-claude-high.onnx").write_bytes(b"")
    (tmp_path / "es_MX-claude-high.onnx.json").write_text("{}")
    svc = VoiceService(None, "Jarvis", None, tmp_path)
    assert svc.installed_voices() == ["es_MX-claude-high"]          # sin modelo de Kokoro: sólo Piper
    (tmp_path / "kokoro").mkdir()
    (tmp_path / "kokoro" / "kokoro-v1.0.onnx").write_bytes(b"")
    (tmp_path / "kokoro" / "voices-v1.0.bin").write_bytes(b"")
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: object())
    assert svc.installed_voices() == ["kokoro-em_alex", "kokoro-ef_dora", "kokoro-em_santa", "es_MX-claude-high"]


def test_pide_escribir_el_correo_y_lo_escrito_avanza_la_voz():
    app, s = svc()
    r = s.handle_heard("v9", "Jarvis, quiero un corte mañana a las 11 de la mañana", "despertar")
    assert r["estado"] == "PEDIR_CORREO" and "Escríbelo abajo" in r["respuesta"]
    api = TestClient(create_api(app, voice=s))
    d = api.post("/api/chat", json={"session_id": "v9", "message": "ana.lopez@gmail.com"}).json()
    assert d["estado"] == "PEDIR_NOMBRE"
    r = s.handle_heard("v9", "Ana López", "conversacion")   # el nombre ya no se trata como correo
    assert r["correo"] is None and "Escríbelo abajo" not in r["respuesta"]


def test_animacion_solo_cuando_la_accion_se_ejecuto():
    from schedflow.agent import animacion_de
    ok = lambda h, **kw: {"herramienta": h, "ok": True, **kw}    # noqa: E731
    assert animacion_de({"herramientas": [ok("consultar_disponibilidad"), ok("crear_cita")]}) == "agendar"
    assert animacion_de({"herramientas": [{"herramienta": "crear_cita", "ok": False}]}) is None
    assert animacion_de({"herramientas": [ok("eliminar_tarea")]}) == "tirar"
    assert animacion_de({"herramientas": [ok("actualizar_estado_tarea", estado="IN_PROGRESS")]}) is None
    assert animacion_de({"herramientas": [ok("actualizar_estado_tarea", estado="DONE")]}) == "palomear"
    assert animacion_de({}) is None


def test_chat_devuelve_la_animacion_al_confirmar():
    app = mk()
    api = TestClient(create_api(app))
    say = lambda m: api.post("/api/chat", json={"session_id": "an1", "message": m}).json()   # noqa: E731
    assert say("anota pagar la luz el viernes")["animacion"] == "anotar"
    assert say("borra la tarea 1")["animacion"] is None              # todavía sólo pregunta
    assert say("sí")["animacion"] == "tirar"


def test_titulo_de_tarea_sin_para_colgando():
    app = mk()
    r = app.agent.handle("tt1", "anota pagar la luz para el viernes")
    assert "«pagar la luz»" in r.text


def test_esperando_correo_un_no_cancela_y_no_se_pega_como_correo():
    _, s = svc()
    r = s.handle_heard("v10", "Jarvis, quiero un corte mañana a las 11 de la mañana", "despertar")
    assert r["estado"] == "PEDIR_CORREO"
    r = s.handle_heard("v10", "No, mejor déjalo así.", "conversacion")
    assert r["correo"] is None and r["estado"] == "INICIO" and "correo" not in r["respuesta"].lower()
