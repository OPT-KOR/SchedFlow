"""Texto de pantalla → texto para decir en voz alta (español de México).

Las respuestas de Jarvis están pensadas para leerse: «1) Corte (30 min, $150)», «9:00 - 9:30», «lun 08/12»,
«demo@correo.com», «[En progreso]». Un TTS las pronuncia carácter por carácter («treinta min guion…»). Este
módulo las reescribe con reglas fijas (sin LLM: no agrega latencia y no puede inventar datos):

    «1) Corte (30 min, $150)»   → «1, Corte, 30 minutos, 150 pesos»
    «9:00 - 9:30 am»            → «9 a 9 y media de la mañana»
    «lun 08/12»                 → «lunes 8 de diciembre»
    «demo@correo.com»           → «demo arroba correo punto com»
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date

MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre"]
DIAS_ABREV = {"lun": "lunes", "mar": "martes", "mie": "miércoles", "mié": "miércoles", "jue": "jueves",
              "vie": "viernes", "sab": "sábado", "sáb": "sábado", "dom": "domingo"}
ESTADOS = {"TODO": "por hacer", "IN_PROGRESS": "en progreso", "REVIEW": "en revisión", "DONE": "hecha"}
_MIN = {0: "", 15: " y cuarto", 30: " y media"}
_EMOJI_OK = set("¿¡«»")


# ------------------------------------------------------------------------------------------------ horas
def _hora(h: int, m: int, ap: str) -> str:
    """(11, 0, "am") → «11 de la mañana»; (14, 30, "") → «2 y media de la tarde»; (9, 0, "") → «9»."""
    if not ap and h > 12:
        h, ap = h - 12, "p"
    elif not ap and h == 0:
        h, ap = 12, "a"
    hh = "una" if h == 1 else str(h)                 # «la una», no «la uno»
    mins = _MIN.get(m, f" y {m}")
    if not ap:
        return f"{hh}{mins}"
    if ap.startswith("a"):
        part = "de la madrugada" if h < 6 or h == 12 else "de la mañana"
    else:
        part = "del mediodía" if h == 12 else ("de la tarde" if h < 7 else "de la noche")
    return f"{hh}{mins} {part}"


_AP = r"(?:\s*([ap])\.?\s?m(?:\.(?=\s*[a-záéíóúñ\d]))?(?![a-záéíóúñ]))"
_RANGO_RE = re.compile(rf"\b(\d{{1,2}}):([0-5]\d){_AP}?\s*(?:-|–|—|a)\s*(\d{{1,2}})(?::([0-5]\d)){_AP}?(?![\d:])", re.I)
_HORA_RE = re.compile(rf"\b(\d{{1,2}}):([0-5]\d){_AP}?(?![\d:])|\b(\d{{1,2}}){_AP}(?![\d:])", re.I)


def _rango(mt: re.Match) -> str:
    h1, m1, a1, h2, m2, a2 = mt.groups()
    a1, a2 = (a1 or "").lower(), (a2 or "").lower()
    a2 = a2 or a1
    if a1 == a2 and a1:                              # «9:00 - 9:30 am» → «9 a 9 y media de la mañana»
        fin = _hora(int(h2), int(m2), a2)
        return f"{_hora(int(h1), int(m1), '')} a {fin}"
    return f"{_hora(int(h1), int(m1), a1)} a {_hora(int(h2), int(m2), a2)}"


def _una_hora(mt: re.Match) -> str:
    if mt.group(1):
        return _hora(int(mt.group(1)), int(mt.group(2)), (mt.group(3) or "").lower())
    return _hora(int(mt.group(4)), 0, mt.group(5).lower())


# ------------------------------------------------------------------------------------------------ fechas
def _fecha(d: int, m: int, y: int | None, hoy: date) -> str:
    s = f"{d} de {MESES[m - 1]}"
    return s + (f" de {y}" if y and y != hoy.year else "")


def _fechas(t: str, hoy: date) -> str:
    def iso(mt):
        y, m, d = int(mt.group(2)), int(mt.group(3)), int(mt.group(4))
        if not (1 <= m <= 12 and 1 <= d <= 31):
            return mt.group(0)
        return ("para el " if mt.group(1) else "") + _fecha(d, m, y, hoy)

    def dmy(mt):
        d, m, y = int(mt.group(1)), int(mt.group(2)), mt.group(3)
        if not (1 <= m <= 12 and 1 <= d <= 31):
            return mt.group(0)
        y = int(y) + (2000 if len(y) == 2 else 0) if y else None
        return _fecha(d, m, y, hoy)

    t = re.sub(r"(@\s?)?\b(\d{4})-(\d{2})-(\d{2})\b", iso, t)                  # 2026-12-10, @2026-12-10
    t = re.sub(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{4}|\d{2}))?\b", dmy, t)          # 10/12/2026, 08/12
    abrev = "|".join(DIAS_ABREV)
    return re.sub(rf"\b({abrev})\.?(?=\s+\d)", lambda mt: DIAS_ABREV[mt.group(1).lower()], t, flags=re.I)


# ------------------------------------------------------------------------------------------------ otros
def _correo(mt: re.Match) -> str:
    u, dom = mt.group(1), mt.group(2)
    u = u.replace(".", " punto ").replace("_", " guion bajo ").replace("-", " guion ")
    return f"{u} arroba {dom.replace('.', ' punto ')}"


def _telefono(mt: re.Match) -> str:
    d = mt.group(0)                                   # 5512345678 → «55, 12, 34, 56, 78»
    return ", ".join(d[i:i + 2] for i in range(0, 10, 2))


def _sin_emojis(t: str) -> str:
    return "".join(c for c in t if c in _EMOJI_OK or unicodedata.category(c) not in ("So", "Sk", "Cs", "Co")
                   and c not in "️‍")


def _renglones(t: str) -> str:
    """Cada renglón se vuelve una frase; un renglón que termina en «:» introduce al siguiente."""
    out = []
    for ln in (x.strip(" \t•·-*") for x in t.splitlines()):
        if not ln:
            continue
        if out and not re.search(r"[.!?…:,;]$", out[-1]):
            out[-1] += "."
        out.append(ln)
    return " ".join(out)


def para_hablar(text: str, hoy: date | None = None) -> str:
    """Reescribe una respuesta de pantalla para que suene natural dicha en voz alta."""
    hoy = hoy or date.today()
    t = _sin_emojis(text)
    t = re.sub(r"[*_`]{1,3}([^*_`\n]+)[*_`]{1,3}", r"\1", t)                   # **negritas**, `código`
    t = re.sub(r"[«»\"“”]", "", t)
    t = re.sub(r"\((?:sí/no|si/no)\)", "", t, flags=re.I)
    t = re.sub(r"\b([\w.+-]+)@([a-z0-9-]+(?:\.[a-z0-9-]+)+)\b", _correo, t, flags=re.I)
    t = _fechas(t, hoy)
    t = _RANGO_RE.sub(_rango, t)
    t = _HORA_RE.sub(_una_hora, t)
    t = re.sub(r"\$\s?(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{2}))?",
               lambda mt: mt.group(1).replace(",", "") + " pesos" + (f" con {int(mt.group(2))} centavos"
                                                                     if mt.group(2) and int(mt.group(2)) else ""), t)
    # sólo la abreviatura se come su punto («30 min.»); en «30 minutos.» el punto cierra la frase y se queda
    t = re.sub(r"\b1\s?(?:mins?\b\.?(?!\s*[A-ZÁÉÍÓÚ¿¡])|minutos?\b)", "1 minuto", t)
    t = re.sub(r"\b(\d+)\s?(?:mins?\b\.?(?!\s*[A-ZÁÉÍÓÚ¿¡])|minutos?\b)", r"\1 minutos", t)
    t = re.sub(r"\b1\s?(?:h|hr|hrs)\b\.?", "1 hora", t)
    t = re.sub(r"\b(\d+)\s?(?:h|hr|hrs)\b\.?", r"\1 horas", t)
    t = re.sub(r"\b(\d+)\s?[-–—]\s?(\d+)(?=\s?(?:minutos|horas|pesos|días)\b)", r"de \1 a \2", t)   # «10-30 min»
    t = re.sub(r"(\d)\s?%", r"\1 por ciento", t)
    t = re.sub(r"(?<!\d)\d{10}(?!\d)", _telefono, t)
    t = re.sub(r"#\s?(\d+)", r"número \1", t)
    t = re.sub(r"\b(" + "|".join(ESTADOS) + r")\b", lambda mt: ESTADOS[mt.group(1)], t)
    t = re.sub(r"(?:^|(?<=[\s:;,(]))(\d{1,2})[).]\s+(?=\D)", r"\1, ", t, flags=re.M)   # «1) Corte» → «1, Corte»
    t = re.sub(r"(?<![\w/])/([a-z]+)", r"\1", t)                               # comandos: «/tareas» → «tareas»
    t = re.sub(r"\b(\w+)/(\w+)\b", r"\1 o \2", t)                              # «sí/no», «y/o»
    t = _renglones(t)
    t = re.sub(r"\blas una\b", "la una", t)
    t = re.sub(r"\s*(?:→|=>|->)\s*", " a ", t)
    t = re.sub(r"\s+[—–-]\s+|\s*[·•|]\s*", ", ", t)                            # separadores visuales → pausa corta
    t = re.sub(r"\s*[(\[{]\s*", ", ", t)
    t = re.sub(r"\s*[)\]}]\s*", ", ", t)
    t = t.replace("…", ".").replace("@", " arroba ").replace("&", " y ").replace("+", " más ")
    t = re.sub(r"(\w)-(\w)", r"\1 \2", t)                                       # guiones sueltos entre palabras
    # limpieza de puntuación que quedó amontonada
    t = re.sub(r"\s+", " ", t)
    t = re.sub(r"\s+([,.;:!?])", r"\1", t)
    t = re.sub(r",\s*([;:])", r"\1", t)                                         # «),;» → «;» (gana la pausa larga)
    t = re.sub(r"([,;:])(?:\s*[,;:])+", r"\1", t)
    t = re.sub(r"[,;:]\s*([.!?])", r"\1", t)
    t = re.sub(r"([.!?])\s*[,;:]", r"\1", t)
    t = re.sub(r"\.(?:\s*\.)+", ".", t)
    t = re.sub(r"(^|[.!?¿¡]\s*)[,;:]\s*", r"\1", t)
    return t.strip(" ,;:")


def frases(text: str, primera: int = 160, resto: int = 360) -> list[str]:
    """Agrupa frases completas en trozos para sintetizar por partes sin cortar la entonación a media frase.

    El primer trozo es corto (para empezar a hablar pronto): no se le juntan más frases si pasa de `primera`, aunque
    la primera frase sola sí puede ser más larga. Los siguientes juntan varias frases. Sólo se corta dentro de una
    frase si ésta, sola, rebasa `resto` (y entonces en una coma)."""
    out: list[str] = []
    cur = ""
    for s in (x.strip() for x in re.split(r"(?<=[.!?])\s+", text)):
        if not s:
            continue
        lim = primera if not out else resto
        if cur and len(cur) + 1 + len(s) > lim:
            out.append(cur)
            cur, lim = "", resto
        cur = f"{cur} {s}".strip()
        lim = max(lim, resto)            # `primera` sólo decide cuántas frases juntar: una frase se corta sólo si rebasa `resto`
        while len(cur) > lim:
            cut = cur.rfind(", ", 0, lim)
            cut = cut + 1 if cut > lim // 3 else (cur.rfind(" ", 0, lim) if cur.rfind(" ", 0, lim) > 0 else lim)
            out.append(cur[:cut].strip(" ,"))
            cur = cur[cut:].strip(" ,")
    if cur:
        out.append(cur)
    return out
