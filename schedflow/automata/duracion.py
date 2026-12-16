"""Duración aproximada de una cita en lenguaje natural → minutos.
«una hora» 60 · «hora y media» 90 · «media hora» 30 · «2 horas y media» 150 · «45 minutos» 45 · «un cuarto de hora» 15.
Recibe texto ya normalizado (minúsculas, sin acentos). «en dos horas» / «dentro de una hora» NO es duración (es cuándo).
"""
from __future__ import annotations

import re

_NUM = {"un": 1, "una": 1, "uno": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7, "ocho": 8,
        "nueve": 9, "diez": 10, "once": 11, "doce": 12, "quince": 15, "veinte": 20, "treinta": 30,
        "cuarenta": 40, "cuarenta y cinco": 45, "noventa": 90, "cincuenta": 50, "sesenta": 60, "ciento veinte": 120}
_N = r"(\d{1,3}(?:[.,]5)?|cuarenta y cinco|ciento veinte|" + "|".join(sorted(_NUM, key=len, reverse=True)) + r")"
_NO_ES = r"(?<!\ben )(?<!\bdentro de )(?<!\bhace )"           # «en dos horas» = dentro de dos horas: es una hora, no duración

_PATRONES = [
    (re.compile(r"\btres cuartos de hora\b"), lambda m: 45),
    (re.compile(r"\b(?:un|1) cuarto de hora\b"), lambda m: 15),
    (re.compile(_NO_ES + r"\b(?:una |1 )?hora y (?:media|cuarto|tres cuartos)\b"),
     lambda m: 60 + {"media": 30, "cuarto": 15, "tres cuartos": 45}[m.group(0).split(" y ", 1)[1]]),
    (re.compile(_NO_ES + r"\b" + _N + r" horas? y (media|cuarto)\b"),
     lambda m: _num(m.group(1)) * 60 + (30 if m.group(2) == "media" else 15)),
    (re.compile(r"\bmedia hora\b"), lambda m: 30),
    (re.compile(_NO_ES + r"\b" + _N + r" (?:horas?|hrs?|h)\b"), lambda m: round(_num(m.group(1)) * 60)),
    (re.compile(_NO_ES + r"\b" + _N + r" (?:minutos?|mins?)\b"), lambda m: round(_num(m.group(1)))),
    (re.compile(_NO_ES + r"\b(?:una|la) hora\b(?! de\b)"), lambda m: 60),   # «dura una hora» (no «la hora de la cita»)
]
# «no sé», «lo normal»…: se usa la duración típica del tipo de cita
NO_SE_RE = re.compile(r"\b(?:no (?:se|lo se|tengo idea|estoy segur[oa])|lo (?:normal|de siempre|usual|que sea)|"
                      r"da igual|como sea|cualquiera|lo que dure|normal|depende)\b")
# hay que oír alguna de estas para tomar una duración fuera de la pregunta («agenda una reunión de 2 horas…»)
_CONTEXTO = re.compile(r"\b(?:dur\w*|de|por|como|unas?|aprox\w*|mas o menos|casi)\s+(?:\w+\s+){0,2}?"
                       r"(?:\d|un|una|dos|tres|cuatro|cinco|seis|media|hora|quince|veinte|treinta|cuarenta|noventa)")


def _num(t: str) -> float:
    t = t.replace(",", ".")
    return float(t) if t[0].isdigit() else _NUM[t]


def parse_duracion(norm: str, preguntada: bool = False) -> int | None:
    """Minutos (5…720) o None. `preguntada`: es la respuesta a «¿cuánto dura?», así que basta «una hora»;
    si no, hace falta un indicio («de 2 horas», «dura…», «por una hora») para no confundir otras frases."""
    for rx, f in _PATRONES:
        m = rx.search(norm)
        if not m:
            continue
        if not preguntada and not _CONTEXTO.search(norm[max(0, m.start() - 25): m.end()]):
            continue
        v = f(m)
        return v if 5 <= v <= 720 else None
    return None


# La misma duración sobre el texto ORIGINAL (con acentos y mayúsculas), con su «de/por/que dura…» delante:
# se quita antes de sacar el motivo («reunión de 2 horas con Ana» → motivo «con Ana», no «de 2 horas»).
_CANT = (r"(?:\d{1,3}(?:[.,]5)?|un|una|dos|tres|cuatro|cinco|seis|siete|ocho|diez|doce|quince|veinte|treinta|"
         r"cuarenta(?:\s+y\s+cinco)?|noventa)")
DUR_TXT_RE = re.compile(
    r"(?i)\s*(?:\b(?:de|por|durante|que\s+dur\w*|dur\w*)\s+)?(?:(?:unas?|como|aprox\w*|m[aá]s\s+o\s+menos)\s+)*"
    r"(?:tres\s+cuartos\s+de\s+hora|(?:un|1)\s+cuarto\s+de\s+hora|media\s+hora|(?:una\s+|1\s+)?hora\s+y\s+(?:media|cuarto)"
    r"|" + _CANT + r"\s+(?:horas?|hrs?|minutos?|mins?)(?:\s+y\s+(?:media|cuarto))?)\b")


def quitar_duracion(texto: str) -> str:
    """El texto sin la frase de duración, sólo si de verdad habla de cuánto dura (si no, igual)."""
    from .text import normalize
    if parse_duracion(normalize(texto)) is None:
        return texto
    return re.sub(r"\s+", " ", DUR_TXT_RE.sub(" ", texto)).strip()
