"""Estilo hablado: convierte las respuestas «de pantalla» del agente en frases que una persona diría.

La pantalla sigue mostrando el texto original (listas, números, correos…). Aquí sólo se cambia lo que se OYE:

    «Tus tareas:\\n#1 [Por hacer] pagar la luz (vence 2026-12-11)»
        → «Tienes una tarea: la 1, pagar la luz, vence el viernes 11 de diciembre.»
    «Puedo apartar: 1) Cita (30 min); 2) Reunión (60 min).»
        → «Puedo agendarte una cita de 30 minutos o una reunión de una hora.»

Son reglas fijas sobre las plantillas conocidas (replies.py / agent.py): no agregan latencia y no pueden cambiar un
dato. Lo que no reconocen pasa tal cual; después `habla.para_hablar` se encarga de horas, fechas y símbolos.
"""
from __future__ import annotations

import re
from datetime import date

from .habla import MESES, _hora

DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
ORD = {1: "la primera", 2: "la segunda", 3: "la tercera", 4: "la cuarta", 5: "la quinta", 6: "la sexta"}
_SERVICIOS_FEM = ("cita", "reunión", "llamada", "consulta", "junta", "clase", "sesión", "entrevista", "revisión",
                  "visita", "asesoría", "tutoría", "videollamada")
_HHMM = r"\d{1,2}:\d{2}\s?[ap]m"


# ------------------------------------------------------------------------------------------------ piezas
def _art(nombre: str, indef: bool = False) -> str:
    """«reunión» → «la reunión» / «una reunión»; «corte» → «el corte» / «un corte»."""
    n = nombre.strip().lower()
    w = n.split()[0] if n.split() else n
    fem = w in _SERVICIOS_FEM or w.endswith(("a", "ión", "dad", "tud"))
    if indef:
        return ("una " if fem else "un ") + n
    return ("la " if fem else "el ") + n


def _etiqueta(et: str) -> str:
    """«Reunión: ver el avance» → «reunión para ver el avance»; «Reunión: proyecto X» → «reunión del proyecto X»."""
    et = et.strip()
    m = re.match(r"([^:]+):\s*(.+)$", et)
    if not m:
        return et[:1].lower() + et[1:]
    serv, notas = m.group(1).strip(), m.group(2).strip()
    primera = notas.split()[0].lower() if notas.split() else ""
    prep = "para" if re.fullmatch(r"[a-záéíóúñ]+(?:ar|er|ir)(?:l[oa]s?|se|me|te|le)?", primera) else "de"
    return f"{serv[:1].lower()}{serv[1:]} {prep} {notas}"


def _fecha_iso(iso: str, hoy: date) -> str:
    d = date.fromisoformat(iso)
    s = f"el {DIAS[d.weekday()]} {d.day} de {MESES[d.month - 1]}"
    return s + (f" de {d.year}" if d.year != hoy.year else "")


def _parte(hhmm: str) -> tuple[int, int, str]:
    m = re.match(r"(\d{1,2}):(\d{2})\s?([ap])m", hhmm.strip(), re.I)
    return int(m.group(1)), int(m.group(2)), m.group(3).lower()


def _momento(h: int, ap: str) -> str:
    if ap == "a":
        return "madrugada" if h < 6 or h == 12 else "mañana"
    return "mediodía" if h == 12 else ("tarde" if h < 7 else "noche")


def horas(lista: list[str], conj: str = "o") -> str:
    """["9:00 am", "9:30 am", "4:00 pm"] → «9, 9 y media de la mañana o 4 de la tarde» (el momento del día se dice
    una sola vez por grupo, como lo diría una persona)."""
    partes = [_parte(x) for x in lista]
    grupos: list[list[tuple[int, int, str]]] = []
    for p in partes:
        if grupos and _momento(p[0], p[2]) == _momento(grupos[-1][-1][0], grupos[-1][-1][2]):
            grupos[-1].append(p)
        else:
            grupos.append([p])
    dichos = []
    for g in grupos:
        txt = [_hora(h, m, "") for h, m, _ in g[:-1]] + [_hora(*g[-1])]
        dichos.append(", ".join(txt))
    if len(dichos) == 1:
        sueltos = dichos[0].rsplit(", ", 1)
        return f" {conj} ".join(sueltos) if len(sueltos) == 2 else dichos[0]
    return ", ".join(dichos[:-1]) + f" {conj} " + dichos[-1]


