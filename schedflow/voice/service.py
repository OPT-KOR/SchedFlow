"""Servicio de voz para la app (web/Electron): audio → Whisper → palabra de activación → agente → Piper → audio.

Modos de escucha (los decide el cliente según lo que está pasando; el servidor sólo los endurece):
  · despertar     — el asistente está en reposo: sólo responde si oye su nombre («Jarvis, …»).
  · conversacion  — acaba de preguntar algo (o hay un flujo abierto): no hace falta el nombre.
  · interrupcion  — el asistente está hablando: sólo se corta si oye su nombre (y no es su propio eco).
"""
from __future__ import annotations

import io
import json
import re
import threading
import wave
from difflib import SequenceMatcher
from pathlib import Path

from ..agent import Agent
from .loop import VoiceSession
from .stt import normalize_spoken
from .wake import WakeWord, _plain

MODES = ("despertar", "conversacion", "interrupcion")


def wav_to_float(data: bytes):
    import numpy as np
    with wave.open(io.BytesIO(data)) as w:
        sr, ch, width, n = w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes()
        raw = w.readframes(n)
    if width != 2:
        raise ValueError("Se espera WAV PCM de 16 bits")
    a = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768
    if ch > 1:
        a = a.reshape(-1, ch).mean(axis=1)
    if sr != 16000:
        a = np.interp(np.arange(0, len(a), sr / 16000), np.arange(len(a)), a).astype(np.float32)
    return a


