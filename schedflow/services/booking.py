"""Reglas de negocio de citas: crear, reprogramar, cancelar, recurrentes, lista de espera, sync, recordatorios."""
from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timedelta

from ..db.database import Database
from ..integrations.calendar import CalendarBackend, CalendarError
from ..integrations.mail import Mailer
from ..timeutil import FMT, add_minutes, fmt_dt, from_utc_iso, to_utc_iso
from .availability import Availability, Slot
from .catalog import Catalog
from .clock import Clock


class BookingError(Exception):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(code)
        self.code, self.detail = code, detail


class NoDisponible(BookingError):
    def __init__(self, alternativas: list[Slot]) -> None:
        super().__init__("horario_no_disponible")
        self.alternativas = alternativas


class BookingService:
    def __init__(self, db: Database, catalog: Catalog, availability: Availability, calendar: CalendarBackend,
                 mailer: Mailer, clock: Clock) -> None:
        self.db, self.catalog, self.av, self.cal, self.mail, self.clock = db, catalog, availability, calendar, mailer, clock

    # ------------------------------------------------------------ utilidades
    @property
    def tz(self) -> str:
        return self.catalog.perfil()["zona_horaria"]

    def full(self, cita_id: int) -> dict | None:
        r = self.db.one(
            "SELECT c.*, s.nombre AS servicio, s.duracion_min, r.nombre AS recurso, r.calendar_id, "
            "cl.nombre AS cliente, cl.correo AS cliente_correo, cl.telefono AS cliente_telefono "
            "FROM citas c JOIN servicios s ON s.id=c.servicio_id JOIN recursos r ON r.id=c.recurso_id "
            "JOIN clientes cl ON cl.id=c.cliente_id WHERE c.id=?", (cita_id,))
        if not r:
            return None
        loc = from_utc_iso(r["inicio_utc"], self.tz)
        r.update(fecha=loc.date().isoformat(), hora=loc.strftime("%H:%M"), cuando=fmt_dt(loc),
                 hora_fin=from_utc_iso(r["fin_utc"], self.tz).strftime("%H:%M"),
                 servicio_nombre=r["servicio"], cliente_nombre=r["cliente"])
        return r

    def agenda(self, desde: date, hasta: date, limit: int = 50) -> list[dict]:
        """Citas agendadas (de todos los clientes) entre dos fechas locales, inclusivas. Sólo para el dueño."""
        a, b = to_utc_iso(desde, "00:00", self.tz), to_utc_iso(hasta + timedelta(days=1), "00:00", self.tz)
        now = self.clock.now().astimezone(__import__("datetime").timezone.utc).strftime(FMT)
        rows = self.db.all("SELECT id FROM citas WHERE estado='agendada' AND inicio_utc >= ? AND inicio_utc < ? "
                           "ORDER BY inicio_utc LIMIT ?", (max(a, now), b, limit))   # UTC fijo: orden léxico = cronológico
        return [self.full(r["id"]) for r in rows]

    def _upsert_cliente(self, nombre: str, correo: str | None, telefono: str | None) -> int:
        row = None
        if correo:
            row = self.db.one("SELECT id FROM clientes WHERE correo=?", (correo,))
        if not row and telefono:
            row = self.db.one("SELECT id FROM clientes WHERE telefono=?", (telefono,))
        if row:
            return row["id"]
        return self.db.insert("clientes", nombre=nombre, correo=correo, telefono=telefono)

    @staticmethod
    def duracion(c: dict) -> int:
        """Minutos que dura una cita guardada (fin − inicio)."""
        a, b = (datetime.strptime(c[k], FMT) for k in ("inicio_utc", "fin_utc"))
        return int((b - a).total_seconds() // 60)

    def _sync_create(self, cita_id: int) -> None:
        c = self.full(cita_id)
        rec = self.catalog.recurso(c["recurso_id"])
        try:
            eid = self.cal.create_event(rec, c)
            self.db.update("citas", cita_id, calendar_event_id=eid,
                           sync_estado="sin_calendario" if self.cal.name == "local" else "ok")
        except CalendarError:
            self.db.update("citas", cita_id, sync_estado="pendiente_crear")

    def _email(self, c: dict, kind: str) -> None:
        if not c.get("cliente_correo"):
            return
        titulo = {"creada": "Cita confirmada", "reprogramada": "Cita reprogramada", "cancelada": "Cita cancelada",
                  "recordatorio": "Recordatorio de tu cita"}[kind]
        negocio = self.catalog.perfil()["nombre"]
        cuerpo = (f"Hola {c['cliente']},\n\n{titulo.lower()}: {c['servicio']} con {c['recurso']}\n"
                  f"{c['cuando']}\n\n— {negocio}")
        self.mail.send(c["cliente_correo"], f"{titulo} — {negocio}", cuerpo)

    # ------------------------------------------------------------ crear
    def crear_cita(self, nombre: str, servicio_id: int, fecha: date, hora: str, correo: str | None = None,
                   telefono: str | None = None, recurso_id: int | None = None, notas: str | None = None,
                   serie_id: int | None = None, enviar_correo: bool = True, duracion_min: int | None = None) -> dict:
        """duracion_min: lo que dijo el usuario («una hora y media»); si no, la duración típica del servicio.
        La cita (y el evento de Google o el local) va de la hora de inicio a inicio + duración."""
        slot, cal_ok = self.av.find_slot(servicio_id, fecha, hora, recurso_id, dur_min=duracion_min)
        if not slot:
            raise NoDisponible(self.av.buscar_horarios(servicio_id, fecha, 5, recurso_id, dur_min=duracion_min).slots)
        try:
            with self.db.tx():
                cid = self._upsert_cliente(nombre, correo, telefono)
                cita_id = self.db.insert("citas", cliente_id=cid, servicio_id=servicio_id, recurso_id=slot.recurso_id,
                                         inicio_utc=slot.inicio_utc, fin_utc=slot.fin_utc, notas=notas, serie_id=serie_id)
        except sqlite3.IntegrityError as e:
            if "cita_traslapada" in str(e):
                raise NoDisponible(self.av.buscar_horarios(servicio_id, fecha, 5, recurso_id, dur_min=duracion_min).slots) from e
            raise
        self._sync_create(cita_id)
        c = self.full(cita_id)
        if enviar_correo:
            self._email(c, "creada")
        c["calendar_ok"] = cal_ok
        return c

    def crear_cita_recurrente(self, nombre: str, servicio_id: int, fechas: list[date], hora: str,
                              correo: str | None = None, telefono: str | None = None,
                              recurso_id: int | None = None, regla: dict | None = None,
                              duracion_min: int | None = None) -> dict:
        with self.db.tx():
            cid = self._upsert_cliente(nombre, correo, telefono)
            serie = self.db.insert("citas_recurrentes", cliente_id=cid, servicio_id=servicio_id,
                                   regla_json=json.dumps(regla or {}, default=str))
        creadas, omitidas = [], []
        for d in fechas:
            try:
                creadas.append(self.crear_cita(nombre, servicio_id, d, hora, correo, telefono, recurso_id,
                                               serie_id=serie, enviar_correo=False, duracion_min=duracion_min))
            except NoDisponible:
                omitidas.append(d.isoformat())
        if creadas and correo:
            lista = "\n".join(f"- {c['cuando']}" for c in creadas)
            self.mail.send(correo, f"Citas confirmadas — {self.catalog.perfil()['nombre']}",
                           f"Hola {nombre},\n\nTus citas recurrentes:\n{lista}")
        return {"serie_id": serie, "creadas": creadas, "omitidas": omitidas}

    # ------------------------------------------------------------ reprogramar
    def reprogramar_cita(self, cita_id: int, fecha: date, hora: str) -> dict:
        c = self.full(cita_id)
        if not c or c["estado"] != "agendada":
            raise BookingError("cita_no_reprogramable")
        dur = self.duracion(c)                                # se mueve con la misma duración que tenía
        slot, _ = self.av.find_slot(c["servicio_id"], fecha, hora, None, prefer_resource=c["recurso_id"],
                                    ignore_cita_id=cita_id, dur_min=dur)
        if not slot:
            raise NoDisponible(self.av.buscar_horarios(c["servicio_id"], fecha, 5, dur_min=dur).slots)
        old_resource = self.catalog.recurso(c["recurso_id"])
        try:
            with self.db.tx():
                self.db.execute(
                    "UPDATE citas SET inicio_utc=?, fin_utc=?, recurso_id=?, recordatorio_enviado=0, "
                    "actualizado_en=strftime('%Y-%m-%dT%H:%M:%SZ','now') WHERE id=?",
                    (slot.inicio_utc, slot.fin_utc, slot.recurso_id, cita_id))
        except sqlite3.IntegrityError as e:
            if "cita_traslapada" in str(e):
                raise NoDisponible(self.av.buscar_horarios(c["servicio_id"], fecha, 5, dur_min=dur).slots) from e
            raise
        new = self.full(cita_id)
        try:
            eid = new["calendar_event_id"]
            if not eid:
                self._sync_create(cita_id)
            elif slot.recurso_id != c["recurso_id"] and self.cal.name != "local":
                self.cal.delete_event(old_resource, eid)
                self._sync_create(cita_id)
            else:
                self.cal.update_event(self.catalog.recurso(slot.recurso_id), eid, new)
                self.db.update("citas", cita_id, sync_estado="sin_calendario" if self.cal.name == "local" else "ok")
        except CalendarError:
            self.db.update("citas", cita_id, sync_estado="pendiente_actualizar")
        # el horario que se liberó puede interesar a la lista de espera
        self._notify_waitlist(c["servicio_id"], c["fecha"])
        new = self.full(cita_id)
        self._email(new, "reprogramada")
        return new

    # ------------------------------------------------------------ cancelar
    def cancelar_cita(self, cita_id: int) -> dict:
        c = self.full(cita_id)
        if not c or c["estado"] != "agendada":
            raise BookingError("cita_no_cancelable")
        self.db.execute("UPDATE citas SET estado='cancelada', actualizado_en=strftime('%Y-%m-%dT%H:%M:%SZ','now') WHERE id=?",
                        (cita_id,))
        if c["calendar_event_id"] and self.cal.name != "local":
            try:
                self.cal.delete_event(self.catalog.recurso(c["recurso_id"]), c["calendar_event_id"])
                self.db.update("citas", cita_id, sync_estado="ok")
            except CalendarError:
                self.db.update("citas", cita_id, sync_estado="pendiente_borrar")
        self._email(self.full(cita_id), "cancelada")
        self._notify_waitlist(c["servicio_id"], c["fecha"])
        return self.full(cita_id)

    # ------------------------------------------------------------ consultas
    def listar_citas(self, correo: str | None = None, telefono: str | None = None, solo_futuras: bool = True) -> list[dict]:
        if not correo and not telefono:
            return []
        now = self.clock.now().astimezone(__import__("datetime").timezone.utc).strftime(FMT)
        rows = self.db.all(
            "SELECT c.id FROM citas c JOIN clientes cl ON cl.id=c.cliente_id "
            "WHERE c.estado='agendada' AND (cl.correo=? OR cl.telefono=?) "
            + ("AND c.fin_utc>? " if solo_futuras else "") + "ORDER BY c.inicio_utc",
            (correo or "", telefono or "", *((now,) if solo_futuras else ())))
        return [self.full(r["id"]) for r in rows]

    # ------------------------------------------------------------ lista de espera
    def agregar_lista_espera(self, nombre: str, correo: str | None, telefono: str | None,
                             servicio_id: int, fecha: date) -> dict:
        with self.db.tx():
            cid = self._upsert_cliente(nombre, correo, telefono)
            lid = self.db.insert("lista_espera", cliente_id=cid, servicio_id=servicio_id, fecha=fecha.isoformat())
        return {"id": lid, "fecha": fecha.isoformat()}

    def _notify_waitlist(self, servicio_id: int, fecha_iso: str) -> int:
        n = 0
        rows = self.db.all(
            "SELECT w.id, cl.nombre, cl.correo, s.nombre AS servicio FROM lista_espera w "
            "JOIN clientes cl ON cl.id=w.cliente_id JOIN servicios s ON s.id=w.servicio_id "
            "WHERE w.servicio_id=? AND w.fecha=? AND w.notificado=0", (servicio_id, fecha_iso))
        if not rows:
            return 0
        if not self.av.free_slots(servicio_id, date.fromisoformat(fecha_iso)).slots:
            return 0
        for w in rows:
            if w["correo"]:
                self.mail.send(w["correo"], "Se liberó un horario",
                               f"Hola {w['nombre']}, se liberó un horario de {w['servicio']} el {fecha_iso}. "
                               f"Escríbenos para agendarlo.")
            self.db.update("lista_espera", w["id"], notificado=1)
            n += 1
        return n

    # ------------------------------------------------------------ administración
    def reprogramar_lote(self, recurso_id: int, fecha: date, motivo: str = "ausencia") -> dict:
        """Cierra el día de un recurso y mueve sus citas al siguiente horario libre (mismo servicio)."""
        self.db.insert("excepciones_disponibilidad", recurso_id=recurso_id, fecha=fecha.isoformat(), motivo=motivo)
        day0, day1 = to_utc_iso(fecha, "00:00", self.tz), to_utc_iso(fecha + timedelta(days=1), "00:00", self.tz)
        citas = self.db.all("SELECT id, servicio_id FROM citas WHERE recurso_id=? AND estado='agendada' "
                            "AND inicio_utc>=? AND inicio_utc<? ORDER BY inicio_utc", (recurso_id, day0, day1))
        movidas, sin_lugar = [], []
        for c in citas:
            slots = self.av.buscar_horarios(c["servicio_id"], fecha, 1).slots
            if not slots:
                sin_lugar.append(c["id"])
                continue
            s = slots[0]
            movidas.append(self.reprogramar_cita(c["id"], date.fromisoformat(s.fecha), s.hora))
        return {"movidas": movidas, "sin_lugar": sin_lugar}

    def sync_pending(self) -> dict:
        ok = fail = 0
        for row in self.db.all("SELECT id, sync_estado FROM citas WHERE sync_estado LIKE 'pendiente_%'"):
            c = self.full(row["id"])
            rec = self.catalog.recurso(c["recurso_id"])
            try:
                if row["sync_estado"] == "pendiente_crear":
                    self._sync_create(c["id"])
                elif row["sync_estado"] == "pendiente_actualizar":
                    if c["calendar_event_id"]:
                        self.cal.update_event(rec, c["calendar_event_id"], c)
                    else:
                        self._sync_create(c["id"])
                elif c["calendar_event_id"]:
                    self.cal.delete_event(rec, c["calendar_event_id"])
                if self.db.one("SELECT sync_estado s FROM citas WHERE id=?", (c["id"],))["s"] .startswith("pendiente"):
                    self.db.update("citas", c["id"], sync_estado="ok")
                ok += 1
            except CalendarError:
                fail += 1
        return {"sincronizadas": ok, "fallidas": fail}

    def send_due_reminders(self, horas: int = 24) -> int:
        now = self.clock.now().astimezone(__import__("datetime").timezone.utc)
        lo, hi = now.strftime(FMT), (now + timedelta(hours=horas)).strftime(FMT)
        n = 0
        for r in self.db.all("SELECT id FROM citas WHERE estado='agendada' AND recordatorio_enviado=0 "
                             "AND inicio_utc>? AND inicio_utc<=?", (lo, hi)):
            c = self.full(r["id"])
            self._email(c, "recordatorio")
            self.db.update("citas", c["id"], recordatorio_enviado=1)
            n += 1
        return n
