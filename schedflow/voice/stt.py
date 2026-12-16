"""Voz → texto 100 % local con faster-whisper (modelo "base"/"small", español).

NO PROBADO en este entorno (sin micrófono ni pesos del modelo). Sí están probados:
  · `EndpointDetector` (detección de fin de frase por silencio), y
  · `normalize_spoken` (correos/teléfonos dictados: «ana arroba correo punto com»).
"""
from __future__ import annotations

import math
import re
from typing import Iterable, Sequence

DIGITS = {"cero": "0", "uno": "1", "una": "1", "dos": "2", "tres": "3", "cuatro": "4", "cinco": "5", "seis": "6",
          "siete": "7", "ocho": "8", "nueve": "9"}


def rms(frame: Sequence[float]) -> float:
    return math.sqrt(sum(x * x for x in frame) / max(1, len(frame)))


class EndpointDetector:
    """Detecta inicio/fin de una frase por energía (VAD simple, sin dependencias).

    Estados: ESPERANDO → HABLANDO → LISTO.  Termina tras `silence_s` de silencio después de al menos
    `min_speech_s` de voz, o al llegar a `max_s`.
    """

    def __init__(self, frame_ms: int = 30, threshold: float = 0.015, silence_s: float = 0.9,
                 min_speech_s: float = 0.3, max_s: float = 15.0, wait_s: float = 8.0) -> None:
        self.frame_s = frame_ms / 1000
        self.threshold, self.silence_s, self.min_speech_s, self.max_s, self.wait_s = threshold, silence_s, min_speech_s, max_s, wait_s
        self.state, self.elapsed, self.speech, self.quiet = "ESPERANDO", 0.0, 0.0, 0.0

    def feed(self, frame: Sequence[float]) -> str:
        if self.state == "LISTO":
            return self.state
        self.elapsed += self.frame_s
        loud = rms(frame) >= self.threshold
        if self.state == "ESPERANDO":
            if loud:
                self.state, self.speech, self.quiet = "HABLANDO", self.frame_s, 0.0
            elif self.elapsed >= self.wait_s:
                self.state = "LISTO"        # nadie habló
        else:
            if loud:
                self.speech += self.frame_s
                self.quiet = 0.0
            else:
                self.quiet += self.frame_s
            if (self.quiet >= self.silence_s and self.speech >= self.min_speech_s) or self.elapsed >= self.max_s:
                self.state = "LISTO"
        return self.state

    @property
    def heard_speech(self) -> bool:
        return self.speech >= self.min_speech_s


def normalize_spoken(text: str) -> str:
    """Convierte dictado a formato escrito: 'ana punto lopez arroba gmail punto com' → 'ana.lopez@gmail.com',
    'cinco cinco uno dos tres cuatro cinco seis siete ocho' → '5512345678'."""
    words = text.split()
    low = [w.lower().strip(",.;:") for w in words]
    out: list[str] = []
    i = 0
    while i < len(words):
        if low[i] == "arroba" and out:
            local = out.pop()
            while out and out[-1] == ".":   # «ana punto lopez» ya quedó como ana . lopez
                out.pop()
                local = out.pop() + "." + local if out else local
            dom = ""
            j = i + 1
            while j < len(words):
                if low[j] == "punto" and j + 1 < len(words):
                    dom += "."
                    j += 1
                elif re.fullmatch(r"[a-z0-9\-]+", low[j]) and (not dom or dom.endswith(".")) :
                    dom += low[j]
                    j += 1
                else:
                    break
            out.append(f"{local}@{dom}")
            i = j
            continue
        if low[i] == "punto" and out and i + 1 < len(words) and re.fullmatch(r"[a-z0-9\-]+", low[i + 1]) and \
                any(low[k] == "arroba" for k in range(i + 1, min(len(words), i + 6))):
            out.append(".")
            i += 1
            continue
        out.append(words[i])
        i += 1
    s = " ".join(out)
    # secuencias largas de dígitos dictados (teléfonos)
    toks, res, buf, orig = s.split(), [], [], []
    for w in toks:
        key = w.lower().strip(",.;:")
        if key in DIGITS:
            buf.append(DIGITS[key])
            orig.append(w)
        else:
            res += ["".join(buf)] if len(buf) >= 7 else orig   # pocas cifras: se dejan como se dijeron («una cita»)
            buf, orig = [], []
            res.append(w)
    res += ["".join(buf)] if len(buf) >= 7 else orig
    return " ".join(res)


LETTERS = {"a": "a", "be": "b", "ce": "c", "de": "d", "e": "e", "efe": "f", "ge": "g", "hache": "h", "i": "i",
           "jota": "j", "ka": "k", "ele": "l", "eme": "m", "ene": "n", "o": "o", "pe": "p", "cu": "q",
           "erre": "r", "ere": "r", "ese": "s", "te": "t", "u": "u", "uve": "v", "ve": "v", "equis": "x",
           "ye": "y", "zeta": "z", "seta": "z"}
