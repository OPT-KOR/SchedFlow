"""Vista "rayos X" de lo que hacen los autómatas con un texto (para demos, reporte y depuración)."""
from __future__ import annotations

from datetime import datetime

from .automata.intent import IntentClassifier
from .automata.lexer import extract_name, tokenize
from .automata.recurrence import detect_recurrence
from .automata.transducer import DateTimeTransducer
from .automata.vocab import INTENT_PATTERNS


def analyze_text(text: str, now: datetime, classifier: IntentClassifier | None = None, servicios=None) -> dict:
    clf = classifier or IntentClassifier()
    tokens = tokenize(text)
    tr = DateTimeTransducer().run(tokens, now)
    rec = detect_recurrence(tokens)
    afd = clf.classify(text, has_slots=bool(tr.dates or tr.times))
    return {
        "texto": text,
        "intencion": afd.as_dict(),
        "palabras_clave": sorted(clf.labels(text)),
        "estados_afd": clf.trace(text),
        "tokens": [{"tipo": t.kind, "texto": t.text} for t in tokens],
        "fechas": [{"iso": d.iso(), "fin": d.end.isoformat() if d.end else None, "rol": d.role, "texto": d.raw} for d in tr.dates],
        "horas": [{"hora": t.value, "rol": t.role, "inferida": t.inferida, "texto": t.raw} for t in tr.times],
        "parte_dia": tr.parte_dia,
        "traza_transductor": tr.trace,
        "recurrencia": ({"freq": rec.freq, "cada": rec.interval, "dia_semana": rec.weekday, "veces": rec.count,
                         "texto": rec.raw} if rec else None),
        "nombre": extract_name(text),
        "n_patrones_afd": sum(len(v) for v in INTENT_PATTERNS.values()),
        "n_estados_afd_visitados": len({e["estado"] for e in clf.trace(text)}),
    }
