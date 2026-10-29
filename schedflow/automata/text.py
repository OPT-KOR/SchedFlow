"""Normalización de texto: minúsculas, sin acentos, sin puntuación ruidosa."""
from __future__ import annotations

import re
import unicodedata


def strip_accents(s: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn"
    )


def normalize(text: str) -> str:
    """Minúsculas, sin acentos, 'a.m./p.m.' -> 'am/pm', espacios colapsados."""
    t = strip_accents(text.lower())
    t = re.sub(r"\b([ap])\s?\.\s?m(?:\.|\b)", r"\1m", t)
    return re.sub(r"\s+", " ", t).strip()


def words_only(text: str) -> str:
    """Sólo [a-z0-9] separados por un espacio (para comparar con patrones)."""
    return re.sub(r"[^a-z0-9]+", " ", normalize(text)).strip()
