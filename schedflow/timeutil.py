"""Conversión de zona horaria. En la BD todo va en UTC ISO-8601 con 'Z'; al usuario se le habla en local."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from .automata.vocab import MONTH_NAMES, WEEKDAY_NAMES

FMT = "%Y-%m-%dT%H:%M:%SZ"


def to_utc_iso(d: date, hhmm: str, tz: str) -> str:
    h, m = (int(x) for x in hhmm.split(":"))
    local = datetime.combine(d, time(h, m), tzinfo=ZoneInfo(tz))
    return local.astimezone(timezone.utc).strftime(FMT)


def from_utc_iso(s: str, tz: str) -> datetime:
    return datetime.strptime(s, FMT).replace(tzinfo=timezone.utc).astimezone(ZoneInfo(tz))


def add_minutes(iso: str, minutes: int) -> str:
    return (datetime.strptime(iso, FMT) + timedelta(minutes=minutes)).strftime(FMT)


def fmt_dt(dt: datetime) -> str:
    h12 = dt.hour % 12 or 12
    suf = "am" if dt.hour < 12 else "pm"
    return f"{WEEKDAY_NAMES[dt.weekday()]} {dt.day} de {MONTH_NAMES[dt.month - 1]}, {h12}:{dt.minute:02d} {suf}"


def fmt_date(d: date) -> str:
    return f"{WEEKDAY_NAMES[d.weekday()]} {d.day} de {MONTH_NAMES[d.month - 1]}"


def fmt_duracion(minutos: int) -> str:
    """30 → «30 minutos» · 60 → «1 hora» · 90 → «1 hora y media» · 135 → «2 horas y 15 minutos»."""
    h, m = divmod(int(minutos), 60)
    if not h:
        return f"{m} minutos"
    txt = f"{h} hora{'s' if h > 1 else ''}"
    return txt + (" y media" if m == 30 else f" y {m} minutos" if m else "")


def fmt_hhmm(hhmm: str) -> str:
    h, m = (int(x) for x in hhmm.split(":"))
    return f"{h % 12 or 12}:{m:02d} {'am' if h < 12 else 'pm'}"
