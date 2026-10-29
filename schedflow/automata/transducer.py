"""Transductor de estados finitos: expresiones relativas → fechas y horas ISO.

Cada paso consume 1–5 tokens y emite una salida (máquina de Mealy); la traza
(estado, texto consumido, salida) sirve de evidencia para el reporte y para depurar.
Recibe `now` explícito, por eso es determinista y testeable.
"""
from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from .lexer import Token
from .vocab import MONTHS, NUMBER_WORDS, PARTE_DIA_RANGOS, WEEKDAYS

ROLE_ORIGEN_DATE = {"del", "desde"}
ROLE_DESTINO = {"para", "a", "al", "hacia", "pasar", "pasarla", "pasarlo"}
ROLE_ORIGEN_TIME = {"del", "desde", "de"}
_SKIP_PREP = {"el", "la", "los", "las", "dia", "este", "esta", "proximo", "proxima"}
_NOT_HOUR_NEXT = {"personas", "persona", "citas", "cita", "dias", "dia", "semanas", "semana", "meses", "veces", "minutos"}
_MINUTES_OK = {5, 10, 20, 25, 40, 45, 50, 55}


@dataclass
class DateRef:
    kind: str                    # 'fecha' | 'rango'
    start: date
    end: date | None = None
    role: str | None = None      # 'origen' | 'destino' | None
    raw: str = ""

    def iso(self) -> str:
        return self.start.isoformat()


@dataclass
class TimeRef:
    value: str                   # 'HH:MM'
    role: str | None = None
    inferida: bool = False       # el autómata tuvo que suponer am/pm
    raw: str = ""


@dataclass
class Transduccion:
    dates: list[DateRef] = field(default_factory=list)
    times: list[TimeRef] = field(default_factory=list)
    parte_dia: str | None = None
    trace: list[str] = field(default_factory=list)

    @property
    def rango_hora(self) -> tuple[str, str] | None:
        return PARTE_DIA_RANGOS.get(self.parte_dia) if self.parte_dia else None

    def pick_date(self, role: str | None = None) -> DateRef | None:
        for d in self.dates:
            if role is None or d.role == role:
                return d
        return None

    def pick_time(self, role: str | None = None) -> TimeRef | None:
        for t in self.times:
            if role is None or t.role == role:
                return t
        return None


def _num_value(tok: Token | None) -> int | None:
    if tok is None:
        return None
    if tok.kind == "NUM":
        return int(tok.text)
    if tok.kind == "WORD":
        return NUMBER_WORDS.get(tok.text)
    return None


def _next_weekday(today: date, wd: int, include_today: bool) -> date:
    da = (wd - today.weekday()) % 7
    if da == 0 and not include_today:
        da = 7
    return today + timedelta(days=da)


def _resolve_hour(h: int, ctx: str | None, suffix: str | None) -> tuple[int, bool]:
    """Devuelve (hora 0-23, inferida)."""
    if h > 12:
        return h, False
    if suffix == "am":
        return (0 if h == 12 else h), False
    if suffix == "pm":
        return (h if h == 12 else h + 12), False
    if ctx == "manana":
        return h, False
    if ctx == "tarde":
        return (h if h == 12 else h + 12), False
    if ctx == "noche":
        if h == 12:
            return 0, False
        return (h if h <= 4 else h + 12), False
    if h == 0:
        return 0, False
    if h == 12:
        return 12, False
    if 1 <= h <= 7:
        return h + 12, True
    return h, True