def _a_las(hhmm: str) -> str:
    h = _parte(hhmm)[0]
    return ("a la " if h == 1 else "a las ") + _hora(*_parte(hhmm))


def _duracion(mins: int) -> str:
    return {60: "una hora", 90: "una hora y media", 120: "dos horas", 180: "tres horas"}.get(mins, f"{mins} minutos")


def _enumerar(items: list[str], conj: str = "y") -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + f" {conj} " + items[-1]


# ------------------------------------------------------------------------------------------------ plantillas
def _servicios(m: re.Match) -> str:
    items = []
    for nombre, mins, precio in re.findall(r"\d+\)\s*([^(;]+?)\s*\((\d+)\s*min(?:,\s*\$\s?([\d,.]+))?\)", m.group(1)):
        s = f"{_art(nombre, indef=True)} de {_duracion(int(mins))}"
        items.append(s + (f" por ${precio}" if precio else ""))
    return f"Puedo agendarte {_enumerar(items, 'o')}." if items else m.group(0)


def _tareas(m: re.Match, hoy: date) -> str:
    # «(vence 2026-12-11)» o ya en palabras: «(vence el viernes 11 de diciembre)», «(vence hoy)», «(venció el …)»
    filas = re.findall(r"#(\d+) \[([^\]]+)\] (.+?)(?: \((venci[oó] [^)]+|vence [^)]+)\))?$", m.group(1), re.M)
    if not filas:
        return m.group(0)
    estado = {"hecha": "ya está hecha", "en progreso": "va en progreso", "en revisión": "está en revisión"}
    dichas = []
    for n, est, titulo, vence in filas[:5]:
        s = f"la {n}, {titulo}"
        if vence:
            iso = re.fullmatch(r"vence (\d{4}-\d{2}-\d{2})", vence)
            s += f", vence {_fecha_iso(iso.group(1), hoy)}" if iso else f", {vence}"
        if est.lower() in estado:
            s += f", {estado[est.lower()]}"
        dichas.append(s)
    intro = "Tienes una tarea: " if len(filas) == 1 else f"Tienes {len(filas)} tareas: "
    cuerpo = intro + "; ".join(dichas) + "."
    if len(filas) > 5:
        cuerpo += f" Y {len(filas) - 5} más, que puedes ver en la pantalla."
    return cuerpo + (" " + m.group(2).strip() if m.group(2) and m.group(2).strip() else "")


def _horarios(m: re.Match) -> str:
    serv, dias, cola = m.group(1), m.group(2), (m.group(3) or "")
    frases = []
    for dia, lista in re.findall(r"^(.+?): (.+)$", dias, re.M):
        hs = re.findall(_HHMM, lista)
        if not hs:
            continue
        if len(hs) > 3 or "…" in lista:     # leer ocho horas seguidas suena a máquina: basta desde cuándo
            frases.append(f"El {dia} tengo lugar desde las {horas(hs[:1])}.")
        else:
            frases.append(f"El {dia} tengo libre a las {horas(hs)}.")
    if not frases:
        return m.group(0)
    por_defecto = "Si es para otra cosa" in cola      # el usuario no dijo qué es: no hace falta nombrar el servicio
    if por_defecto:
        out = " ".join(frases)
    else:
        frases[0] = frases[0][:1].lower() + frases[0][1:]
        out = f"Para {_art(serv)}, " + " ".join(frases)
    if "no pude consultar tu calendario" in cola:
        out += " Ojo: no pude revisar tu calendario, así que sólo veo lo que hay aquí."
    return out


