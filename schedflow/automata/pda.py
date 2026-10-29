"""Autómata de pila (PDA) + analizador descendente recursivo para la salida del LLM.

1. El PDA verifica el balanceo de llaves/corchetes/comillas (lenguaje libre de contexto
   que un AFD no puede reconocer) y extrae el primer objeto JSON de un texto con ruido
   (```json ... ``` o prosa alrededor).
2. Un parser recursivo descendente de la gramática JSON construye el objeto.
3. Un validador por expresiones regulares comprueba el esquema campo por campo.
Si algo falla, la salida del modelo se descarta: nunca llega a una herramienta.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

OPEN = {"{": "}", "[": "]"}
CLOSE = set(OPEN.values())


@dataclass
class BalanceResult:
    ok: bool
    start: int = -1
    end: int = -1            # índice exclusivo
    max_depth: int = 0
    error: str = ""


def extract_first_json(text: str) -> BalanceResult:
    """PDA determinista. Estados: FUERA / DENTRO / EN_CADENA / ESCAPE. Pila de cierres esperados."""
    start = text.find("{")
    if start < 0:
        return BalanceResult(False, error="sin_objeto")
    stack: list[str] = []
    in_str = esc = False
    depth_max = 0
    for i in range(start, len(text)):
        c = text[i]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
            continue
        if c == '"':
            in_str = True
        elif c in OPEN:
            stack.append(OPEN[c])
            depth_max = max(depth_max, len(stack))
        elif c in CLOSE:
            if not stack or stack.pop() != c:
                return BalanceResult(False, start, i, depth_max, "cierre_inesperado")
            if not stack:
                return BalanceResult(True, start, i + 1, depth_max)
    return BalanceResult(False, start, len(text), depth_max, "truncado" if stack or in_str else "sin_cierre")


class ParseError(ValueError):
    def __init__(self, msg: str, pos: int):
        super().__init__(f"{msg} @ {pos}")
        self.msg, self.pos = msg, pos


_NUM_RE = re.compile(r"-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?")
_WS = " \t\r\n"
_ESC = {'"': '"', "\\": "\\", "/": "/", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t"}


class JSONParser:
    """Gramática:  value → object | array | string | number | true | false | null
                   object → '{' [pair (',' pair)*] '}'     pair → string ':' value
                   array  → '[' [value (',' value)*] ']'"""

    MAX_DEPTH = 20

    def __init__(self, s: str):
        self.s, self.i = s, 0

    def parse(self) -> Any:
        v = self.value(0)
        self.ws()
        if self.i != len(self.s):
            raise ParseError("basura_al_final", self.i)
        return v

    def ws(self) -> None:
        while self.i < len(self.s) and self.s[self.i] in _WS:
            self.i += 1

    def expect(self, ch: str) -> None:
        self.ws()
        if self.i >= len(self.s) or self.s[self.i] != ch:
            raise ParseError(f"se_esperaba_{ch}", self.i)
        self.i += 1

    def value(self, depth: int) -> Any:
        if depth > self.MAX_DEPTH:
            raise ParseError("demasiada_profundidad", self.i)
        self.ws()
        if self.i >= len(self.s):
            raise ParseError("fin_inesperado", self.i)
        c = self.s[self.i]
        if c == "{":
            return self.obj(depth)
        if c == "[":
            return self.arr(depth)
        if c == '"':
            return self.string()
        for lit, val in (("true", True), ("false", False), ("null", None)):
            if self.s.startswith(lit, self.i):
                self.i += len(lit)
                return val
        m = _NUM_RE.match(self.s, self.i)
        if m:
            self.i = m.end()
            txt = m.group()
            return float(txt) if any(k in txt for k in ".eE") else int(txt)
        raise ParseError("valor_invalido", self.i)

    def obj(self, depth: int) -> dict:
        self.expect("{")
        out: dict[str, Any] = {}
        self.ws()
        if self.s[self.i:self.i + 1] == "}":
            self.i += 1
            return out
        while True:
            self.ws()
            k = self.string()
            self.expect(":")
            out[k] = self.value(depth + 1)
            self.ws()
            c = self.s[self.i:self.i + 1]
            if c == ",":
                self.i += 1
                continue
            if c == "}":
                self.i += 1
                return out
            raise ParseError("se_esperaba_coma_o_llave", self.i)

    def arr(self, depth: int) -> list:
        self.expect("[")
        out: list[Any] = []
        self.ws()
        if self.s[self.i:self.i + 1] == "]":
            self.i += 1
            return out
        while True:
            out.append(self.value(depth + 1))
            self.ws()
            c = self.s[self.i:self.i + 1]
            if c == ",":
                self.i += 1
                continue
            if c == "]":
                self.i += 1
                return out
            raise ParseError("se_esperaba_coma_o_corchete", self.i)

    def string(self) -> str:
        self.ws()
        if self.s[self.i:self.i + 1] != '"':
            raise ParseError("se_esperaba_cadena", self.i)
        self.i += 1
        buf: list[str] = []
        while self.i < len(self.s):
            c = self.s[self.i]
            if c == '"':
                self.i += 1
                return "".join(buf)
            if c == "\\":
                self.i += 1
                e = self.s[self.i:self.i + 1]
                if e == "u":
                    hx = self.s[self.i + 1:self.i + 5]
                    if not re.fullmatch(r"[0-9a-fA-F]{4}", hx):
                        raise ParseError("unicode_invalido", self.i)
                    buf.append(chr(int(hx, 16)))
                    self.i += 5
                    continue
                if e not in _ESC:
                    raise ParseError("escape_invalido", self.i)
                buf.append(_ESC[e])
                self.i += 1
                continue
            if ord(c) < 0x20:
                raise ParseError("control_en_cadena", self.i)
            buf.append(c)
            self.i += 1
        raise ParseError("cadena_sin_cerrar", self.i)


def parse_llm_json(text: str) -> tuple[dict | None, str]:
    """Texto del LLM → (objeto, error). error == '' si todo bien."""
    bal = extract_first_json(text or "")
    if not bal.ok:
        return None, f"pda:{bal.error}"
    try:
        obj = JSONParser(text[bal.start:bal.end]).parse()
    except ParseError as e:
        return None, f"json:{e.msg}"
    if not isinstance(obj, dict):
        return None, "json:no_es_objeto"
    return obj, ""


_NULLISH = {"", "null", "none", "n/a", "na", "ninguno", "ninguna", "desconocido"}


def validate_schema(obj: dict, schema: dict[str, dict], required: tuple[str, ...] = ()) -> tuple[dict, list[str]]:
    """Valida campo por campo con regex/enum/tipo. Devuelve (limpio, errores).

    schema: {campo: {"type": "str"|"num", "enum": [...], "regex": "...", "max_len": n, "min":x,"max":y}}
    Los campos inválidos se descartan (None) y se listan en errores; los desconocidos se ignoran.
    """
    clean: dict[str, Any] = {}
    errors: list[str] = []
    for name, rule in schema.items():
        v = obj.get(name)
        if isinstance(v, str) and v.strip().lower() in _NULLISH:
            v = None
        if v is None:
            clean[name] = None
            if name in required:
                errors.append(f"{name}:faltante")
            continue
        typ = rule.get("type", "str")
        if typ == "num":
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                clean[name] = None
                errors.append(f"{name}:tipo")
                continue
            if not (rule.get("min", float("-inf")) <= v <= rule.get("max", float("inf"))):
                clean[name] = None
                errors.append(f"{name}:rango")
                continue
            clean[name] = float(v)
            continue
        if not isinstance(v, str):
            clean[name] = None
            errors.append(f"{name}:tipo")
            continue
        v = v.strip()
        if len(v) > rule.get("max_len", 120):
            clean[name] = None
            errors.append(f"{name}:largo")
            continue
        if "enum" in rule and v.upper() not in {e.upper() for e in rule["enum"]}:
            clean[name] = None
            errors.append(f"{name}:enum")
            continue
        if "regex" in rule and not re.fullmatch(rule["regex"], v):
            clean[name] = None
            errors.append(f"{name}:regex")
            continue
        clean[name] = v.upper() if "enum" in rule else v
    return clean, errors
