"""Integraciones externas probadas con dobles (en este entorno no hay red hacia Google/Notion/Ollama)."""
import json
from datetime import date, datetime
from pathlib import Path

import pytest

from schedflow.bootstrap import build_app
from schedflow.integrations.calendar import CalendarError, GoogleCalendar
from schedflow.integrations.notion import NotionError, NotionTasks
from schedflow.llm.backends import FakeBackend, OllamaBackend
from schedflow.services.clock import FixedClock

CFG = str(Path(__file__).resolve().parent.parent / "config" / "negocio.ejemplo.json")
NOW = datetime(2026, 10, 14, 10, 0)


# ------------------------------------------------------------------ Google Calendar (servicio simulado)
class _Exec:
    def __init__(self, fn): self.fn = fn
    def execute(self): return self.fn()


class FakeGoogleService:
    """Imita la forma de googleapiclient: service.events().list/insert/patch/delete(...).execute()"""

    def __init__(self, items=None, fail=False):
        self.items, self.fail, self.calls, self.store = items or [], fail, [], {}

    def events(self): return self

    def _maybe_fail(self):
        if self.fail:
            raise ConnectionError("boom")

    def list(self, **kw):
        self.calls.append(("list", kw))
        def run():
            self._maybe_fail()
            return {"items": self.items}
        return _Exec(run)

    def insert(self, calendarId, body):
        self.calls.append(("insert", calendarId, body))
        def run():
            self._maybe_fail()
            eid = f"evt{len(self.store) + 1}"
            self.store[eid] = body
            return {"id": eid}
        return _Exec(run)

    def patch(self, calendarId, eventId, body):
        self.calls.append(("patch", calendarId, eventId, body))
        def run():
            self._maybe_fail()
            self.store[eventId] = body
            return {}
        return _Exec(run)

    def delete(self, calendarId, eventId):
        self.calls.append(("delete", calendarId, eventId))
        def run():
            self._maybe_fail()
            self.store.pop(eventId, None)
        return _Exec(run)


def google_app(svc):
    cal = GoogleCalendar(service=svc)
    return build_app(negocio=CFG, calendar=cal, clock=FixedClock(NOW))


def test_google_create_patch_delete_roundtrip():
    svc = FakeGoogleService()
    app = google_app(svc)
    app.agent.handle("g", "corte mañana a las 5 pm, soy Gus Ro, g@x.com")
    app.agent.handle("g", "sí")
    row = app.db.one("SELECT * FROM citas")
    assert row["calendar_event_id"] == "evt1" and row["sync_estado"] == "ok"
    body = svc.store["evt1"]
    assert body["start"]["dateTime"] == "2026-10-15T17:00:00-06:00" and body["start"]["timeZone"] == "America/Mexico_City"
    assert body["extendedProperties"]["private"]["schedflow_cita_id"] == "1"
    app.agent.handle("g", "cambia mi cita para el viernes a las 11 am"); app.agent.handle("g", "sí")
    assert svc.store["evt1"]["start"]["dateTime"] == "2026-10-16T11:00:00-06:00"
    app.agent.handle("g", "cancela mi cita"); app.agent.handle("g", "sí")
    assert "evt1" not in svc.store and app.db.one("SELECT estado FROM citas")["estado"] == "cancelada"


def test_google_busy_events_block_slots_and_all_day_event():
    items = [
        {"id": "a", "start": {"dateTime": "2026-10-15T17:00:00-06:00"}, "end": {"dateTime": "2026-10-15T18:00:00-06:00"}},
        {"id": "b", "status": "cancelled", "start": {"dateTime": "2026-10-15T10:00:00-06:00"}, "end": {"dateTime": "2026-10-15T11:00:00-06:00"}},
        {"id": "c", "transparency": "transparent", "start": {"dateTime": "2026-10-15T12:00:00-06:00"}, "end": {"dateTime": "2026-10-15T13:00:00-06:00"}},
    ]
    app = google_app(FakeGoogleService(items))
    hs = {s.hora for s in app.availability.free_slots(1, date(2026, 10, 15)).slots}
    assert "17:00" not in hs and "17:30" not in hs and "10:00" in hs and "12:00" in hs
    allday = [{"id": "d", "start": {"date": "2026-10-15"}, "end": {"date": "2026-10-16"}}]
    app = google_app(FakeGoogleService(allday))
    assert app.availability.free_slots(1, date(2026, 10, 15)).slots == []


