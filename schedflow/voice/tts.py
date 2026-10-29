"""Texto → voz local. pyttsx3 (usa voces del sistema) o Piper (neuronal, offline). NO PROBADO aquí (sin audio)."""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile


_MIN = {"00": "", "15": " y cuarto", "30": " y media", "45": " cuarenta y cinco"}


def _hour_words(m: re.Match) -> str:
    """«11:00 am» → «11 de la mañana»; «12:30 pm» → «12 y media del mediodía»; «7:15 pm» → «7 y cuarto de la noche»."""
    h, mm, ap = int(m.group(1)), m.group(2), (m.group(3) or "").lower().replace(".", "")
    mins = _MIN.get(mm, f" {int(mm)}")
    if not ap:
        return f"{h}{mins}"
    if ap == "am":
        part = "de la madrugada" if h < 6 or h == 12 else "de la mañana"
    else:
        part = "del mediodía" if h == 12 else ("de la tarde" if h < 7 else "de la noche")
    return f"{h}{mins} {part}"


def clean_for_speech(text: str) -> str:
    """Quita adornos que suenan mal al leerse en voz alta."""
    t = text.replace("✅", "").replace("•", ",").replace("🎉", "")
    t = re.sub(r"\b(\d{1,2}):([0-5]\d)\s*(a\.?\s?m\.?|p\.?\s?m\.?)?(?=\W|$)", _hour_words, t, flags=re.I)
    t = re.sub(r"\$\s?(\d+(?:\.\d+)?)", r"\1 pesos", t)
    t = re.sub(r"#(\d+)", r"número \1", t)
    t = re.sub(r"\((?:sí/no)\)", "", t)
    t = re.sub(r"\s*\n+\s*", ". ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return re.sub(r"\.\s*\.", ".", t)


def split_for_tts(text: str, limit: int = 220) -> list[str]:
    """Parte el texto en trozos ≤ `limit`: primero por frases/renglones, luego por comas y, si hace falta, por palabras."""
    out: list[str] = []
    for sent in re.split(r"(?<=[.!?…:;])\s+|\n+", text):
        sent = sent.strip()
        while len(sent) > limit:
            cut = max(sent.rfind(", ", 0, limit), sent.rfind(" ", 0, limit))
            cut = cut if cut > limit // 3 else limit
            out.append(sent[:cut].strip(" ,"))
            sent = sent[cut:].strip(" ,")
        if sent:
            out.append(sent)
    return out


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

    def __init__(self, model_path: str, binary: str = "piper", length_scale: float = 1.0) -> None:
        self.model, self.binary, self.length_scale = model_path, binary, length_scale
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

    def synthesize(self, text: str):
        """Texto → (audio int16 numpy, sample_rate).

        Se sintetiza por trozos (frases de ≤ 220 caracteres): un texto muy largo de una sola vez agota la memoria
        de onnxruntime («Failed to allocate memory… ConvTranspose»)."""
        import numpy as np
        from piper import SynthesisConfig
        cfg, sr = SynthesisConfig(length_scale=self.length_scale), self._voice.config.sample_rate
        pause = np.zeros(int(sr * 0.12), dtype=np.int16)
        parts: list = []
        for piece in split_for_tts(clean_for_speech(text)):
            for c in self._voice.synthesize(piece, cfg):
                parts.append(c.audio_int16_array)
            parts.append(pause)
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
