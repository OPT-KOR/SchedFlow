"""Generador de dataset sintético desde una gramática libre de contexto + evaluación del AFD.

La CFG (producciones con alternativas) genera frases etiquetadas por intención. Sirve para:
  1. medir la exactitud del AFD y ver su matriz de confusión (reporte), y
  2. exportar JSONL en formato chat para afinar (LoRA) un Qwen pequeño — mismo contrato JSON del extractor.
"""
from __future__ import annotations

import json
import random
from collections import Counter, defaultdict

from ..automata.intent import IntentClassifier

# no-terminales entre <...>; cada producción es una lista de alternativas
G: dict[str, list[str]] = {
    "<SERV>": ["un corte", "corte y barba", "una barba", "una limpieza", "una revisión", "mi corte de pelo", "el combo"],
    "<DIA>": ["mañana", "pasado mañana", "el viernes", "el lunes", "hoy", "el 20 de noviembre", "la próxima semana", "el sábado"],
    "<HORA>": ["a las 5 pm", "a las 10 de la mañana", "a las 3:30", "por la tarde", "a las seis y media", "al mediodía"],
    "<CORT>": ["por favor", "gracias", "si se puede", "porfa", ""],
    "<AGENDAR>": ["quiero agendar <SERV> <DIA> <HORA> <CORT>", "necesito una cita para <SERV> <DIA>", "agéndame <SERV> <DIA> <HORA>",
                  "me gustaría reservar <SERV> <DIA> <CORT>", "quiero sacar una cita <DIA> <HORA>", "hola, quiero una cita <DIA>",
                  "reserva <SERV> <DIA> <HORA>", "programa una cita <DIA> <CORT>"],
    "<CANCELAR>": ["cancela mi cita <CORT>", "quiero cancelar mi cita de <DIA>", "ya no voy a poder ir, cancela <CORT>",
                   "necesito anular mi cita <DIA>", "borra mi cita <CORT>", "cancelar la cita <DIA>"],
    "<REPROGRAMAR>": ["quiero reprogramar mi cita <CORT>", "cambia mi cita para <DIA> <HORA>", "necesito mover mi cita de <DIA> para <DIA>",
                      "puedo cambiar la hora de mi cita <HORA>", "reagenda mi cita <DIA>", "quiero posponer mi cita <CORT>"],
    "<CONSULTAR_CITAS>": ["¿qué citas tengo?", "mis citas <CORT>", "cuándo es mi cita", "quiero ver mis citas <CORT>",
                          "dime mi próxima cita", "mi agenda de hoy"],
    "<CONSULTAR_DISP>": ["¿qué horarios tienen <DIA>?", "tienen disponibilidad <DIA> <HORA>", "¿hay lugar para <SERV> <DIA>?",
                         "horarios libres <DIA> <CORT>", "¿hay espacio <DIA>?", "¿cuándo pueden atenderme <DIA>?"],
    "<TAREA>": ["anota una tarea: comprar guantes <CORT>", "tengo un pendiente: llamar al proveedor", "apúntame que debo pagar la renta <DIA>",
                "agrega una tarea revisar inventario <DIA>", "nueva tarea: limpiar la sala"],
    "<LISTA_ESPERA>": ["ponme en lista de espera para <DIA>", "avísame si se libera algo <DIA>", "apúntame en la lista de espera <CORT>",
                       "si se libera un lugar <DIA> avísame"],
    "<SALUDO>": ["hola", "buenas tardes", "buenos días", "qué tal", "hola, buenas"],
    "<AYUDA>": ["ayuda", "¿qué puedes hacer?", "cómo funciona esto", "menú"],
    "<AFIRMAR>": ["sí", "sí, confirmo", "claro", "dale", "correcto", "ok perfecto", "sí por favor"],
    "<NEGAR>": ["no", "no gracias", "mejor no", "negativo", "no, déjalo"],
    "<INFO_SERVICIOS>": ["¿cuánto cuesta un corte?", "¿qué servicios tienen?", "precios de <SERV>", "¿cuánto cobran por la barba?"],
    "<INFO_HORARIO>": ["¿a qué hora abren?", "¿a qué hora cierran <DIA>?", "¿cuál es su horario?", "¿qué días abren?"],
    "<INFO_NEGOCIO>": ["dónde están ubicados", "¿tienen estacionamiento?", "¿aceptan tarjeta?", "¿cuál es la dirección?"],
    "<HORA_FECHA>": ["¿qué hora es?", "¿qué día es hoy?"],
    "<CORREGIR>": ["me equivoqué en el correo", "corrige el nombre", "el correo está mal"],
    "<DESCONOCIDO>": ["asdfgh", "qué clima hace", "me gusta tu perro", "cuéntame un chiste"],
}
LABELS = ["AGENDAR", "CANCELAR", "REPROGRAMAR", "CONSULTAR_CITAS", "CONSULTAR_DISP", "TAREA", "LISTA_ESPERA", "SALUDO",
          "AYUDA", "AFIRMAR", "NEGAR", "INFO_SERVICIOS", "INFO_HORARIO", "INFO_NEGOCIO", "HORA_FECHA", "CORREGIR",
          "DESCONOCIDO"]