def test_google_errors_become_calendar_error_and_degrade():
    app = google_app(FakeGoogleService(fail=True))
    r = app.availability.free_slots(1, date(2026, 10, 15))
    assert r.calendar_ok is False and r.slots                       # sigue ofreciendo horarios desde la BD
    app.agent.handle("g", "corte mañana a las 5 pm, soy Gus Ro, g@x.com")
    out = app.agent.handle("g", "sí")
    assert "✅" in out.text and app.db.one("SELECT sync_estado s FROM citas")["s"] == "pendiente_crear"
    with pytest.raises(CalendarError):
        GoogleCalendar(service=FakeGoogleService(fail=True)).busy({"id": 1}, "a", "b")


def test_google_reschedule_ignores_own_event():
    svc = FakeGoogleService()
    app = google_app(svc)
    app.agent.handle("g", "corte mañana a las 5 pm, soy Gus Ro, g@x.com"); app.agent.handle("g", "sí")
    # el evento propio aparece como ocupado en el calendario; mover 15 min más tarde no debe chocar con él
    svc.items = [{"id": "evt1", "start": {"dateTime": "2026-10-15T17:00:00-06:00"}, "end": {"dateTime": "2026-10-15T17:30:00-06:00"}}]
    app.agent.handle("g", "cambia mi cita para mañana a las 5:15 pm"); r = app.agent.handle("g", "sí")
    assert "✅" in r.text


# ------------------------------------------------------------------ Notion
class FakeNotionHTTP:
    def __init__(self, fail=False):
        self.pages, self.fail, self.log = {}, fail, []

    def __call__(self, method, url, headers, payload):
        self.log.append((method, url))
        assert headers["Notion-Version"] == "2022-06-28" and headers["Authorization"].startswith("Bearer ")
        if self.fail:
            return 500, {"message": "down"}
        if method == "POST" and url.endswith("/pages"):
            pid = f"page{len(self.pages) + 1}"
            self.pages[pid] = payload["properties"]
            return 200, {"id": pid}
        if method == "PATCH":
            pid = url.rsplit("/", 1)[1]
            self.pages[pid].update(payload["properties"])
            return 200, {}
        return 404, {"message": "?"}


def test_notion_sync_and_fsm_status():
    http = FakeNotionHTTP()
    app = build_app(negocio=CFG, clock=FixedClock(NOW), notion=NotionTasks("secret", "db1", http))
    r = app.agent.handle("n", "/tarea Comprar guantes @viernes")
    assert "subí a Notion" in r.text
    props = http.pages["page1"]
    assert props["Name"]["title"][0]["text"]["content"] == "Comprar guantes"
    assert props["Vence"]["date"]["start"] == "2026-10-16" and props["Estado"]["select"]["name"] == "TODO"
    app.agent.handle("n", "/estado 1 en progreso")
    assert http.pages["page1"]["Estado"]["select"]["name"] == "IN_PROGRESS"


def test_notion_down_keeps_task_locally_and_retries():
    http = FakeNotionHTTP(fail=True)
    app = build_app(negocio=CFG, clock=FixedClock(NOW), notion=NotionTasks("s", "db", http))
    r = app.agent.handle("n", "/tarea Llamar proveedor")
    assert "✅" in r.text and "Notion" not in r.text
    assert app.db.one("SELECT sync_estado s FROM tareas")["s"] == "pendiente"
    http.fail = False
    assert app.tasks.sync_pending() == 1
    assert app.db.one("SELECT sync_estado s, notion_page_id p FROM tareas") == {"s": "ok", "p": "page1"}


def test_notion_error_raised():
    with pytest.raises(NotionError):
        NotionTasks("s", "d", FakeNotionHTTP(fail=True)).create("x")


# ------------------------------------------------------------------ LLM (backend falso)
def llm_app(mode, intent_fn=None, json_fn=None, up=True):
    b = FakeBackend(intent_fn, json_fn, up)
    return build_app(negocio=CFG, clock=FixedClock(NOW), llm_backend=b, llm_mode=mode), b


def test_llm_rescues_unknown_phrase_with_high_confidence():
    app, b = llm_app("assist", lambda p: ("AGENDAR", 0.93))
    r = app.agent.handle("l", "ocupo un espacio para que me arreglen la greña")
    assert r.flujo == "agendar" and r.trace["arbitro"]["accion"] == "ACEPTAR"


def test_llm_medium_confidence_asks_user_to_confirm_then_proceeds():
    app, _ = llm_app("assist", lambda p: ("CANCELAR", 0.6))
    r = app.agent.handle("l", "ya no me late lo que acordamos")
    assert r.flujo is None and "¿Quieres cancelar una cita?" in r.text
    r = app.agent.handle("l", "sí")
    assert r.flujo == "cancelar"


