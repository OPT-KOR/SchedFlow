"""Palabra de activación («Jarvis»): detecta el nombre del asistente en lo que transcribió Whisper.

Whisper escribe la pronunciación en español: «Jarvis» llega como «Carbis», «Garvis», «hardis»… Por eso se compara
una forma FONÉTICA (j/g/c/k/h iniciales → j, b → v, d → r) con distancia de edición ≤ 1, sólo en las primeras
palabras de la frase (el nombre se dice al inicio: «Jarvis, …» / «Oye Jarvis, …»).
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

_PREFIXES = {"oye", "hey", "ey", "hola", "ok", "okay", "este", "a", "ah", "eh", "oiga", "disculpa", "perdon"}


def _plain(w: str) -> str:
    w = unicodedata.normalize("NFKD", w.lower())
    return "".join(c for c in w if not unicodedata.combining(c) and c.isalpha())


def phonetic(w: str) -> str:
    w = _plain(w)
    w = re.sub(r"^(?:ch|[jgckhy])", "j", w)   # Jarvis/Garvis/Carbis/Harvis/Charvis/Yarvis → j…
    return w.replace("b", "v").replace("d", "r").replace("z", "s")


def _dist(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


@dataclass
class WakeResult:
    found: bool
    rest: str          # la petición sin el nombre («Jarvis, agenda un corte» → «agenda un corte»)


class WakeWord:
    def __init__(self, name: str = "Jarvis", max_pos: int = 3) -> None:
        self.name, self.max_pos = name, max_pos
        self.key = phonetic(name)
        self.tol = 0 if len(self.key) <= 3 else 1

    def matches(self, word: str) -> bool:
        p = phonetic(word)
        return bool(p) and abs(len(p) - len(self.key)) <= self.tol and _dist(p, self.key) <= self.tol

    def detect(self, text: str) -> WakeResult:
        words = text.split()
        for i, w in enumerate(words[: self.max_pos + 1]):
            if self.matches(w):
                if all(_plain(x) in _PREFIXES for x in words[:i]):
                    rest = " ".join(words[i + 1:]).lstrip(",.;:!¡ ").strip()
                    return WakeResult(True, rest)
        return WakeResult(False, text.strip())

    def whisper_prompt(self) -> str:
        """Sesgo para Whisper: con el nombre en el prompt lo escribe bien (probado: 6/6 «Jarvis»)."""
        n = self.name
        return f"{n} es el asistente de citas. {n}, agenda una cita. Oye {n}."