def _citas(m: re.Match) -> str:
    filas = re.findall(r"^(\d+)\) (.+?) — (.+)$", m.group(1), re.M)
    if not filas:
        return m.group(0)
    dichas = [f"la {n}, {_etiqueta(et)}, el {cuando}" for n, et, cuando in filas]
    intro = "Encontré una cita: " if len(filas) == 1 else f"Encontré {len(filas)} citas: "
    return intro + "; ".join(dichas) + ". ¿Cuál? Dime el número."


def _alternativas(m: re.Match) -> str:
    filas = re.findall(r"^(\d+)\) (.+)$", m.group(2), re.M)
    dichas = [f"la {n}, el {txt}" for n, txt in filas]
    return (f"{m.group(1)} Te puedo ofrecer: " + "; ".join(dichas) + ". Dime el número, otra fecha u hora, "
            "o di «lista de espera».")


def _agenda(texto: str) -> str | None:
    """Bloques «Hoy:\\n• 9:00 am — Reunión: X\\n• Tarea #3: Y» → «Hoy: a las 9 de la mañana, reunión de X; y la tarea Y.»"""
    if "\n• " not in texto or not re.match(r"^[^\n]+:\n• ", texto):
        return None
    out = []
    for bloque in re.split(r"\n(?=[^•\n][^\n]*:(?:\n| nada pendiente))", texto):
        renglones = bloque.split("\n")
        head, items = renglones[0], [r[2:] for r in renglones[1:] if r.startswith("• ")]
        if not items:
            out.append(head if head.endswith(".") else head + ".")
            continue
        dichos = []
        for it in items:
            t = re.match(r"Tarea #\d+: (.+)$", it)
            c = re.match(rf"({_HHMM}) — (.+)$", it)
            dichos.append(f"la tarea {t.group(1)}" if t else f"{_a_las(c.group(1))}, {_etiqueta(c.group(2))}" if c else it)
        out.append(f"{head} " + _enumerar(dichos) + ".")
    return " ".join(out)


AYUDA_HABLADA = ("Puedo agendar, cambiar o cancelar tus citas, decirte qué horarios tienes libres y llevar tus tareas: "
                 "anotarlas, marcarlas como hechas o borrarlas. También te digo la hora y puedo cambiar mi voz o hablar "
                 "más despacio. Si me equivoco en un dato, dime cuál y lo corrijo. ¿Qué necesitas?")


# ------------------------------------------------------------------------------------------------ frases sueltas
_FRASES: list[tuple[str, str]] = [
    (r"\s*\(entendí la hora como [^)]*\)", ""),                                # ya se dice la hora
    (r"\s*\(([^()]*@[^()]*)\)", ""),                                          # el correo ya está en pantalla
    (r"\s*Cita #\d+\.", ""),
    (r"¿Confirmas\?", "¿Lo confirmo?"),
    (r"Responde con el número", "Dime el número"),
    (r"escribe «([^»]+)»", r"di «\1»"),
    (r"otra fecha/hora", "otra fecha u hora"),
    (r"\s*\(por ejemplo: [^;()]+; o di «([^»]+)» si ([^)]+)\)", r". Si \2, di «\1»."),   # los ejemplos no se dicen
    (r"\s*\(por ejemplo: [^()]+\)", ""),                                            # (suenan a robot)
    (r"\(o di «cancelar» para dejarlo\)", ". Si prefieres dejarlo, di «cancelar»."),
    (r"\s*Comandos: .*$", ""),
]


