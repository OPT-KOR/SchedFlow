"""AFD a nivel de tokens para recurrencias: "todos los martes", "cada dos semanas"...

Alfabeto = clases de token (TODOS, LOS, CADA, WEEKDAY, SEMANA(S), MES(ES), DIA(S), NUM...).
La función de transición es una tabla explícita; el AFD se prueba desde cada posición
del texto y se queda con la coincidencia más larga.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from .lexer import Token
from .vocab import NUMBER_WORDS, WEEKDAYS

# (estado, clase) -> estado
DELTA: dict[tuple[str, str], str] = {
    ("S0", "TODOS"): "T1", ("T1", "LOS"): "T2",
    ("T2", "WEEKDAY"): "OK_SEM_DIA", ("T2", "DIAS"): "OK_DIA",
    ("T2", "SEMANAS"): "OK_SEM", ("T2", "MESES"): "OK_MES",
    ("S0", "CADA"): "C1",
    ("C1", "WEEKDAY"): "OK_SEM_DIA", ("C1", "SEMANA"): "OK_SEM", ("C1", "MES"): "OK_MES",
    ("C1", "DIA"): "OK_DIA", ("C1", "NUM"): "C2",
    ("C2", "SEMANAS"): "OK_SEM", ("C2", "MESES"): "OK_MES", ("C2", "DIAS"): "OK_DIA",
    ("S0", "DIARIO"): "OK_DIA", ("S0", "SEMANAL"): "OK_SEM", ("S0", "MENSUAL"): "OK_MES",
    ("S0", "QUINCENAL"): "OK_QUINC",
}
ACCEPT = {"OK_SEM_DIA": "weekly", "OK_SEM": "weekly", "OK_DIA": "daily", "OK_MES": "monthly",
          "OK_QUINC": "weekly"}

_WORD_CLASS = {
    "todos": "TODOS", "todas": "TODOS", "los": "LOS", "las": "LOS", "cada": "CADA",
    "semana": "SEMANA", "semanas": "SEMANAS", "mes": "MES", "meses": "MESES",
    "dia": "DIA", "dias": "DIAS", "diario": "DIARIO", "diaria": "DIARIO", "diariamente": "DIARIO",
    "semanal": "SEMANAL", "semanalmente": "SEMANAL", "mensual": "MENSUAL", "mensualmente": "MENSUAL",
    "quincenal": "QUINCENAL",
}


def token_class(tok: Token) -> str:
    if tok.kind == "NUM" and len(tok.text) <= 2:
        return "NUM"
    if tok.kind == "WORD":
        w = tok.text
        if w in WEEKDAYS:
            return "WEEKDAY"
        if w in _WORD_CLASS:
            return _WORD_CLASS[w]
        if w in NUMBER_WORDS:
            return "NUM"
    return "OTHER"


def _num(tok: Token) -> int:
    return int(tok.text) if tok.kind == "NUM" else NUMBER_WORDS[tok.text]


@dataclass
class Recurrence:
    freq: str                   # daily | weekly | monthly
    interval: int = 1
    weekday: int | None = None
    count: int | None = None
    raw: str = ""

    def dates(self, start: date, default_count: int = 4, cap: int = 26) -> list[date]:
        n = min(self.count or default_count, cap)
        first = start
        if self.freq == "weekly" and self.weekday is not None:
            first = start + timedelta(days=(self.weekday - start.weekday()) % 7)
        out: list[date] = []
        for k in range(n):
            if self.freq == "daily":
                out.append(first + timedelta(days=k * self.interval))
            elif self.freq == "weekly":
                out.append(first + timedelta(weeks=k * self.interval))
            else:
                m = first.month - 1 + k * self.interval
                y, mo = first.year + m // 12, m % 12 + 1
                day = first.day
                while True:
                    try:
                        out.append(date(y, mo, day))
                        break
                    except ValueError:
                        day -= 1
        return out


def _run_from(tokens: list[Token], i: int):
    state, best = "S0", None
    wd, interval = None, 1
    for j in range(i, len(tokens)):
        cls = token_class(tokens[j])
        nxt = DELTA.get((state, cls))
        if nxt is None:
            break
        if cls == "WEEKDAY":
            wd = WEEKDAYS[tokens[j].text]
        if cls == "NUM":
            interval = _num(tokens[j])
        if tokens[j].text == "quincenal":
            interval = 2
        state = nxt
        if state in ACCEPT:
            best = (j, ACCEPT[state], interval, wd)
    return best


_COUNT_UNITS = {"semanas": 7, "semana": 7, "meses": 30, "mes": 30, "dias": 1, "dia": 1}


def detect_recurrence(tokens: list[Token]) -> Recurrence | None:
    """Devuelve la recurrencia más larga encontrada (o None)."""
    best = None
    for i in range(len(tokens)):
        r = _run_from(tokens, i)
        if r and (best is None or (r[0] - i) > (best[0] - best[4])):
            best = (*r, i)
    if not best:
        return None
    j, freq, interval, wd, i = best
    rec = Recurrence(freq, interval, wd, raw=" ".join(t.text for t in tokens[i:j + 1]))
    # "por 4 semanas", "durante 3 meses", "6 veces"
    for k in range(len(tokens) - 2):
        a, b, c = tokens[k], tokens[k + 1], tokens[k + 2]
        if a.text in ("por", "durante") and token_class(b) == "NUM" and c.text in _COUNT_UNITS:
            n, unit_days = _num(b), _COUNT_UNITS[c.text]
            span_days = n * unit_days
            step = {"daily": 1, "weekly": 7, "monthly": 30}[freq] * interval
            rec.count = max(1, span_days // step)
        if token_class(a) == "NUM" and b.text == "veces":
            rec.count = _num(a)
    return rec
