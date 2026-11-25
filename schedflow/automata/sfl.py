"""SFL (SchedFlow Language): el lenguaje formal de las instrucciones que genera el LLM.

El LLM traduce la petición en lenguaje natural a UNA línea de SFL; esa línea pasa por:

  1. Análisis léxico  — expresiones regulares (TOKEN_SPEC) → tokens con categoría (ACCION, ENTIDAD, PARAMETRO…).
  2. Análisis sintáctico — un AFD cuya tabla se genera a partir de la gramática (COMANDOS). Acepta sólo si la
     cadena de tokens termina en un estado de aceptación; cualquier transición que no esté en la tabla es un
     error de sintaxis que dice en qué estado ocurrió y qué símbolos se esperaban.
  3. Construcción del AST (Instruccion) a partir de los valores consumidos en el recorrido.

¿Por qué alcanza un AFD? La gramática es REGULAR: cada comando es una concatenación fija de palabras clave con
parámetros opcionales en un orden fijo, y el lenguaje es la unión finita de esos comandos. Una gramática así es
lineal por la derecha y existe un AFD equivalente (lo construye `build_dfa`). El JSON de otros usos del LLM, que
sí anida, lo valida el autómata de pila de `pda.py`.

Gramática (BNF):
  <instruccion> ::= <consulta> | <accion> | <control>
  <consulta>    ::= CONSULTAR DISPONIBILIDAD [<p_servicio>] [<p_fecha>] [<p_franja>]
                  | CONSULTAR CITAS [<p_fecha>]
                  | LISTAR SERVICIOS
                  | LISTAR TAREAS
  <accion>      ::= AGENDAR CITA [<p_servicio>] [<p_fecha>] [<p_hora>] [<p_franja>]
                  | REPROGRAMAR CITA [ORIGEN <fecha>] [<p_fecha>] [<p_hora>]
                  | CANCELAR CITA [<p_fecha>]
                  | CREAR TAREA TITULO <cadena> [<p_fecha>]
  <control>     ::= ACLARAR ( ACCION | SERVICIO | FECHA )
                  | RECHAZAR ( FUERA_DE_ALCANCE | NO_PERMITIDO )
  <p_servicio>  ::= SERVICIO <cadena>         <p_fecha> ::= FECHA <fecha>
  <p_hora>      ::= HORA <hora>               <p_franja> ::= FRANJA ( MANANA | TARDE | NOCHE )
  <fecha>  ::= DIGITO{4} '-' DIGITO{2} '-' DIGITO{2}      <hora> ::= DIGITO{2} ':' DIGITO{2}
  <cadena> ::= '"' ( cualquier carácter salvo '"', '\\' o salto de línea | '\\' carácter ){1,80} '"'
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# ------------------------------------------------------------------ léxico
TOKEN_SPEC: list[tuple[str, str]] = [
    ("FECHA_V", r"\d{4}-\d{2}-\d{2}"),          # el orden importa: FECHA y HORA antes que cualquier número suelto
    ("HORA_V", r"\d{2}:\d{2}"),
    ("CADENA", r'"(?:[^"\\\n]|\\.)*"'),
    ("PALABRA", r"[A-Z][A-Z_]*"),
    ("ESP", r"[ \t]+"),
    ("ERROR", r"."),
]
_MASTER = re.compile("|".join(f"(?P<{n}>{p})" for n, p in TOKEN_SPEC))

ACCIONES = ("CONSULTAR", "LISTAR", "AGENDAR", "REPROGRAMAR", "CANCELAR", "CREAR", "ACLARAR", "RECHAZAR")
ENTIDADES = ("DISPONIBILIDAD", "CITAS", "CITA", "SERVICIOS", "TAREAS", "TAREA")
PARAMETROS = ("SERVICIO", "FECHA", "HORA", "FRANJA", "ORIGEN", "TITULO")
FRANJAS = ("MANANA", "TARDE", "NOCHE")
MOTIVOS = ("ACCION", "FUERA_DE_ALCANCE", "NO_PERMITIDO")          # ACLARAR SERVICIO/FECHA reutilizan PARAMETROS
CATEGORIA = {**{w: "ACCION" for w in ACCIONES}, **{w: "ENTIDAD" for w in ENTIDADES},
             **{w: "PARAMETRO" for w in PARAMETROS}, **{w: "FRANJA" for w in FRANJAS},
             **{w: "MOTIVO" for w in MOTIVOS}}
MAX_CADENA = 80


@dataclass(frozen=True)
class Tok:
    categoria: str     # ACCION | ENTIDAD | PARAMETRO | FRANJA | MOTIVO | FECHA | HORA | CADENA
    lexema: str        # texto tal cual
    valor: str         # valor limpio (cadena sin comillas)
    pos: int

    @property
    def simbolo(self) -> str:
        """Símbolo del alfabeto del AFD: la palabra clave misma, o la clase del valor (<fecha>, <hora>, <cadena>)."""
        return {"FECHA": "<fecha>", "HORA": "<hora>", "CADENA": "<cadena>"}.get(self.categoria, self.lexema)


class SFLError(ValueError):
    def __init__(self, fase: str, codigo: str, pos: int, detalle: str = "") -> None:
        super().__init__(f"{fase}:{codigo} @ {pos}" + (f" ({detalle})" if detalle else ""))
        self.fase, self.codigo, self.pos, self.detalle = fase, codigo, pos, detalle


def lex(texto: str) -> list[Tok]:
    """Analizador léxico. Lanza SFLError('lexico', …) ante un carácter o palabra que no pertenece al lenguaje."""
    out: list[Tok] = []
    for m in _MASTER.finditer(texto):
        kind, lx, pos = m.lastgroup or "ERROR", m.group(), m.start()
        if kind == "ESP":
            continue
        if kind == "ERROR":
            raise SFLError("lexico", "caracter_invalido", pos, repr(lx))
        if kind == "PALABRA":
            if lx not in CATEGORIA:
                raise SFLError("lexico", "palabra_desconocida", pos, lx)
            out.append(Tok(CATEGORIA[lx], lx, lx, pos))
        elif kind == "CADENA":
            val = re.sub(r"\\(.)", r"\1", lx[1:-1]).strip()
            if not val or len(val) > MAX_CADENA:
                raise SFLError("lexico", "cadena_vacia" if not val else "cadena_larga", pos)
            out.append(Tok("CADENA", lx, val, pos))
        else:
            out.append(Tok("FECHA" if kind == "FECHA_V" else "HORA", lx, lx, pos))
    if not out:
        raise SFLError("lexico", "instruccion_vacia", 0)
    return out


# ------------------------------------------------------------------ gramática
@dataclass(frozen=True)
class Param:
    nombre: str                       # clave en el AST
    clave: str | None                 # palabra clave que lo introduce (None = argumento posicional)
    valores: tuple[str, ...]          # símbolos aceptados como valor: ('<fecha>',) o ('MANANA','TARDE','NOCHE')
    requerido: bool = False


@dataclass(frozen=True)
class Comando:
    verbo: str
    entidad: str | None
    params: tuple[Param, ...]
    tipo: str                         # lectura | escritura | control
    herramienta: str | None           # herramienta del ToolRunner que acaba ejecutándose
    intencion: str | None             # Intent equivalente del AFD (para la verificación cruzada)
    confirma: bool = False            # la FSM exige «sí» antes de ejecutar

    @property
    def clave(self) -> str:
        return f"{self.verbo} {self.entidad}" if self.entidad else self.verbo


_SERV = Param("servicio", "SERVICIO", ("<cadena>",))
_FECHA = Param("fecha", "FECHA", ("<fecha>",))
_HORA = Param("hora", "HORA", ("<hora>",))
_FRANJA = Param("franja", "FRANJA", FRANJAS)

COMANDOS: tuple[Comando, ...] = (
    Comando("CONSULTAR", "DISPONIBILIDAD", (_SERV, _FECHA, _FRANJA), "lectura", "consultar_disponibilidad", "CONSULTAR_DISP"),
    Comando("CONSULTAR", "CITAS", (_FECHA,), "lectura", "listar_citas", "CONSULTAR_CITAS"),
    Comando("LISTAR", "SERVICIOS", (), "lectura", "listar_servicios", "INFO_SERVICIOS"),
    Comando("LISTAR", "TAREAS", (), "lectura", "listar_tareas", "LISTAR_TAREAS"),
    Comando("AGENDAR", "CITA", (_SERV, _FECHA, _HORA, _FRANJA), "escritura", "crear_cita", "AGENDAR", confirma=True),
    Comando("REPROGRAMAR", "CITA", (Param("origen", "ORIGEN", ("<fecha>",)), _FECHA, _HORA), "escritura",
            "reprogramar_cita", "REPROGRAMAR", confirma=True),
    Comando("CANCELAR", "CITA", (_FECHA,), "escritura", "cancelar_cita", "CANCELAR", confirma=True),
    # crear una tarea es de bajo riesgo (se puede borrar), igual que en el flujo conversacional: no pide «sí»
    Comando("CREAR", "TAREA", (Param("titulo", "TITULO", ("<cadena>",), requerido=True), _FECHA), "escritura",
            "crear_tarea", "TAREA"),
    Comando("ACLARAR", None, (Param("motivo", None, ("ACCION", "SERVICIO", "FECHA"), requerido=True),), "control", None, None),
    Comando("RECHAZAR", None, (Param("motivo", None, ("FUERA_DE_ALCANCE", "NO_PERMITIDO"), requerido=True),), "control",
            None, None),
)
POR_CLAVE = {c.clave: c for c in COMANDOS}


# ------------------------------------------------------------------ AFD generado desde la gramática
@dataclass
class AFD:
    inicial: str
    aceptacion: dict[str, Comando]                  # estado de aceptación → comando reconocido
    delta: dict[tuple[str, str], str]               # (estado, símbolo) → estado
    asigna: dict[tuple[str, str], tuple[str, str]]  # (estado, símbolo) → (comando, parámetro) cuando el símbolo es un valor
    etiqueta: dict[str, str]                        # q7 → «AGENDAR CITA · tras FECHA»

    @property
    def estados(self) -> list[str]:
        return sorted(self.etiqueta, key=lambda q: int(q[1:]))

    @property
    def alfabeto(self) -> list[str]:
        return sorted({s for _, s in self.delta})

    def esperados(self, q: str) -> list[str]:
        return sorted(s for (src, s) in self.delta if src == q)


def build_dfa(comandos: tuple[Comando, ...] = COMANDOS) -> AFD:
    """Construye el AFD equivalente a la gramática.

    Por comando con parámetros p1..pn en orden fijo, el estado Aj = «ya se consumió hasta pj» (A0 = tras la entidad).
    Desde Aj se puede saltar a cualquier pk (k > j) si todos los intermedios son opcionales:
        Aj --clave(pk)--> Kk --valor(pk)--> Ak        (o Aj --valor(pk)--> Ak si pk es posicional)
    Aj es de aceptación si todos los parámetros posteriores a j son opcionales. Como cada (estado, símbolo) tiene
    un único destino, el autómata es determinista por construcción (lo verifica `assert`).
    """
    names: dict[str, str] = {}
    labels: dict[str, str] = {}

    def q(label: str) -> str:
        if label not in names:
            names[label] = f"q{len(names)}"
            labels[names[label]] = label
        return names[label]

    start = q("inicio")
    delta: dict[tuple[str, str], str] = {}
    asigna: dict[tuple[str, str], tuple[str, str]] = {}
    acc: dict[str, Comando] = {}

    def add(src: str, sym: str, dst: str) -> None:
        assert delta.get((src, sym), dst) == dst, f"no determinista en ({src}, {sym})"
        delta[(src, sym)] = dst

    for c in comandos:
        v = q(f"{c.verbo} ·")
        add(start, c.verbo, v)
        base = q(f"{c.clave} ·") if c.entidad else v
        if c.entidad:
            add(v, c.entidad, base)
        a = [base] + [q(f"{c.clave} · tras {p.clave or p.nombre.upper()}") for p in c.params]
        for j in range(len(c.params) + 1):
            rest = c.params[j:]
            if all(not p.requerido for p in rest):
                acc[a[j]] = c
            for k in range(j, len(c.params)):
                p = c.params[k]
                if p.clave:
                    kq = q(f"{c.clave} · {p.clave} → ?")
                    add(a[j], p.clave, kq)
                    for val in p.valores:
                        add(kq, val, a[k + 1])
                        asigna[(kq, val)] = (c.clave, p.nombre)
                else:
                    for val in p.valores:
                        add(a[j], val, a[k + 1])
                        asigna[(a[j], val)] = (c.clave, p.nombre)
                if p.requerido:
                    break                      # no se puede saltar un parámetro obligatorio
    return AFD(start, acc, delta, asigna, labels)


DFA = build_dfa()


# ------------------------------------------------------------------ análisis completo
@dataclass
class Instruccion:
    comando: Comando
    params: dict[str, str] = field(default_factory=dict)

    def __str__(self) -> str:
        """Forma canónica (la que se registra en la bitácora)."""
        parts = [self.comando.verbo] + ([self.comando.entidad] if self.comando.entidad else [])
        for p in self.comando.params:
            v = self.params.get(p.nombre)
            if v is None:
                continue
            val = '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"' if "<cadena>" in p.valores else v
            parts += [p.clave, val] if p.clave else [val]
        return " ".join(parts)


@dataclass
class Analisis:
    ok: bool
    entrada: str
    tokens: list[Tok] = field(default_factory=list)
    recorrido: list[str] = field(default_factory=list)     # estados visitados: q0 → q1 → …
    instruccion: Instruccion | None = None
    error: SFLError | None = None
    esperados: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"entrada": self.entrada, "aceptada": self.ok,
                "tokens": [f"{t.categoria}:{t.valor}" for t in self.tokens], "estados": self.recorrido,
                "instruccion": str(self.instruccion) if self.instruccion else None,
                "error": f"{self.error.fase}:{self.error.codigo}" + (f" ({self.error.detalle})" if self.error.detalle else "")
                if self.error else None,
                "esperados": self.esperados or None}


def analizar(texto: str, afd: AFD = DFA) -> Analisis:
    """Léxico → AFD → AST. Nunca lanza excepción: el error queda en el resultado."""
    texto = (texto or "").strip()
    out = Analisis(False, texto)
    try:
        out.tokens = lex(texto)
    except SFLError as e:
        out.error = e
        return out
    state, values = afd.inicial, {}
    out.recorrido.append(state)
    for t in out.tokens:
        nxt = afd.delta.get((state, t.simbolo))
        if nxt is None:
            out.error = SFLError("sintactico", "token_inesperado", t.pos, f"{t.simbolo} en {state}")
            out.esperados = afd.esperados(state)
            return out
        if (state, t.simbolo) in afd.asigna:
            values[afd.asigna[(state, t.simbolo)][1]] = t.valor
        state = nxt
        out.recorrido.append(state)
    if state not in afd.aceptacion:
        out.error = SFLError("sintactico", "instruccion_incompleta", len(texto), state)
        out.esperados = afd.esperados(state)
        return out
    out.ok, out.instruccion = True, Instruccion(afd.aceptacion[state], values)
    return out


# ------------------------------------------------------------------ reportes (documentación / CLI)
def tabla_transiciones(afd: AFD = DFA) -> list[tuple[str, str, str, str]]:
    """Filas (estado, etiqueta, símbolo, destino) ordenadas, para el artículo y `cli sfl --tabla`."""
    key = lambda r: (int(r[0][1:]), r[2])  # noqa: E731
    return sorted(((s, afd.etiqueta[s], sym, d) for (s, sym), d in afd.delta.items()), key=key)


def mermaid(afd: AFD = DFA, solo: str | None = None) -> str:
    """Diagrama de estados. `solo="AGENDAR CITA"` limita el dibujo a un comando (más legible en diapositivas)."""
    keep = None
    if solo:
        keep = {afd.inicial} | {s for s, lab in afd.etiqueta.items() if lab.startswith(solo.split()[0] + " ·")
                                or lab.startswith(solo + " ·")}
    edges: dict[tuple[str, str], list[str]] = {}
    for (s, sym), d in afd.delta.items():
        if keep is None or (s in keep and d in keep):
            edges.setdefault((s, d), []).append(sym)
    lines = ["stateDiagram-v2", f"    [*] --> {afd.inicial}"]
    for (s, d), syms in sorted(edges.items(), key=lambda e: (int(e[0][0][1:]), int(e[0][1][1:]))):
        lines.append(f"    {s} --> {d}: {' | '.join(sorted(syms))}")
    for s, c in sorted(afd.aceptacion.items(), key=lambda e: int(e[0][1:])):
        if keep is None or s in keep:
            lines.append(f"    {s} --> [*]")
    return "\n".join(lines)