class DateTimeTransducer:
    def run(self, tokens: list[Token], now: datetime) -> Transduccion:
        today = now.date()
        words = [t.text for t in tokens]
        n = len(tokens)
        used = [False] * n
        out = Transduccion()

        def w(i: int) -> str:
            return words[i] if 0 <= i < n else ""

        def tok(i: int) -> Token | None:
            return tokens[i] if 0 <= i < n else None

        def prep_before(i: int) -> str:
            j = i - 1
            while j >= 0 and words[j] in _SKIP_PREP:
                j -= 1
            return words[j] if j >= 0 else ""

        def date_role(i: int) -> str | None:
            p = prep_before(i)
            if p in ROLE_ORIGEN_DATE:
                return "origen"
            if p in ROLE_DESTINO:
                return "destino"
            return None

        def time_role(i: int) -> str | None:
            p = prep_before(i)
            if p in ROLE_ORIGEN_TIME:
                return "origen"
            if p in ROLE_DESTINO:
                return "destino"
            return None

        def emit_date(state: str, i: int, j: int, d: date, end: date | None = None) -> None:
            kind = "rango" if end else "fecha"
            raw = " ".join(words[i:j + 1])
            out.dates.append(DateRef(kind, d, end, date_role(i), raw))
            out.trace.append(f"{state}: «{raw}» → {d.isoformat()}" + (f"..{end.isoformat()}" if end else ""))
            for k in range(i, j + 1):
                used[k] = True

        # ---- prepaso: parte del día ("por la tarde", "esta noche", "de la mañana") -----
        for i, x in enumerate(words):
            if x in ("manana", "tarde", "noche"):
                prev, prev2 = w(i - 1), w(i - 2)
                if prev == "esta":
                    used[i] = used[i - 1] = True
                    out.parte_dia = out.parte_dia or x
                    out.dates.append(DateRef("fecha", today, None, None, f"esta {x}"))
                    out.trace.append(f"PARTE_DIA: «esta {x}» → hoy/{x}")
                elif prev == "la" and prev2 in ("de", "por", "en", "a"):
                    used[i] = True
                    out.parte_dia = out.parte_dia or x
                    out.trace.append(f"PARTE_DIA: «{prev2} la {x}» → {x}")

        def meridiem_after(j: int) -> tuple[str | None, int]:
            """Mira tras la hora: 'de la tarde', 'am/pm'. Devuelve (ctx, último índice)."""
            if w(j + 1) == "de" and w(j + 2) == "la" and w(j + 3) in ("manana", "tarde", "noche"):
                for k in (j + 1, j + 2, j + 3):
                    used[k] = True
                return w(j + 3), j + 3
            if w(j + 1) in ("am", "pm"):
                used[j + 1] = True
                return w(j + 1), j + 1
            return None, j

        def emit_time(state: str, i: int, j: int, h: int, m: int, ctx: str | None,
                      suffix: str | None, role_idx: int) -> None:
            suf = suffix
            c = ctx
            if ctx in ("am", "pm"):
                suf, c = ctx, None
            h24, inf = _resolve_hour(h, c if c else (out.parte_dia if not suf else None), suf)
            if h24 > 23 or m > 59:
                return
            val = f"{h24:02d}:{m:02d}"
            raw = " ".join(words[i:j + 1])
            out.times.append(TimeRef(val, time_role(role_idx), inf, raw))
            out.trace.append(f"{state}: «{raw}» → {val}" + (" (am/pm inferido)" if inf else ""))
            for k in range(i, j + 1):
                used[k] = True

        i = 0
        while i < n:
            if used[i]:
                i += 1
                continue
            t = tokens[i]
            x = t.text

            if t.kind == "FECHA_ISO":
                try:
                    emit_date("FECHA_ISO", i, i, date.fromisoformat(x))
                except ValueError:
                    out.trace.append(f"FECHA_ISO: «{x}» inválida")
                i += 1
                continue

            if t.kind == "FECHA_NUM":
                parts = [int(p) for p in x.replace("-", "/").split("/")]
                dd, mm = parts[0], parts[1]
                yy = parts[2] if len(parts) > 2 else None
                if yy is not None and yy < 100:
                    yy += 2000
                try:
                    d = date(yy or today.year, mm, dd)
                    if yy is None and d < today:
                        d = date(today.year + 1, mm, dd)
                    emit_date("FECHA_NUM", i, i, d)
                except ValueError:
                    out.trace.append(f"FECHA_NUM: «{x}» inválida")
                i += 1
                continue

            if t.kind in ("HORA_COLON", "HORA_AMPM"):
                digits = x.replace(" ", "")
                suffix = "am" if digits.endswith("am") else "pm" if digits.endswith("pm") else None
                core = digits[:-2] if suffix else digits
                hh, _, mm = core.partition(":")
                h, m = int(hh), int(mm or 0)
                ctx, j = (None, i) if suffix else meridiem_after(i)
                emit_time(t.kind, i, j, h, m, ctx, suffix, i)
                i = j + 1
                continue

            if t.kind == "NUM" or (t.kind == "WORD" and x in NUMBER_WORDS):
                v = _num_value(t)
                prev, nxt, nxt2 = w(i - 1), w(i + 1), w(i + 2)
                # "las 5", "la una", "a las tres y media"
                if prev in ("las", "la") and v is not None and 0 <= v <= 24 and nxt not in _NOT_HOUR_NEXT \
                        and not (prev == "la" and v != 1):
                    start = i - 1
                    j, m, h = i, 0, v
                    if nxt == "y" and w(i + 2) == "media":
                        m, j = 30, i + 2
                    elif nxt == "y" and w(i + 2) == "cuarto":
                        m, j = 15, i + 2
                    elif nxt == "menos" and w(i + 2) == "cuarto":
                        h, m, j = (12 if v == 1 else v - 1), 45, i + 2
                    elif nxt == "en" and w(i + 2) == "punto":
                        j = i + 2
                    elif nxt == "y" and _num_value(tok(i + 2)) in _MINUTES_OK and w(i + 3) not in _NOT_HOUR_NEXT:
                        m, j = _num_value(tok(i + 2)) or 0, i + 2
                    ctx, j2 = meridiem_after(j)
                    emit_time("HORA_LAS", start, j2, h, m, ctx, None, start)
                    i = j2 + 1
                    continue
                # "15 de octubre [de 2026]" / "el 15" / "dia 15"
                if v is not None and 1 <= v <= 31:
                    month_follows = nxt == "de" and nxt2 in MONTHS
                    day_ctx = prev in ("el", "dia") and t.kind == "NUM" and w(i + 1) not in (
                        "am", "pm", "horas", "hrs", "h", "personas", "persona", "veces", "dias", "semanas", "meses")
                    if month_follows or day_ctx:
                        mo = MONTHS[nxt2] if month_follows else None
                        j = i + 2 if month_follows else i
                        yr = None
                        if month_follows and w(i + 3) in ("de", "del") and tok(i + 4) is not None \
                                and tok(i + 4).kind == "NUM" and len(tok(i + 4).text) == 4:
                            yr, j = int(tok(i + 4).text), i + 4
                        start = i - 1 if (prev in ("el", "dia") and not used[i - 1] and i > 0) else i
                        try:
                            if mo:
                                d = date(yr or today.year, mo, v)
                                if yr is None and d < today:
                                    d = date(today.year + 1, mo, v)
                            else:
                                d = self._day_of_month(today, v)
                            emit_date("FECHA_DIA_MES", start, j, d)
                        except ValueError:
                            out.trace.append(f"FECHA_DIA_MES: «{' '.join(words[i:j + 1])}» inexistente")
                        i = j + 1
                        continue

            if t.kind == "WORD":
                if x == "hoy":
                    emit_date("FECHA_REL", i, i, today)
                elif x == "ayer":
                    emit_date("FECHA_REL", i, i, today - timedelta(days=1))
                elif x == "pasado" and w(i + 1) == "manana" and not used[i + 1]:
                    emit_date("FECHA_REL", i, i + 1, today + timedelta(days=2))
                    i += 1
                elif x == "manana":
                    emit_date("FECHA_REL", i, i, today + timedelta(days=1))
                elif x == "mediodia":
                    emit_time("HORA_PALABRA", i, i, 12, 0, None, None, i)
                elif x == "medianoche":
                    emit_time("HORA_PALABRA", i, i, 0, 0, None, None, i)
                elif x in WEEKDAYS:
                    wd = WEEKDAYS[x]
                    prev = w(i - 1)
                    j = i
                    nxt_week = False
                    if (w(i + 1), w(i + 2), w(i + 3)) == ("de", "la", "proxima") and w(i + 4) == "semana":
                        j, nxt_week = i + 4, True
                    elif (w(i + 1), w(i + 2), w(i + 3), w(i + 4)) == ("de", "la", "semana", "que") and w(i + 5) == "viene":
                        j, nxt_week = i + 5, True
                    elif (w(i + 1), w(i + 2)) == ("que", "viene"):
                        j, nxt_week = i + 2, False
                        prev = "proximo"
                    if nxt_week:
                        monday = today - timedelta(days=today.weekday()) + timedelta(days=7)
                        d = monday + timedelta(days=wd)
                    else:
                        d = _next_weekday(today, wd, include_today=(prev == "este"))
                    start = i - 1 if prev in ("este", "proximo", "proxima", "el") and i > 0 and not used[i - 1] else i
                    emit_date("FECHA_DIA_SEMANA", start, j, d)
                    i = j
                elif x == "semana" and not used[i]:
                    prev = w(i - 1)
                    monday = today - timedelta(days=today.weekday())
                    if prev in ("proxima", "siguiente"):
                        emit_date("RANGO_SEMANA", i - 1, i, monday + timedelta(days=7), monday + timedelta(days=13))
                    elif (w(i + 1), w(i + 2)) == ("que", "viene"):
                        emit_date("RANGO_SEMANA", i, i + 2, monday + timedelta(days=7), monday + timedelta(days=13))
                        i += 2
                    elif w(i + 1) in ("proxima", "siguiente"):
                        emit_date("RANGO_SEMANA", i, i + 1, monday + timedelta(days=7), monday + timedelta(days=13))
                        i += 1
                    elif prev == "esta":
                        emit_date("RANGO_SEMANA", i - 1, i, today, monday + timedelta(days=6))
                elif x == "fin" and w(i + 1) == "de" and w(i + 2) == "semana":
                    sat = _next_weekday(today, 5, include_today=True)
                    start_d = today if today.weekday() == 6 else sat
                    emit_date("RANGO_FIN_SEMANA", i, i + 2, start_d, sat + timedelta(days=1))
                    i += 2
                elif x in ("en", "dentro") and True:
                    k = i + 1
                    if x == "dentro" and w(k) == "de":
                        k += 1
                    v = _num_value(tok(k))
                    unit = w(k + 1)
                    if v is not None and unit in ("dia", "dias", "semana", "semanas"):
                        days = v * (7 if unit.startswith("semana") else 1)
                        emit_date("FECHA_EN_N", i, k + 1, today + timedelta(days=days))
                        i = k + 1
            i += 1

        # Ordenar por aparición no hace falta: se emitieron en orden de lectura,
        # excepto la parte del día (prepaso) que va primero; reordenamos por texto.
        return out

    @staticmethod
    def _day_of_month(today: date, day: int) -> date:
        y, m = today.year, today.month
        for _ in range(13):
            last = calendar.monthrange(y, m)[1]
            if day <= last:
                d = date(y, m, day)
                if d >= today:
                    return d
            m += 1
            if m > 12:
                m, y = 1, y + 1
        raise ValueError("día inexistente")
