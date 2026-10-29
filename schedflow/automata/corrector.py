"""Corrector léxico: palabras mal escritas o mal transcritas por el reconocedor de voz → palabras del vocabulario.

Dos pasos, ambos deterministas:
  1. Clave fonética (homomorfismo de cadenas) que funde lo que en español suena igual:
     v→b, z/ce/ci→s, qu/c→k (y «cu»+vocal→k), h muda, ll→y, letras dobles → una.   «vorra» y «borra» → «bora».
  2. Distancia de edición (Levenshtein) entre claves: ≤1 en palabras de 5–7 letras, ≤2 en las de 8 o más.
     Las de 4 letras sólo se completan si son el principio de una palabra del vocabulario («tare» → «tarea»):
     con distancia 1 hay demasiados falsos positivos («base» → «vale»).
     Un empate se desempata por continuación («tare» → «tarea», no «tarde») o por la misma letra final
     («tares» → «tareas», no «tarea»); si sigue empatado NO se corrige.

Sólo se tocan palabras que NO están en el léxico (vocabulario de los autómatas + palabras comunes + servicios del
negocio). El resultado alimenta a los autómatas (intención, comandos de tareas, fechas); los datos que se guardan
(títulos, nombres, correos) salen siempre del texto original.
"""
from __future__ import annotations

import re
from collections.abc import Iterable

from .vocab import INTENT_PATTERNS, MONTHS, NUMBER_WORDS, PARTE_DIA_RANGOS, WEEKDAYS

# Palabras frecuentes que no son del vocabulario pero tampoco son errores (no se corrigen ni son destino de corrección)
COMMON = set("""
a al algo alguna alguno ano antes aqui asi ayer bien bueno cada casa como con contigo cosa cual cuales cuando cuanta
cuanto cuantos de del dentro despues donde el ella ellos en entre era eres es esa ese eso esta estas este esto estos
fue fui hace hacer hasta he ir jarvis la las le les lo los luego mal mas me mejor mes mi mio mis mucho muy nada ni
nos nosotros nunca o otra otras otro otros para pero poco por porque pues que quien se sea ser si sin sobre solo su
sus tal tambien te ti tiene tienes todo toda todas todos tu tus un una uno unos unas usted ustedes ver vez y ya yo
quiero quieres puedo puedes puede necesito necesitas tengo tenemos dame dime pon ponme haz hazme oye favor porfa
comprar pagar llamar ir venir traer mandar enviar hablar escribir leer revisar terminar empezar hacerlo
hoy semana semanas dia dias hora horas minuto minutos noche tarde temprano proximo proxima siguiente pasado
echar echame quisiera quisieras atender atenderme atiendan corten combo perro
hecha hecho hechas hechos lista listo nueva nuevo numero tarea tareas cita citas mismo misma
saca sacala pasa pasala mete meteme quita quitala borra borrala pal pa tantito ocupo falta queda libre
cambiale cambiala cambialo muevela muevelo quitale borrale ponle editala renombrala recorrela posponla
""".split())

_TOKEN = re.compile(r"^[a-z]+$")


def phonetic(w: str) -> str:
    """Clave fonética del español (homomorfismo): dos palabras que suenan igual comparten clave."""
    w = w.replace("ch", "1").replace("ll", "y").replace("qu", "k")
    w = re.sub(r"c(?=[ei])", "s", w)
    w = re.sub(r"g(?=[ei])", "j", w)               # «gente» y «jente» suenan igual

    w = w.replace("c", "k").replace("z", "s").replace("v", "b").replace("h", "").replace("w", "u")
    w = w.replace("1", "ch")
    w = re.sub(r"ku(?=[aeio])", "k", w)            # «cuesta» y «questa» suenan casi igual: k+e
    return re.sub(r"(.)\1+", r"\1", w)


def levenshtein(a: str, b: str, limit: int = 3) -> int:
    """Distancia de edición por programación dinámica (corta en `limit` para no gastar en candidatos lejanos)."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        if min(cur) > limit:
            return limit + 1
        prev = cur
    return prev[-1]


def domain_words(extra: Iterable[str] = ()) -> set[str]:
    words: set[str] = set()
    for pats in INTENT_PATTERNS.values():
        for p in pats:
            words.update(p.split())
    words.update(WEEKDAYS, MONTHS, NUMBER_WORDS, PARTE_DIA_RANGOS)
    for e in extra:
        words.update(re.findall(r"[a-z]+", e))
    return words


class Corrector:
    def __init__(self, extra_words: Iterable[str] = ()) -> None:
        self.targets = {w for w in domain_words(extra_words) if len(w) >= 2}
        self.known = self.targets | COMMON
        self.by_key: dict[str, set[str]] = {}
        for t in self.known:
            self.by_key.setdefault(phonetic(t), set()).add(t)
        self.long_targets = [(t, phonetic(t)) for t in self.targets if len(t) >= 4]

    def fix_word(self, w: str) -> str | None:
        if w in self.known or not _TOKEN.match(w):
            return None
        k = phonetic(w)
        same = self.by_key.get(k)
        if same:                                   # suena exactamente igual: «sita» → «cita», «ke» → «que»
            return min(same, key=lambda t: (abs(len(t) - len(w)), t))
        if len(w) < 4:
            return None
        if len(w) == 4:                            # palabra cortada: sólo completar, con la continuación más corta
            pre = sorted((t for t, _ in self.long_targets if t.startswith(w) and len(t) - len(w) <= 2), key=len)
            return pre[0] if pre and all(t.startswith(pre[0]) for t in pre) else None
        maxd = 1 if len(w) < 10 else 2
        best_d, best = maxd + 1, []
        for t, tk in self.long_targets:
            if tk[:1] != k[:1] and len(w) < 10:    # el primer sonido casi nunca se confunde («talentario» sí)
                continue
            d = levenshtein(k, tk, maxd)
            if d < best_d:
                best_d, best = d, [t]
            elif d == best_d and d <= maxd:
                best.append(t)
        if best_d > maxd or not best:
            return None
        if len(best) == 1:
            return best[0]
        for rule in (lambda t: t.startswith(w),          # el habla se corta al final
                     lambda t: t[-1] == w[-1]):          # «tares» → «tareas» (plural con plural)
            pick = [t for t in best if rule(t)]
            if len(pick) == 1:
                return pick[0]
            best = pick or best
        lcp = {t: next((i for i, (a, b) in enumerate(zip(t, w)) if a != b), min(len(t), len(w))) for t in best}
        top = max(lcp.values())
        pick = [t for t in best if lcp[t] == top]       # «tares» → «tareas» (comparte «tare»), no «tardes»
        return pick[0] if len(pick) == 1 else None

    def correct(self, norm: str) -> tuple[str, list[tuple[str, str]]]:
        """Texto normalizado → (texto corregido, [(original, corrección)…])."""
        out, fixes = [], []
        ws = norm.split()
        i = 0
        while i < len(ws) - 1:                     # «a genda» → «agenda»: la voz partió una palabra en dos
            a, b = ws[i], ws[i + 1]
            if len(a) <= 2 and b not in self.known and len(a + b) >= 5 and (a + b) in self.targets | COMMON:
                fixes.append((f"{a} {b}", a + b))
                ws[i:i + 2] = [a + b]
            i += 1
        for w in ws:
            f = self.fix_word(w)
            if f and f != w:
                fixes.append((w, f))
                out.append(f)
            else:
                out.append(w)
        return " ".join(out), fixes
