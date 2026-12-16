"""Disponibilidad: reglas semanales − excepciones − citas en BD − eventos del calendario."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from ..db.database import Database
from ..integrations.calendar import CalendarBackend, CalendarError
from ..timeutil import FMT, add_minutes, to_utc_iso
from .catalog import Catalog
from .clock import Clock


def _mins(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def _hhmm(m: int) -> str:
    return f"{m // 60:02d}:{m % 60:02d}"


@dataclass
class Slot:
    recurso_id: int
    recurso: str
    fecha: str
    hora: str
    inicio_utc: str
    fin_utc: str


@dataclass
class SlotResult:
    slots: list[Slot] = field(default_factory=list)
    calendar_ok: bool = True


class Availability:
    def __init__(self, db: Database, catalog: Catalog, calendar: CalendarBackend, clock: Clock) -> None:
        self.db, self.catalog, self.calendar, self.clock = db, catalog, calendar, clock

    def free_slots(self, servicio_id: int, fecha: date, recurso_id: int | None = None,
                   desde: str = "00:00", hasta: str = "24:00", ignore_cita_id: int | None = None,
                   dedupe: bool = True, dur_min: int | None = None) -> SlotResult:
        prof, svc = self.catalog.perfil(), self.catalog.servicio(servicio_id)
        tz, res = prof["zona_horaria"], SlotResult()
        if not svc:
            return res
        now = self.clock.now()
        if fecha < now.date() or fecha > now.date() + timedelta(days=prof["max_dias"]):
            return res
        min_start = now + timedelta(minutes=prof["anticipacion_min"])
        dur, step = dur_min or svc["duracion_min"], prof["slot_min"]   # dur_min: lo que dijo el usuario («una hora»)
        recursos = self.catalog.recursos_de(servicio_id)
        if recurso_id:
            recursos = [r for r in recursos if r["id"] == recurso_id]
        day0 = to_utc_iso(fecha, "00:00", tz)
        day1 = to_utc_iso(fecha + timedelta(days=1), "00:00", tz)
        ignore_event = None
        if ignore_cita_id:
            row = self.db.one("SELECT calendar_event_id FROM citas WHERE id=?", (ignore_cita_id,))
            ignore_event = row["calendar_event_id"] if row else None
        seen_times: set[str] = set()
        by_resource: list[Slot] = []
        for r in recursos:
            rules = self.db.all("SELECT inicio, fin FROM reglas_disponibilidad WHERE recurso_id=? AND dia_semana=?",
                                (r["id"], fecha.weekday()))
            blocked: list[tuple[int, int]] = []
            closed = False
            for ex in self.db.all("SELECT inicio, fin FROM excepciones_disponibilidad WHERE recurso_id=? AND fecha=?",
                                  (r["id"], fecha.isoformat())):
                if ex["inicio"] is None:
                    closed = True
                else:
                    blocked.append((_mins(ex["inicio"]), _mins(ex["fin"])))
            if closed or not rules:
                continue
            busy = [(c["inicio_utc"], c["fin_utc"]) for c in self.db.all(
                "SELECT id, inicio_utc, fin_utc FROM citas WHERE recurso_id=? AND estado='agendada' "
                "AND inicio_utc<? AND fin_utc>? AND id<>?", (r["id"], day1, day0, ignore_cita_id or -1))]
            try:
                busy += self.calendar.busy(r, day0, day1, ignore_event)
            except CalendarError:
                res.calendar_ok = False
            for rule in rules:
                a, b = _mins(rule["inicio"]), _mins(rule["fin"])
                t = a
                while t + dur <= b:
                    hora = _hhmm(t)
                    if _mins(desde) <= t < _mins(hasta) and not any(t < e and t + dur > s for s, e in blocked):
                        ini = to_utc_iso(fecha, hora, tz)
                        local = datetime.strptime(ini, FMT).replace(tzinfo=timezone.utc).astimezone(ZoneInfo(tz))
                        fin = add_minutes(ini, dur)
                        if local >= min_start and not any(s < fin and e > ini for s, e in busy):
                            by_resource.append(Slot(r["id"], r["nombre"], fecha.isoformat(), hora, ini, fin))
                    t += step
        by_resource.sort(key=lambda s: (s.hora, s.recurso_id))
        for s in by_resource:
            if dedupe and recurso_id is None:
                if s.hora in seen_times:
                    continue
                seen_times.add(s.hora)
            res.slots.append(s)
        return res

    def free_ranges(self, servicio_id: int, fecha: date, recurso_id: int | None = None,
                    desde: str = "00:00", hasta: str = "24:00") -> tuple[list[tuple[str, str]], bool]:
        """Huecos libres del día como rangos [(«09:00», «13:30»), …] y si el día está entero libre (todo el horario
        de atención, sin nada ocupado). Así se dice «mañana lo tienes libre todo el día» en vez de una lista de horas."""
        step = self.catalog.perfil()["slot_min"]
        sl = self.free_slots(servicio_id, fecha, recurso_id, desde, hasta, dur_min=step)
        rangos: list[list[int]] = []
        for x in sl.slots:
            t = _mins(x.hora)
            if rangos and t <= rangos[-1][1]:
                rangos[-1][1] = max(rangos[-1][1], t + step)
            else:
                rangos.append([t, t + step])
        abierto = sorted((_mins(r["inicio"]), _mins(r["fin"])) for rec in self.catalog.recursos_de(servicio_id)
                         if not recurso_id or rec["id"] == recurso_id
                         for r in self.db.all("SELECT inicio, fin FROM reglas_disponibilidad WHERE recurso_id=? AND dia_semana=?",
                                              (rec["id"], fecha.weekday())))
        abierto = [(max(a, _mins(desde)), min(b, _mins(hasta))) for a, b in abierto if b > _mins(desde) and a < _mins(hasta)]
        entero = bool(rangos) and [tuple(r) for r in rangos] == sorted(set(abierto))
        return [(_hhmm(a), _hhmm(b)) for a, b in rangos], entero

    def find_slot(self, servicio_id: int, fecha: date, hora: str, recurso_id: int | None = None,
                  prefer_resource: int | None = None, ignore_cita_id: int | None = None,
                  dur_min: int | None = None) -> tuple[Slot | None, bool]:
        r = self.free_slots(servicio_id, fecha, recurso_id, hora, "24:00", ignore_cita_id, dedupe=False, dur_min=dur_min)
        cands = [s for s in r.slots if s.hora == hora]
        if prefer_resource:
            cands.sort(key=lambda s: s.recurso_id != prefer_resource)
        return (cands[0] if cands else None), r.calendar_ok

    def buscar_horarios(self, servicio_id: int, desde: date, n: int = 5, recurso_id: int | None = None,
                        max_days: int = 14, hora_desde: str = "00:00", hora_hasta: str = "24:00",
                        dur_min: int | None = None) -> SlotResult:
        out = SlotResult()
        for k in range(max_days + 1):
            r = self.free_slots(servicio_id, desde + timedelta(days=k), recurso_id, hora_desde, hora_hasta, dur_min=dur_min)
            out.calendar_ok &= r.calendar_ok
            out.slots += r.slots
            if len(out.slots) >= n:
                break
        out.slots = out.slots[:n]
        return out