PROVIDERS = ["gmail", "hotmail", "outlook", "yahoo", "live", "icloud", "proton"]
_EMAIL_FILLERS = re.compile(r"^(?:(?:si|claro|ok|okay|bueno|este|es|mi|correo|email|e-?mail|seria|sería|es el)\s+)+")


def _fix_provider(name: str) -> str:
    """'jimein' / 'jimil' / 'yimeil' → 'gmail'; 'jotmeil' → 'hotmail' (Whisper escribe la pronunciación)."""
    import difflib
    if name in PROVIDERS:
        return name
    ph = re.sub(r"^(?:ji|yi|gi|ge|je)", "g", name)
    ph = re.sub(r"^jo", "ho", ph).replace("ei", "ai").replace("eil", "ail")
    best = difflib.get_close_matches(ph, PROVIDERS, n=1, cutoff=0.6)
    return best[0] if best else name


def normalize_spoken_email(text: str) -> str:
    """Toda la frase es un correo dictado (el agente lo está pidiendo):
    'Ramírez, Ramírez, hache a zeta i e ele, arroba jimeil punto com' → 'ramirezramirezhaziel@gmail.com'."""
    import unicodedata
    t = unicodedata.normalize("NFKD", text.lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = re.sub(r"guion\s+bajo", " _ ", t)
    t = re.sub(r"\bguion\b", " - ", t)
    t = re.sub(r"[,;:!?¿¡\"']", " ", t)
    t = _EMAIL_FILLERS.sub("", t.strip())
    out = []
    for w in t.split():
        w = w.strip(".")
        if w == "punto":
            out.append(".")
        elif w in ("@", "arroba"):
            out.append("@")
        elif w in LETTERS:
            out.append(LETTERS[w])
        elif w in DIGITS:
            out.append(DIGITS[w])
        elif w:
            out.append(w)
    s = "".join(out)
    if "@" not in s:  # Whisper pega «arroba» con lo que sigue: 'hacienarrobajimein.com' / 'robajimil.com'
        m = re.search(r"(?:ar)?roba(?=[a-z])", s)
        if not m:
            return s
        s = s[:m.start()] + "@" + s[m.end():]
    local, _, dom = s.rpartition("@")
    parts = [p for p in dom.split(".") if p]
    if len(parts) == 1 and parts[0].endswith("com") and len(parts[0]) > 3:   # 'gmailcom'
        parts = [parts[0][:-3], "com"]
    if parts:
        parts[0] = _fix_provider(parts[0])
        if len(parts) == 1 and parts[0] in PROVIDERS:
            parts.append("com")
    return f"{local.strip('.')}@{'.'.join(parts)}"


def _undigit(buf: list[str]) -> Iterable[str]:
    inv = {v: k for k, v in DIGITS.items() if k != "una"}
    return [inv[d] for d in buf]


# Confusiones medidas de Whisper con los verbos de Jarvis cuando van al inicio de la frase (donde deciden la acción).
# Sólo se corrigen al inicio (tras «Jarvis,» opcional) para no tocar el contenido de un título o nombre.
_INICIO = r"^((?:(?:oye|hey|ey)\s+)?jarvis[,.]?\s+)?"
COMANDOS = [
    (r"(?:dora|bora|vora|borre|boda|bota)[,.]?(?=\s+(?:la|el|mi|las|los|todo|todas)\b)", "borra"),
    (r"(?:ves|ve el|el|vez|trae)\s+programa(?:\s+a)?(?=\s+(?:mi|la|el|me)\b)", "reprograma"),
    (r"(?:te\s*peja|depeja|deteja|despej[ao]|de\s+peja)(?=\s+(?:mi|la|el|todo)\b)", "despeja"),
    (r"(?:tendame|téndame|jéndame|jendame|géndame|gendame|agendame|ajéndame)(?=\s)", "agéndame"),
    (r"no\s+(?:te\s+)?apagar\b", "anota pagar"),
    (r"qu[eé]\s+temo\b", "qué tengo"),
    (r"(?:ponte|ponen|póndeme|pondeme|onme)\s+en\s+la\s+lista", "ponme en la lista"),
]
# Un «sí» suelto es tan corto que Whisper a veces lo escribe en inglés («See ya.», «See you.»): confirmar sería imposible.
SI_SUELTO = re.compile(r"^(?:see\s*(?:ya|you)|si|sí|sir|fy|fi|c|sea|xi|yes)\W*$", re.I)
FIN = [(r"\bconfír(?:enlo|elo|anlo)\b", "confírmalo")]
# Frases que Whisper «oye» en ruido o silencio (aprendidas de subtítulos de video); nadie se las dice a una agenda.
ALUCINACIONES = re.compile(r"^(?:¡?suscr[ií]bete!?|gracias por (?:ver|su atenci[oó]n)[^.!?]*|subt[ií]tulos .*|"
                           r"amara\.org.*|¿?cu[aá]les son las cu[aá]les son\??|\.+|música|\[música\])\W*$", re.I)


def corregir_transcripcion(text: str, prompt: str = "") -> str:
    """Arregla lo que el reconocedor confunde con frecuencia y descarta alucinaciones (devuelve "")."""
    t = text.strip()
    if not t or ALUCINACIONES.match(t):
        return ""
    frases = [f.strip(" ¿¡,").lower() for f in re.split(r"[.?!]+", t) if f.strip(" ¿¡,")]
    if len(frases) >= 2 and len(set(frases)) == 1 and len(frases[0].split()) >= 2:   # bucle: «¿cuáles son mis tareas? ×2»
        return ""
    if prompt and len(t.split()) >= 6 and t.lower().strip(" .") in prompt.lower():   # eco de la pista, no habla real
        return ""
    if SI_SUELTO.match(t):
        return "Sí."
    for pat, rep in COMANDOS:
        m = re.match(_INICIO + pat, t, re.I)
        if m:
            nuevo = rep
            if t[len(m.group(1) or "")].isupper():
                nuevo = nuevo[0].upper() + nuevo[1:]
            t = (m.group(1) or "") + nuevo + t[m.end():]
            break
    for pat, rep in FIN:
        t = re.sub(pat, rep, t, flags=re.I)
    return t


def _cuda_dlls() -> None:
    """Windows: las DLL de CUDA (cuBLAS/cuDNN) vienen en paquetes pip nvidia-*; hay que decirle a Python dónde están."""
    import glob
    import os
    import sys
    if os.name != "nt":
        return
    for base in {sys.prefix, os.path.dirname(os.path.dirname(sys.executable))}:
        for d in glob.glob(os.path.join(base, "Lib", "site-packages", "nvidia", "*", "bin")):
            try:
                os.add_dll_directory(d)
            except OSError:
                continue
            os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")


class WhisperSTT:  # pragma: no cover  (requiere el modelo)
    def __init__(self, model_size: str = "base", device: str = "auto", compute_type: str = "int8", language: str = "es") -> None:
        self.model_size, self.device, self.compute_type, self.language = model_size, device, compute_type, language
        self._model = None

    def _load(self):
        if self._model is None:
            if self.device != "cpu":
                _cuda_dlls()
            from faster_whisper import WhisperModel
            try:
                self._model = WhisperModel(self.model_size, device=self.device, compute_type=self.compute_type)
                if self.device != "cpu":  # en Windows CUDA puede "cargar" y fallar al usarse (falta cublas64_12.dll)
                    import numpy as np
                    list(self._model.transcribe(np.zeros(1600, dtype=np.float32), language=self.language)[0])
            except RuntimeError:   # sin CUDA o sin memoria en la GPU: CPU con un modelo que ahí sí es ágil
                cpu_model = "small" if "large" in self.model_size or "turbo" in self.model_size else self.model_size
                self._model = WhisperModel(cpu_model, device="cpu", compute_type="int8")
        return self._model

    PROMPT = ("Agéndame una cita. Cancela, reprograma, borra la tarea, anota, despeja mi agenda, márcala como hecha. "
              "Confírmalo. Qué tengo pendiente. Horarios libres el miércoles, lunes, martes, jueves, viernes, sábado, "
              "domingo, hoy, mañana, a las cinco de la tarde.")

    def transcribe(self, audio, sample_rate: int = 16000, extra_prompt: str = "") -> str:
        """audio: numpy float32 mono en [-1, 1] a 16 kHz. `extra_prompt` sesga el vocabulario (p. ej. el nombre del asistente)."""
        prompt = (extra_prompt + " " + self.PROMPT).strip()
        model = self._load()
        segs, _ = model.transcribe(audio, language=self.language, vad_filter=True,
                                   beam_size=1 if getattr(model.model, "device", "cpu") == "cpu" else 5,
                                   initial_prompt=prompt, condition_on_previous_text=False)
        partes = [s.text.strip() for s in segs
                  if not (s.no_speech_prob > 0.6 and s.avg_logprob < -1.0) and s.compression_ratio <= 2.4]
        return corregir_transcripcion(" ".join(partes), prompt)


class MicRecorder:  # pragma: no cover  (requiere micrófono)
    def __init__(self, sample_rate: int = 16000, frame_ms: int = 30, **detector_kw) -> None:
        self.sr, self.frame_ms, self.kw = sample_rate, frame_ms, detector_kw

    def record_utterance(self):
        import numpy as np
        import sounddevice as sd
        det = EndpointDetector(self.frame_ms, **self.kw)
        n = int(self.sr * self.frame_ms / 1000)
        chunks = []
        with sd.InputStream(samplerate=self.sr, channels=1, dtype="float32", blocksize=n) as stream:
            while det.state != "LISTO":
                data, _ = stream.read(n)
                frame = data[:, 0]
                chunks.append(frame.copy())
                det.feed(frame)
        return (np.concatenate(chunks) if chunks and det.heard_speech else None)
