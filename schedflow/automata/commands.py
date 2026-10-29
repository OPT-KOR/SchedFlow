"""Gramática libre de contexto para comandos con barra, con parser descendente recursivo.

    comando  → '/' nombre
    nombre   → 'tarea' TEXTO [ '@' TEXTO ]
             | 'tareas' | 'citas' | 'ayuda' | 'reset' | 'estado' | 'estado' ID ESTADO
    ID       → ['#'] DIGITO+          ESTADO → PALABRA
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .text import normalize

_TOKEN = re.compile(r"\s*(?:(?P<SLASH>/)|(?P<AT>@)|(?P<HASH>#)|(?P<NUM>\d+)|(?P<WORD>[^\s@#/]+))")


@dataclass
class Command:
    name: str                     # tarea | tareas | citas | ayuda | reset | estado
    title: str | None = None
    due_text: str | None = None
    task_id: int | None = None
    target_state: str | None = None


class CommandError(ValueError):
    pass


class CommandParser:
    NAMES = {"tarea", "tareas", "citas", "ayuda", "reset", "estado"}

    def __init__(self, text: str):
        self.text = text.strip()

    def parse(self) -> Command:
        if not self.text.startswith("/"):
            raise CommandError("no_es_comando")
        m = re.match(r"/(\w+)\s*(.*)$", self.text, re.S)
        if not m:
            raise CommandError("comando_vacio")
        name, rest = normalize(m.group(1)), m.group(2).strip()
        if name not in self.NAMES:
            raise CommandError(f"comando_desconocido:{name}")
        if name in ("tareas", "citas", "ayuda", "reset"):
            if rest:
                raise CommandError(f"sobran_argumentos:{name}")
            return Command(name)
        if name == "tarea":
            return self._tarea(rest)
        return self._estado(rest)

    def _tarea(self, rest: str) -> Command:
        if not rest:
            raise CommandError("falta_titulo")
        title, _, due = rest.partition("@")
        title, due = title.strip(), due.strip()
        if not title:
            raise CommandError("falta_titulo")
        return Command("tarea", title=title, due_text=due or None)

    def _estado(self, rest: str) -> Command:
        toks = [m.lastgroup and m.group().strip() for m in _TOKEN.finditer(rest)]
        toks = [t for t in toks if t]
        if toks and toks[0] == "#":
            toks = toks[1:]
        if len(toks) < 2 or not toks[0].isdigit():
            raise CommandError("uso:/estado <id> <estado>")
        return Command("estado", task_id=int(toks[0]), target_state="_".join(normalize(t) for t in toks[1:]))


def parse_command(text: str) -> Command:
    return CommandParser(text).parse()