def _frases_sueltas(t: str, hoy: date) -> str:
    # confirmaciones y avisos de citas/tareas
    t = re.sub(rf"✅ Listo: (.+?), (\w+ \d+ de \w+), ({_HHMM})\.",
               lambda m: f"Listo, quedó agendada {_art(_etiqueta(m.group(1)))}, el {m.group(2)} {_a_las(m.group(3))}.", t)
    t = re.sub(rf"✅ Cancelé tu cita \((.+?), (\w+ \d+ de \w+), ({_HHMM})\)\.",
               lambda m: f"Listo, cancelé {_art(_etiqueta(m.group(1)))} del {m.group(2)} {_a_las(m.group(3))}.", t)
    t = re.sub(rf"Voy a cancelar tu cita \((.+?) del (\w+ \d+ de \w+), ({_HHMM})\)\. ¿Confirmas\?",
               lambda m: f"¿Cancelo {_art(_etiqueta(m.group(1)))} del {m.group(2)} {_a_las(m.group(3))}?", t)
    t = re.sub(r"Voy a agendar (.+?) el (\w+ \d+ de \w+) a las",
               lambda m: f"Voy a agendar {_art(_etiqueta(m.group(1)))} el {m.group(2)} a las", t)
    t = re.sub(r"✅ Tarea #\d+ guardada «(.+?)», vence (\d{4}-\d{2}-\d{2})\.",
               lambda m: f"Listo, anoté «{m.group(1)}» para {_fecha_iso(m.group(2), hoy)}.", t)
    t = re.sub(r"✅ Tarea #\d+ guardada «(.+?)», vence (el \w+ \d+ de \w+)\.", r"Listo, anoté «\1» para \2.", t)
    t = re.sub(r"✅ Tarea #\d+ guardada «(.+?)»\.", r"Listo, anoté «\1».", t)
    t = re.sub(r"✅ Marqué como hecha: «(.+?)»\.", r"Listo, marqué como hecha «\1».", t)
    t = re.sub(r"✅ Borré: «(.+?)»\.", r"Listo, borré «\1».", t)
    t = re.sub(r"Voy a borrar la tarea #\d+ «(.+?)»\. ¿Confirmas\?", r"¿Borro la tarea «\1»?", t)
    t = re.sub(r"✅ Tarea #(\d+) → (.+?)\.", lambda m: f"Listo, la tarea {m.group(1)} quedó {m.group(2).lower()}.", t)
    t = re.sub(r"✅ ", "", t)
    # fecha seguida de hora: «miércoles 9 de diciembre, 11:00 am» → «… a las 11 de la mañana»
    t = re.sub(rf"(\d{{1,2}} de [a-z]+), ({_HHMM})", lambda m: f"{m.group(1)} {_a_las(m.group(2))}", t)
    for pat, rep in _FRASES:
        t = re.sub(pat, rep, t, flags=re.M)
    t = re.sub(r"\s+\.(?=\s|$)", ".", t)                                         # «anoto . Por» → «anoto. Por»
    t = re.sub(r"([?!])\.", r"\1", t)                                         # «¿…? .» → «¿…?»
    return re.sub(r"\.{2,}", ".", t)


def hablado(texto: str, hoy: date | None = None) -> str:
    """Texto de pantalla → cómo lo diría una persona. Lo no reconocido pasa sin cambios."""
    hoy = hoy or date.today()
    t = texto.strip()
    if t.startswith("Puedo ayudarte a:"):
        return AYUDA_HABLADA
    agenda = _agenda(t)
    if agenda is not None:
        return _frases_sueltas(agenda, hoy)
    t = re.sub(r"Puedo apartar: ((?:\d+\)[^;.]+(?:;\s*|\.))+)", _servicios, t)
    t = re.sub(r"Tus tareas:\n((?:#\d+ \[[^\]]+\] [^\n]+\n?)+)(.*)$", lambda m: _tareas(m, hoy), t, flags=re.S)
    t = re.sub(r"Horarios libres de (.+?):\n((?:[^\n(]+: [^\n]+\n?)+)((?:\n?\(.*\))*)$", _horarios, t, flags=re.S)
    t = re.sub(r"Encontré estas citas:\n((?:\d+\) [^\n]+\n?)+)¿Cuál\? Responde con el número\.", _citas, t)
    t = re.sub(r"(Ese horario no está disponible\.|Lo más pronto que tengo:) ?(?:Opciones cercanas:)?\n((?:\d+\) [^\n]+\n?)+)"
               r"(?:Responde con el número, dime otra fecha/hora, o escribe «lista de espera»\.)?", _alternativas, t)
    return _frases_sueltas(t, hoy)
