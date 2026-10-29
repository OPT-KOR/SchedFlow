"""AFN con transiciones ε y construcción de subconjuntos (AFN → AFD).

El AFN de una lista de palabras clave es  Σ* · ␣palabra␣ · Σ*  (para cada palabra).
La construcción de subconjuntos produce un AFD *determinista*: cada estado del AFD es
un conjunto de estados del AFN, y su "salida" (máquina de Moore) es el conjunto de
etiquetas cuyas palabras ya aparecieron. Con un solo recorrido del texto se sabe qué
patrones están presentes.

El AFD se construye de forma perezosa (sólo los estados alcanzables por el texto real)
y `explore()` lo enumera completo para generar la tabla de transiciones del reporte.
"""
from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass

from .text import words_only

ANY = "<ANY>"      # cualquier símbolo (incluye OTHER)
OTHER = "<OTHER>"  # símbolo fuera del alfabeto del autómata
EPS = ""           # transición ε


class NFA:
    def __init__(self) -> None:
        self._n = 0
        self.delta: dict[int, dict[str, set[int]]] = defaultdict(lambda: defaultdict(set))
        self.start = self.new_state()
        self.accept: dict[int, str] = {}  # estado -> etiqueta

    def new_state(self) -> int:
        s = self._n
        self._n += 1
        return s

    @property
    def n_states(self) -> int:
        return self._n

    def add(self, s: int, sym: str, t: int) -> None:
        self.delta[s][sym].add(t)

    def eps_closure(self, states) -> frozenset[int]:
        seen = set(states)
        stack = list(states)
        while stack:
            s = stack.pop()
            for t in self.delta[s].get(EPS, ()):
                if t not in seen:
                    seen.add(t)
                    stack.append(t)
        return frozenset(seen)

    def move(self, states, sym: str) -> set[int]:
        out: set[int] = set()
        for s in states:
            out |= self.delta[s].get(sym, set())
            out |= self.delta[s].get(ANY, set())
        return out

    def alphabet(self) -> set[str]:
        return {
            sym
            for d in self.delta.values()
            for sym in d
            if sym not in (EPS, ANY)
        }

    def to_dfa(self) -> "SubsetDFA":
        return SubsetDFA(self)


@dataclass
class DFATable:
    """Resultado de enumerar completamente un AFD (para documentación y pruebas)."""

    n_states: int
    symbols: list[str]
    table: dict[tuple[int, str], int]
    accepting: set[int]
    complete: bool

    def format(self, max_rows: int = 40) -> str:
        lines = ["estado | " + " | ".join(self.symbols) + " | acepta"]
        for i in range(min(self.n_states, max_rows)):
            row = [str(self.table.get((i, s), "-")) for s in self.symbols]
            lines.append(f"q{i} | " + " | ".join(row) + f" | {'sí' if i in self.accepting else ''}")
        if self.n_states > max_rows:
            lines.append(f"... ({self.n_states - max_rows} estados más)")
        return "\n".join(lines)


class SubsetDFA:
    """AFD obtenido del AFN por construcción de subconjuntos (perezosa)."""

    def __init__(self, nfa: NFA) -> None:
        self.nfa = nfa
        self.alphabet = frozenset(nfa.alphabet())
        self.start = nfa.eps_closure({nfa.start})
        self._cache: dict[tuple[frozenset[int], str], frozenset[int]] = {}

    def symbol(self, ch: str) -> str:
        return ch if ch in self.alphabet else OTHER

    def step(self, state: frozenset[int], sym: str) -> frozenset[int]:
        key = (state, sym)
        nxt = self._cache.get(key)
        if nxt is None:
            nxt = self.nfa.eps_closure(self.nfa.move(state, sym))
            self._cache[key] = nxt
        return nxt

    def run(self, text: str) -> frozenset[int]:
        s = self.start
        for ch in text:
            s = self.step(s, self.symbol(ch))
        return s

    def labels(self, state: frozenset[int]) -> set[str]:
        return {self.nfa.accept[q] for q in state if q in self.nfa.accept}

    def accepts(self, text: str) -> bool:
        return bool(self.labels(self.run(text)))

    def explore(self, limit: int = 5000) -> DFATable:
        symbols = sorted(self.alphabet) + [OTHER]
        index = {self.start: 0}
        queue = deque([self.start])
        table: dict[tuple[int, str], int] = {}
        complete = True
        while queue:
            s = queue.popleft()
            for sym in symbols:
                t = self.step(s, sym)
                if t not in index:
                    if len(index) >= limit:
                        complete = False
                        continue
                    index[t] = len(index)
                    queue.append(t)
                if t in index:
                    table[(index[s], sym)] = index[t]
        accepting = {i for st, i in index.items() if self.labels(st)}
        return DFATable(len(index), symbols, table, accepting, complete)


class KeywordMatcher:
    """Detecta, en un recorrido, qué patrones (palabras o frases) aparecen completos.

    patterns: {etiqueta: [patrón, ...]}. Los patrones se normalizan igual que el texto.
    """

    def __init__(self, patterns: dict[str, list[str]]) -> None:
        nfa = NFA()
        nfa.add(nfa.start, ANY, nfa.start)  # Σ* inicial
        self.patterns = {k: [words_only(p) for p in v] for k, v in patterns.items()}
        for label, pats in self.patterns.items():
            for p in pats:
                if not p:
                    continue
                cur = nfa.start
                for ch in f" {p} ":
                    nxt = nfa.new_state()
                    nfa.add(cur, ch, nxt)
                    cur = nxt
                nfa.accept[cur] = label
                nfa.add(cur, ANY, cur)  # Σ* final
        self.nfa = nfa
        self.dfa = nfa.to_dfa()

    def scan(self, text: str) -> set[str]:
        padded = f" {words_only(text)} "
        return self.dfa.labels(self.dfa.run(padded))

    def scan_trace(self, text: str) -> list[dict]:
        """Recorre el AFD y reporta en qué posición del texto cada etiqueta pasa a estar presente.

        Devuelve: [{"pos": i, "estado": n, "etiquetas_nuevas": [...]}], donde `estado` es el id del
        estado del AFD (conjunto de estados del AFN) visitado en ese punto.
        """
        padded = f" {words_only(text)} "
        ids: dict[frozenset[int], int] = {}
        state = self.dfa.start
        ids[state] = 0
        seen: set[str] = set()
        out: list[dict] = []
        for i, ch in enumerate(padded):
            state = self.dfa.step(state, self.dfa.symbol(ch))
            ids.setdefault(state, len(ids))
            new = self.dfa.labels(state) - seen
            if new:
                seen |= new
                out.append({"pos": i, "texto_hasta_aqui": padded[:i + 1].strip(), "estado": ids[state],
                            "etiquetas_nuevas": sorted(new)})
        return out