def test_llm_low_confidence_or_garbage_is_ignored():
    app, _ = llm_app("assist", lambda p: ("AGENDAR", 0.2))
    assert app.agent.handle("l", "blablabla").flujo is None
    app, _ = llm_app("assist", None, lambda u: "no soy json {{{")
    assert app.agent.handle("l", "blablabla").flujo is None


def test_llm_down_falls_back_to_automata_only():
    app, b = llm_app("always", lambda p: ("CANCELAR", 0.99), up=False)
    r = app.agent.handle("l", "quiero agendar una cita")
    assert r.flujo == "agendar" and r.trace["arbitro"]["motivo"].endswith("NO_DISPONIBLE")


def test_llm_cannot_override_clear_afd_without_user_confirmation():
    app, _ = llm_app("always", lambda p: ("CANCELAR", 0.95))
    r = app.agent.handle("l", "quiero agendar una cita")          # AFD: AGENDAR (no ambiguo); LLM discrepa con ALTA
    assert r.flujo is None and "¿Quieres cancelar una cita?" in r.text    # REFORMULAR, jamás ejecuta


def test_llm_assist_mode_not_called_when_afd_knows():
    app, b = llm_app("assist", lambda p: ("CANCELAR", 0.95))
    app.agent.handle("l", "quiero agendar una cita")
    assert b.calls == []


def test_llm_slot_rescue_is_verified():
    js = lambda u: json.dumps({"intent": "AGENDAR", "confianza": 0.9, "servicio": "Barba", "fecha": "2026-10-16",
                               "hora": "11:00", "nombre": "Inventado Total", "titulo": None})
    app, _ = llm_app("always", lambda p: ("AGENDAR", 0.9), js)
    app.agent.handle("l", "quiero agendar una cita")
    slots = json.loads(app.db.one("SELECT slots_json s FROM conversaciones")["s"])["slots"]
    assert slots["servicio"] == "Barba" and slots["fecha"] == "2026-10-16" and slots["hora"] == "11:00"
    assert "nombre" not in slots                                      # nombre no aparece en el texto → descartado


def test_llm_hallucinated_past_date_is_dropped():
    js = lambda u: json.dumps({"intent": "AGENDAR", "confianza": 0.9, "fecha": "2020-01-01"})
    app, _ = llm_app("always", lambda p: ("AGENDAR", 0.9), js)
    app.agent.handle("l", "quiero agendar una cita")
    assert "fecha" not in json.loads(app.db.one("SELECT slots_json s FROM conversaciones")["s"])["slots"]


# ------------------------------------------------------------------ correo
def test_smtp_failure_marks_outbox_error(monkeypatch):
    import smtplib
    class Boom:
        def __init__(self, *a, **k): raise OSError("sin red")
    monkeypatch.setattr(smtplib, "SMTP", Boom)
    app = build_app(negocio=CFG, clock=FixedClock(NOW), smtp={"host": "h", "user": "u", "password": "p", "sender": "s@x.com"})
    app.agent.handle("m", "corte mañana a las 5 pm, soy Mia Ro, m@x.com")
    r = app.agent.handle("m", "sí")
    assert "✅" in r.text                                              # la cita no depende del correo
    assert app.db.one("SELECT estado FROM outbox")["estado"] == "error"


def test_ollama_choose_merges_letter_variants_instead_of_overwriting():
    """Regresión: en top_logprobs llegan "A", " A", "a"…; una variante improbable no debe pisar a la elegida."""
    b = OllamaBackend("m")
    tops = [{"token": "A", "logprob": 0.0}, {"token": "B", "logprob": -27.0},
            {"token": "a", "logprob": -40.0}, {"token": " B", "logprob": -28.0}]
    b._post = lambda path, payload: {"logprobs": [{"token": "A", "top_logprobs": tops}]}
    probs = b.choose("?", ["AGENDAR", "REPROGRAMAR"])
    assert max(probs, key=probs.get) == "AGENDAR" and probs["AGENDAR"] > 0.99


def test_load_dotenv_strips_inline_comments(tmp_path, monkeypatch):
    from schedflow.bootstrap import load_dotenv
    f = tmp_path / ".env"
    f.write_text('A_X=config/a.json      # comentario\nA_Y="con # dentro"  # fuera\nA_Z=url#frag\n', encoding="utf-8")
    for k in ("A_X", "A_Y", "A_Z"):
        monkeypatch.delenv(k, raising=False)
    load_dotenv(f)
    import os
    assert (os.environ["A_X"], os.environ["A_Y"], os.environ["A_Z"]) == ("config/a.json", "con # dentro", "url#frag")
