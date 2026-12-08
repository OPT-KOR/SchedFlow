"""Texto → voz local. pyttsx3 (usa voces del sistema) o Piper (neuronal, offline). NO PROBADO aquí (sin audio)."""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile

from .estilo import hablado
from .habla import frases, para_hablar


def clean_for_speech(text: str) -> str:
    """Texto de pantalla → cómo se dice: primero el estilo hablado (`estilo.hablado`), luego horas/fechas/símbolos
    (`habla.para_hablar`)."""
    return para_hablar(hablado(text))


def _env_float(name: str) -> float | None:
    try:
        return float(os.environ[name])
    except (KeyError, ValueError):
        return None


def _trim(audio, sr: int, keep: float = 0.03, thr: int = 300):
    """Quita el silencio de los bordes de una frase (deja `keep` s) para que las pausas las decida `SENTENCE_PAUSE`."""
    import numpy as np
    loud = np.flatnonzero(np.abs(audio.astype(np.int32)) > thr)
    if loud.size == 0:
        return audio[:0]
    pad = int(sr * keep)
    return audio[max(0, loud[0] - pad):loud[-1] + 1 + pad]


class Pyttsx3TTS:  # pragma: no cover
    def __init__(self, rate: int = 170, voice_hint: str = "spanish") -> None:
        import pyttsx3
        self.engine = pyttsx3.init()
        self.engine.setProperty("rate", rate)
        for v in self.engine.getProperty("voices"):
            if voice_hint in (v.name + " " + "".join(getattr(v, "languages", []) or [])).lower() or "es" == v.id[-2:]:
                self.engine.setProperty("voice", v.id)
                break

    def speak(self, text: str) -> None:
        self.engine.say(clean_for_speech(text))
        self.engine.runAndWait()


class PiperTTS:  # pragma: no cover
    """Voz neuronal offline. Modelo .onnx de español (p. ej. voices/es_MX-claude-high.onnx).

    Usa el paquete `piper-tts` (Windows/Linux/macOS) y reproduce con sounddevice; si el paquete no está,
    cae al binario `piper` + reproductor del sistema."""

    SENTENCE_PAUSE = 0.22                            # s entre frases (antes 0.12 s entre CADA pedazo, incluso a media frase)

    def __init__(self, model_path: str, binary: str = "piper", length_scale: float = 1.0,
                 noise_scale: float | None = None, noise_w_scale: float | None = None) -> None:
        """noise_scale (expresividad) y noise_w_scale (variación del ritmo): None = los del modelo. Se pueden fijar con
        JARVIS_TTS_NOISE / JARVIS_TTS_NOISE_W para probar voces más «vivas» sin tocar código."""
        self.model, self.binary, self.length_scale = model_path, binary, length_scale
        self.noise_scale = noise_scale if noise_scale is not None else _env_float("JARVIS_TTS_NOISE")
        self.noise_w_scale = noise_w_scale if noise_w_scale is not None else _env_float("JARVIS_TTS_NOISE_W")
        try:
            from piper import PiperVoice
            self._voice = PiperVoice.load(model_path)
            self._lean_session(model_path)
        except ImportError:
            self._voice = None
            if not shutil.which(binary):
                raise RuntimeError("Instala `pip install piper-tts` o el binario 'piper' (https://github.com/rhasspy/piper)")

    def _lean_session(self, model_path: str) -> None:
        """Sesión de onnxruntime sin «arena»: por defecto reserva memoria que nunca devuelve (llegó a varios GB y,
        con la laptop justa de memoria, la síntesis fallaba con «Failed to allocate memory»)."""
        try:
            import onnxruntime as ort
            so = ort.SessionOptions()
            so.enable_cpu_mem_arena = False
            so.enable_mem_pattern = False
            self._voice.session = ort.InferenceSession(model_path, sess_options=so, providers=["CPUExecutionProvider"])
        except Exception:
            pass                                     # si algo cambia en piper/onnxruntime, se queda la sesión original

    def synthesize(self, text: str, limpio: bool = False):
        """Texto → (audio int16 numpy, sample_rate). `limpio=True`: el texto ya es una frase de `VoiceService.frases`.

        Para que no suene «a pedazos»:
        - Se le pasan a Piper frases COMPLETAS (agrupadas por `habla.frases`); antes se cortaba también en «:» y «;»
          y cada pedazo arrancaba la entonación desde cero.
        - Se recorta el silencio que Piper deja al inicio/fin de cada frase y sólo se pone una pausa natural entre
          frases (`SENTENCE_PAUSE`), nunca a media frase.
        - Se sigue sintetizando por trozos acotados: un texto muy largo de una sola vez agota la memoria de
          onnxruntime («Failed to allocate memory… ConvTranspose»)."""
        import numpy as np
        from piper import SynthesisConfig
        cfg = SynthesisConfig(length_scale=self.length_scale, noise_scale=self.noise_scale,
                              noise_w_scale=self.noise_w_scale)
        sr = self._voice.config.sample_rate
        pause = np.zeros(int(sr * self.SENTENCE_PAUSE), dtype=np.int16)
        parts: list = []
        for piece in ([text] if limpio else frases(clean_for_speech(text))):
            for c in self._voice.synthesize(piece, cfg):
                if parts:
                    parts.append(pause)
                parts.append(_trim(c.audio_int16_array, sr))
        return (np.concatenate(parts) if parts else np.zeros(0, dtype=np.int16)), sr

    def speak(self, text: str) -> None:
        if self._voice is not None:
            import sounddevice as sd
            audio, sr = self.synthesize(text)
            sd.play(audio, sr)
            sd.wait()
            return
        with tempfile.TemporaryDirectory() as d:  # NamedTemporaryFile no se puede reabrir en Windows
            wav = f"{d}/out.wav"
            subprocess.run([self.binary, "--model", self.model, "--output_file", wav],
                           input=clean_for_speech(text).encode(), check=True, capture_output=True)
            player = shutil.which("aplay") or shutil.which("afplay") or shutil.which("paplay")
            if player:
                subprocess.run([player, wav], check=False)