def expand(symbol: str, rng: random.Random) -> str:
    out = rng.choice(G[symbol])
    while "<" in out:
        start = out.index("<")
        end = out.index(">", start) + 1
        out = out[:start] + expand(out[start:end], rng) + out[end:]
    return " ".join(out.split())


def generate(n: int = 400, seed: int = 7) -> list[tuple[str, str]]:
    rng = random.Random(seed)
    data = []
    for i in range(n):
        label = LABELS[i % len(LABELS)]
        data.append((expand(f"<{label}>", rng), label))
    return data


def evaluate(clf: IntentClassifier, data: list[tuple[str, str]]) -> dict:
    conf: dict[str, Counter] = defaultdict(Counter)
    errors = []
    ok = 0
    for text, gold in data:
        pred = clf.classify(text, has_slots=False).intent.value
        conf[gold][pred] += 1
        if pred == gold:
            ok += 1
        elif len(errors) < 15:
            errors.append({"texto": text, "esperado": gold, "obtenido": pred})
    per = {g: round(c[g] / max(1, sum(c.values())), 3) for g, c in conf.items()}
    return {"n": len(data), "exactitud": round(ok / len(data), 4), "recall_por_clase": per,
            "matriz_confusion": {g: dict(c) for g, c in conf.items()}, "errores_ejemplo": errors}


def export_finetune_jsonl(data: list[tuple[str, str]], path: str) -> None:
    from ..llm.extractor import SYSTEM
    with open(path, "w", encoding="utf-8") as f:
        for text, label in data:
            msg = {"messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": f"Mensaje: {text}"},
                                {"role": "assistant", "content": json.dumps({"intent": label, "confianza": 1.0, "servicio": None,
                                                                              "fecha": None, "hora": None, "nombre": None, "titulo": None},
                                                                             ensure_ascii=False)}]}
            f.write(json.dumps(msg, ensure_ascii=False) + "\n")


def evaluate_pipeline(clf: IntentClassifier, extractor, data: list[tuple[str, str]], corrector=None) -> dict:
    """AFD solo vs. AFD + LLM + árbitro, por el mismo camino que el agente en modo `assist`:
    corrector → AFD → el LLM sólo se consulta si el AFD no conoce, duda (ambiguo) o adivinó (débil)."""
    from ..automata.arbiter import arbitrate
    from ..automata.text import normalize

    afd_ok = full_ok = reform = noent = asked = 0
    for text, gold in data:
        afd = clf.classify(text)
        afd_ok += afd.intent.value == gold
        if corrector:
            fixed, fixes = corrector.correct(normalize(text))
            if fixes:
                afd = clf.classify(fixed)
                afd.weak = afd.weak or afd.known
        consult = extractor and (not afd.known or afd.ambiguous or afd.weak)
        asked += bool(consult)
        d = arbitrate(afd, extractor.intent(text) if consult else None)
        if d.action == "REFORMULAR":
            reform += 1
            full_ok += d.candidate is not None and d.candidate.value == gold   # acierta tras la confirmación del usuario
        elif d.action == "NO_ENTENDIDO":
            noent += 1
            full_ok += gold == "DESCONOCIDO"
        else:
            full_ok += d.intent is not None and d.intent.value == gold
    n = len(data)
    return {"n": n, "exactitud_afd": round(afd_ok / n, 3), "exactitud_afd_llm": round(full_ok / n, 3),
            "pide_confirmacion": round(reform / n, 3), "no_entendido": round(noent / n, 3),
            "consulto_llm": round(asked / n, 3)}
