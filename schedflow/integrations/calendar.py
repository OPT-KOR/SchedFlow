"""Backends de calendario. Interfaz común: busy / create_event / update_event / delete_event.

LocalCalendar   — sin red: guarda sólo bloqueos "externos" (add_busy) y devuelve ids locales.
GoogleCalendar  — Google Calendar API v3 (OAuth 2.0 de escritorio). Se puede inyectar `service`
                  (objeto con la forma de googleapiclient) para pruebas con mocks.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Protocol
from zoneinfo import ZoneInfo

from ..db.database import Database
from ..replies import etiqueta_cita
from ..timeutil import FMT, from_utc_iso

SCOPES = ["https://www.googleapis.com/auth/calendar"]


class CalendarError(RuntimeError):
    """El calendario no respondió o rechazó la operación (el sistema degrada a modo BD)."""


class CalendarBackend(Protocol):
    name: str

    def busy(self, recurso: dict, start_utc: str, end_utc: str, ignore_event_id: str | None = None) -> list[tuple[str, str]]: ...
    def create_event(self, recurso: dict, cita: dict) -> str: ...
    def update_event(self, recurso: dict, event_id: str, cita: dict) -> None: ...
    def delete_event(self, recurso: dict, event_id: str) -> None: ...


class LocalCalendar:
    name = "local"

    def __init__(self, db: Database) -> None:
        self.db = db

    def add_busy(self, recurso_id: int, inicio_utc: str, fin_utc: str, titulo: str = "bloqueado") -> None:
        self.db.insert("eventos_locales", recurso_id=recurso_id, inicio_utc=inicio_utc, fin_utc=fin_utc, titulo=titulo)

    def busy(self, recurso, start_utc, end_utc, ignore_event_id=None):
        rows = self.db.all(
            "SELECT inicio_utc, fin_utc FROM eventos_locales WHERE recurso_id=? AND inicio_utc<? AND fin_utc>?",
            (recurso["id"], end_utc, start_utc))
        return [(r["inicio_utc"], r["fin_utc"]) for r in rows]

    def create_event(self, recurso, cita):
        return f"local-{cita['id']}"

    def update_event(self, recurso, event_id, cita):
        return None

    def delete_event(self, recurso, event_id):
        return None


class GoogleCalendar:
    name = "google"

    def __init__(self, tz: str = "America/Mexico_City", credentials_path: str = "credentials.json",
                 token_path: str = "token.json", service=None) -> None:
        self.tz, self.credentials_path, self.token_path = tz, credentials_path, token_path
        self._service = service

    # --- autenticación (NO se ejecuta en las pruebas: requiere navegador + red) -------------
    def _svc(self):
        if self._service is not None:
            return self._service
        try:
            from google.auth.transport.requests import Request
            from google.oauth2.credentials import Credentials
            from google_auth_oauthlib.flow import InstalledAppFlow
            from googleapiclient.discovery import build
        except ImportError as e:  # pragma: no cover
            raise CalendarError("Instala: pip install -r requirements-google.txt") from e
        import os
        creds = None
        if os.path.exists(self.token_path):
            creds = Credentials.from_authorized_user_file(self.token_path, SCOPES)
        if not creds or not creds.valid:
            refreshed = False
            if creds and creds.expired and creds.refresh_token:
                try:
                    creds.refresh(Request())
                    refreshed = True
                except Exception:   # token revocado o caducado (invalid_grant): pedir permiso otra vez
                    refreshed = False
            if not refreshed:
                flow = InstalledAppFlow.from_client_secrets_file(self.credentials_path, SCOPES)
                creds = flow.run_local_server(port=0)
            with open(self.token_path, "w") as f:
                f.write(creds.to_json())
        self._service = build("calendar", "v3", credentials=creds, cache_discovery=False)
        return self._service

    @staticmethod
    def _cal(recurso: dict) -> str:
        return recurso.get("calendar_id") or "primary"

    def _rfc(self, iso_utc: str) -> str:
        return from_utc_iso(iso_utc, self.tz).isoformat()

    def _wrap(self, fn):
        try:
            return fn()
        except CalendarError:
            raise
        except Exception as e:  # googleapiclient.errors.HttpError, red, timeout...
            raise CalendarError(f"{type(e).__name__}: {e}") from e

    def busy(self, recurso, start_utc, end_utc, ignore_event_id=None):
        def run():
            svc = self._svc()
            out, token = [], None
            while True:
                resp = svc.events().list(calendarId=self._cal(recurso), timeMin=start_utc, timeMax=end_utc,
                                         singleEvents=True, orderBy="startTime", pageToken=token).execute()
                for ev in resp.get("items", []):
                    if ev.get("id") == ignore_event_id or ev.get("status") == "cancelled" \
                            or ev.get("transparency") == "transparent":
                        continue
                    s, e = ev.get("start", {}), ev.get("end", {})
                    if "dateTime" in s:
                        out.append((self._to_utc(s["dateTime"]), self._to_utc(e["dateTime"])))
                    elif "date" in s:  # evento de todo el día
                        d0, d1 = date.fromisoformat(s["date"]), date.fromisoformat(e["date"])
                        z = ZoneInfo(self.tz)
                        out.append((datetime.combine(d0, time(0), z).astimezone(timezone.utc).strftime(FMT),
                                    datetime.combine(d1, time(0), z).astimezone(timezone.utc).strftime(FMT)))
                token = resp.get("nextPageToken")
                if not token:
                    return out
        return self._wrap(run)

    @staticmethod
    def _to_utc(s: str) -> str:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc).strftime(FMT)

    def _body(self, cita: dict) -> dict:
        return {
            "summary": f"{etiqueta_cita(cita.get('servicio_nombre', 'Cita'), cita.get('notas'))} — "
                       f"{cita.get('cliente_nombre', '')}".strip(" —"),
            "description": f"Agendada por SchedFlow (cita #{cita['id']}). Contacto: {cita.get('cliente_correo') or cita.get('cliente_telefono') or '-'}",
            "start": {"dateTime": self._rfc(cita["inicio_utc"]), "timeZone": self.tz},
            "end": {"dateTime": self._rfc(cita["fin_utc"]), "timeZone": self.tz},
            "extendedProperties": {"private": {"schedflow_cita_id": str(cita["id"])}},
        }

    def create_event(self, recurso, cita):
        ev = self._wrap(lambda: self._svc().events().insert(calendarId=self._cal(recurso), body=self._body(cita)).execute())
        return ev["id"]

    def update_event(self, recurso, event_id, cita):
        self._wrap(lambda: self._svc().events().patch(calendarId=self._cal(recurso), eventId=event_id,
                                                      body=self._body(cita)).execute())

    def delete_event(self, recurso, event_id):
        def run():
            try:
                self._svc().events().delete(calendarId=self._cal(recurso), eventId=event_id).execute()
            except Exception as e:
                status = getattr(getattr(e, "resp", None), "status", None)
                if status in (404, 410):
                    return
                raise
        self._wrap(run)
