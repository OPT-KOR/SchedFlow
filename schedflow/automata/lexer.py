"""Analizador léxico: convierte el texto normalizado en una secuencia de tokens.

Cada token se define con una expresión regular (lenguaje regular); el orden de la
especificación resuelve los empates (la primera que coincide gana, estilo flex).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .formats import NAME_RE
from .text import normalize

TOKEN_SPEC: list[tuple[str, str]] = [
    ("EMAIL", r"[a-z0-9._%+\-]+@[a-z0-9\-]+(?:\.[a-z0-9\-]+)+"),
    ("FECHA_ISO", r"\d{4}-\d{2}-\d{2}"),
    ("HORA_COLON", r"\d{1,2}:\d{2}(?:\s?(?:am|pm)\b)?"),
    ("TEL", r"(?<!\d)(?:\+?52[ \-]?)?(?:\d{10}|\d{2}[ \-]\d{4}[ \-]\d{4})(?!\d)"),
    ("FECHA_NUM", r"\d{1,2}[/\-]\d{1,2}(?:[/\-]\d{2,4})?"),
    ("HORA_AMPM", r"\d{1,2}\s?(?:am|pm)\b"),
    ("NUM", r"\d+"),
    ("WORD", r"[a-z]+"),
    ("ESP", r"\s+"),
    ("OTRO", r"\S"),
]
MASTER = re.compile("|".join(f"(?P<{n}>{p})" for n, p in TOKEN_SPEC))


@dataclass(frozen=True)
class Token:
    kind: str
    text: str
    pos: int


def tokenize(text: str) -> list[Token]:
    t = normalize(text)
    out: list[Token] = []
    for m in MASTER.finditer(t):
        kind = m.lastgroup or "OTRO"
        if kind == "ESP":
            continue
        out.append(Token(kind, m.group(), m.start()))
    return out


def find_all(tokens: list[Token], kind: str) -> list[str]:
    return [t.text for t in tokens if t.kind == kind]


_NAME_INTRO = re.compile(
    r"(?i:me llamo|mi nombre es|soy|a nombre de)\s+"
    r"([A-Za-zÁÉÍÓÚÜÑáéíóúüñ]+(?:\s+[A-ZÁÉÍÓÚÑ][a-záéíóúüñ]+){0,3})"
)


_NOT_A_NAME = {"mi", "mis", "su", "sus", "tu", "un", "una", "el", "la", "los", "las", "este", "esta", "ese", "esa",
               "alguien", "quien", "nadie", "otra", "otro", "persona", "senor", "senora", "jefe", "jefa", "esposo",
               "esposa", "hijo", "hija", "mama", "papa", "amigo", "amiga", "cliente", "nombre"}
_PROPER = re.compile(r"\b([A-ZÁÉÍÓÚÑ][a-záéíóúüñ]+(?:\s+(?:de\s+(?:la\s+|los\s+)?)?[A-ZÁÉÍÓÚÑ][a-záéíóúüñ]+){0,3})")


def name_in_text(original_text: str) -> str | None:
    """El último nombre propio (palabras con mayúscula) del texto: «pues el mío, Haziel» → «Haziel»."""
    hits = [h for h in _PROPER.findall(original_text) if normalize(h.split()[0]) not in _NOT_A_NAME | {"jarvis", "pues",
                                                                                                    "oye", "si", "no"}]
    return hits[-1] if hits else None


def extract_name(original_text: str) -> str | None:
    """'me llamo Ana López' → 'Ana López'. Usa el texto original (conserva mayúsculas).
    «a nombre de mi jefe, Carlos Pérez» → 'Carlos Pérez' (tras «mi jefe» viene el nombre propio)."""
    m = _NAME_INTRO.search(original_text)
    if not m:
        return None
    cand = re.sub(r"\s+", " ", m.group(1)).strip()
    if normalize(cand.split()[0]) in _NOT_A_NAME:
        return name_in_text(original_text[m.start(1):])
    return cand if NAME_RE.match(cand) else None