class KokoroTTS:  # pragma: no cover
    """Kokoro v1.0 (82M, Apache 2.0) con `kokoro-onnx`: más natural que Piper, ~0.25× tiempo real en CPU.

    Un solo modelo (voices/kokoro/kokoro-v1.0.onnx + voices-v1.0.bin) sirve a todas sus voces: se carga una vez y se
    comparte entre instancias. Misma interfaz que PiperTTS (`length_scale`, `synthesize`)."""

    SENTENCE_PAUSE = PiperTTS.SENTENCE_PAUSE
    _models: dict[str, object] = {}

    def __init__(self, model_dir: str, voice: str, lang: str = "es-419", length_scale: float = 1.0) -> None:
        """lang: fonemas de espeak; «es-419» = español latinoamericano (seseo: «diez» con s, no con z)."""
        from kokoro_onnx import Kokoro
        key = str(model_dir)
        if key not in self._models:
            self._models[key] = Kokoro(f"{model_dir}/kokoro-v1.0.onnx", f"{model_dir}/voices-v1.0.bin")
        self._k, self.voice, self.lang, self.length_scale = self._models[key], voice, lang, length_scale

    def synthesize(self, text: str, limpio: bool = False):
        """Texto → (audio int16 numpy, sample_rate) (`limpio` como en PiperTTS). Frases completas, sin silencios en los bordes (como PiperTTS)."""
        import numpy as np
        speed = max(0.5, min(2.0, 1 / self.length_scale))
        parts: list = []
        sr = 24000
        for piece in ([text] if limpio else frases(clean_for_speech(text))):
            audio, sr = self._k.create(piece, voice=self.voice, speed=speed, lang=self.lang)
            a = (np.clip(audio, -1, 1) * 32767).astype(np.int16)
            if parts:
                parts.append(np.zeros(int(sr * self.SENTENCE_PAUSE), dtype=np.int16))
            parts.append(_trim(a, sr))
        return (np.concatenate(parts) if parts else np.zeros(0, dtype=np.int16)), sr

    def speak(self, text: str) -> None:
        import sounddevice as sd
        audio, sr = self.synthesize(text)
        sd.play(audio, sr)
        sd.wait()