def float_to_wav(audio_int16, sr: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(audio_int16.tobytes())
    return buf.getvalue()


def _norm_words(t: str) -> str:
    return " ".join(_plain(w) for w in t.split() if _plain(w))


def is_echo(heard: str, speaking: str) -> bool:
    """¿Lo que oyó el micrófono es el propio asistente hablando? (las bocinas se cuelan al micro)."""
    h, s = _norm_words(heard), _norm_words(speaking)
    if not h or not s:
        return False
    if h in s:
        return True
    m = SequenceMatcher(None, h, s).find_longest_match(0, len(h), 0, len(s))
    return m.size >= 0.6 * len(h)


class VoiceService:
    def __init__(self, agent: Agent, assistant: str, stt, voices_dir: Path, default_voice: str | None = None) -> None:
        self.agent, self.stt, self.voices_dir = agent, stt, Path(voices_dir)
        self.wake = WakeWord(assistant)
        self.assistant = assistant
        self.voice = default_voice
        self._sessions: dict[str, VoiceSession] = {}
        self._tts: dict[str, object] = {}
        self._lock = threading.Lock()
        self._tts_lock = threading.Lock()          # una síntesis a la vez (la sesión de onnxruntime es compartida)

    # ------------------------------------------------------------------ escuchar
    def _session(self, sid: str) -> VoiceSession:
        if sid not in self._sessions:
            self._sessions[sid] = VoiceSession(self.agent, None, None, sesion=sid)
        return self._sessions[sid]

    def sync_estado(self, sid: str, estado: str | None) -> None:
        """Un mensaje ESCRITO (p. ej. el correo) avanzó la conversación: la sesión de voz debe saberlo, o el siguiente
        audio se interpretaría como si aún se pidiera el correo."""
        if sid in self._sessions:
            self._sessions[sid].estado = estado or "INICIO"

    def transcribe(self, wav: bytes, estado: str = "INICIO") -> str:
        extra = self.wake.whisper_prompt()
        if estado == "CONFIRMACION":       # lo esperable es un «sí»/«no»: sin pista, un «sí» corto sale «See ya.»/«Sir.»
            extra += " ¿Lo confirmo? Sí, confírmalo. No, déjalo así."
        return self.stt.transcribe(wav_to_float(wav), extra_prompt=extra)

    def listen(self, sid: str, wav: bytes, mode: str = "despertar", speaking: str = "") -> dict:
        heard = self.transcribe(wav, self._session(sid).estado)
        return self.handle_heard(sid, heard, mode, speaking)

    def handle_heard(self, sid: str, heard: str, mode: str = "despertar", speaking: str = "") -> dict:
        out = self._handle_heard(sid, heard, mode, speaking)
        log = getattr(self.agent, "turnlog", None)
        if log:
            try:
                log.write({"tipo": "voz", "sesion": sid, "modo": out.get("modo"), "oido": heard,
                           "ignorado": out.get("ignorado"), "motivo": out.get("motivo"), "activado": out.get("activado"),
                           "correo": out.get("correo")})
            except Exception:
                pass
        return out

    def _route(self, vs: VoiceSession, heard: str, mode: str, speaking: str) -> tuple[dict, str | None]:
        """Reglas del nombre/eco: (respuesta base, lo que hay que mandar al agente o None si no se le manda nada)."""
        if mode not in MODES:
            mode = "despertar"
        if mode == "despertar" and vs.estado != "INICIO":   # hay un flujo abierto: no exigir el nombre
            mode = "conversacion"
        out = {"oido": heard, "modo": mode, "activado": False, "ignorado": False, "respuesta": None,
               "estado": vs.estado, "correo": None, "terminar": False, "accion": None, "animacion": None}
        if not heard.strip():
            return {**out, "ignorado": True, "motivo": "silencio"}, None
        w = self.wake.detect(heard)
        if mode == "interrupcion":
            if is_echo(heard, speaking):          # aunque traiga el nombre: es el asistente oyéndose a sí mismo
                return {**out, "ignorado": True, "motivo": "eco"}, None
            if not w.found:
                return {**out, "ignorado": True, "motivo": "sin_nombre"}, None
        elif mode == "despertar" and not w.found:
            return {**out, "ignorado": True, "motivo": "sin_nombre"}, None
        out["activado"] = w.found
        request = w.rest if w.found else heard
        if not request.strip():
            return {**out, "respuesta": "¿Sí? Dime."}, None
        return out, request

    def anticipar(self, sid: str, heard: str, mode: str = "despertar", speaking: str = "") -> str | None:
        """La animación que saldrá si esto confirma una acción pendiente (ver Agent.anticipar). No ejecuta nada."""
        _, request = self._route(self._session(sid), heard, mode, speaking)
        return self.agent.anticipar(sid, normalize_spoken(request)) if request else None

    def _handle_heard(self, sid: str, heard: str, mode: str = "despertar", speaking: str = "") -> dict:
        vs = self._session(sid)
        out, request = self._route(vs, heard, mode, speaking)
        if request is None:
            return out
        with self._lock:
            text, done = vs.turn_text(request)
        return {**out, "respuesta": text, "estado": vs.estado, "correo": vs._last_email, "terminar": done,
                "accion": vs.last_accion, "animacion": vs.last_animacion}

    # ------------------------------------------------------------------ hablar
    KOKORO_VOICES = ("em_alex", "ef_dora", "em_santa")     # voces en español de Kokoro v1.0

    def kokoro_installed(self) -> bool:
        d = self.voices_dir / "kokoro"
        if not ((d / "kokoro-v1.0.onnx").exists() and (d / "voices-v1.0.bin").exists()):
            return False
        import importlib.util
        return importlib.util.find_spec("kokoro_onnx") is not None

    def installed_voices(self) -> list[str]:
        """Kokoro primero (si está su modelo en voices/kokoro/), luego las voces de Piper."""
        kokoro = [f"kokoro-{v}" for v in self.KOKORO_VOICES] if self.kokoro_installed() else []
        return kokoro + sorted(p.stem for p in self.voices_dir.glob("*.onnx") if p.with_suffix(".onnx.json").exists())

    def _tts_for(self, voice: str | None):
        voice = voice or self.voice or (self.installed_voices() or [None])[0]
        if voice is None:
            raise RuntimeError("No hay voces instaladas en voices/ (Piper o Kokoro)")
        if voice not in self._tts:
            self._tts.clear()                        # una sola voz cargada a la vez (cada una pesa ~100 MB + sesión)
            if voice.startswith("kokoro-"):
                from .tts import KokoroTTS
                self._tts[voice] = KokoroTTS(str(self.voices_dir / "kokoro"), voice.removeprefix("kokoro-"))
            else:
                from .tts import PiperTTS
                self._tts[voice] = PiperTTS(str(self.voices_dir / f"{voice}.onnx"))
        return self._tts[voice]

    def speak_wav(self, text: str, voice: str | None = None, speed: float = 1.0, limpio: bool = False) -> bytes:
        """`limpio=True`: `text` es una de las frases que dio `frases()` (ya normalizada; no se vuelve a procesar)."""
        with self._tts_lock:
            tts = self._tts_for(voice)
            tts.length_scale = 1 / max(0.5, min(2.0, speed))
            audio, sr = tts.synthesize(text, limpio=limpio)
        return float_to_wav(audio, sr)

    @staticmethod
    def frases(text: str) -> list[str]:
        """Respuesta de pantalla → frases ya listas para decir, para hablar «en streaming»: la app pide el audio de la
        primera (corta, se sintetiza enseguida) y empieza a sonar mientras se generan las demás."""
        from .habla import frases
        from .tts import clean_for_speech
        return frases(clean_for_speech(text), primera=90, resto=220)

    # ------------------------------------------------------------------ catálogo de voces
    def catalog(self, prefix: str = "es_") -> list[dict]:
        """Voces de Piper disponibles para descargar (requiere internet sólo en este paso)."""
        from urllib.request import urlopen
        from piper.download_voices import VOICES_JSON
        with urlopen(VOICES_JSON, timeout=20) as r:
            data = json.load(r)
        installed = set(self.installed_voices())
        out = []
        for key, v in sorted(data.items()):
            if not key.startswith(prefix):
                continue
            size = sum(f.get("size_bytes", 0) for name, f in v.get("files", {}).items() if name.endswith(".onnx"))
            out.append({"id": key, "idioma": v.get("language", {}).get("name_native", ""),
                        "region": v.get("language", {}).get("country_english", ""), "calidad": v.get("quality"),
                        "mb": round(size / 1e6), "instalada": key in installed})
        return out

    def download(self, voice: str) -> None:
        if not re.fullmatch(r"[a-z]{2}_[A-Z]{2}-[A-Za-z0-9_]+-(x_low|low|medium|high)", voice):
            raise ValueError("Nombre de voz inválido")
        from piper.download_voices import download_voice
        self.voices_dir.mkdir(parents=True, exist_ok=True)
        download_voice(voice, self.voices_dir)
