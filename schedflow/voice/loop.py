"""Conversación hablada: micrófono → Whisper → agente (autómatas) → TTS. El agente es el mismo que el del chat."""
from __future__ import annotations

from ..agent import Agent, animacion_de
from ..automata.nfa_dfa import KeywordMatcher
from .stt import normalize_spoken, normalize_spoken_email

_EXIT = KeywordMatcher({"SALIR": ["salir", "adios", "terminar", "terminar conversacion", "hasta luego", "colgar"]})
# El correo dictado casi nunca sale exacto (Whisper con nombres y dominios): mejor pedir que lo escriban.
TYPE_TIP = " Escríbelo abajo, por favor, para que no se me escape ninguna letra."


class VoiceSession:
    def __init__(self, agent: Agent, stt, tts, recorder=None, sesion: str = "voz") -> None:
        self.agent, self.stt, self.tts, self.recorder, self.sesion = agent, stt, tts, recorder, sesion
        self.estado = "INICIO"   # lo que el agente pidió en el turno anterior (p. ej. PEDIR_CORREO)
        self._last_email: str | None = None
        self.last_accion: str | None = None   # «cambiar_voz»… la ejecuta la app de escritorio
        self.last_animacion: str | None = None  # «agendar», «tirar»…: la muestra la app (ver agent.animacion_de)

    def _asking_email(self, heard: str) -> bool:
        # Sólo es correo dictado si suena a correo: «no, mejor déjalo así» o «anota…» no se pegan en «nomejordejaloasi»
        h = heard.lower()
        if self.estado.endswith("CORREO"):
            return any(k in h for k in ("roba", "@", "punto com", "mail", "outlook", "yahoo"))
        # al reprogramar/cancelar se pide «correo o teléfono»: sólo es correo si se dictó una arroba
        return self.estado.endswith("IDENTIFICADOR") and "roba" in h

    def turn_text(self, heard: str) -> tuple[str, bool]:
        """Procesa lo escuchado. Devuelve (respuesta, ¿terminar?)."""
        self.last_accion = self.last_animacion = None
        if not heard.strip():
            return "No te escuché bien, ¿puedes repetirlo?", False
        if "SALIR" in _EXIT.scan(normalize_spoken(heard)) and len(heard.split()) <= 4:
            return "Hasta luego.", True
        email_mode = self._asking_email(heard)
        heard = normalize_spoken_email(heard) if email_mode else normalize_spoken(heard)
        self._last_email = heard if email_mode else None
        r = self.agent.handle(self.sesion, heard)
        self.last_accion = r.accion
        self.last_animacion = animacion_de(r.trace)
        self.estado = r.estado or "INICIO"
        text = r.text
        if self.estado.endswith("CORREO") and TYPE_TIP.strip() not in text:   # pide (o vuelve a pedir) el correo
            text += TYPE_TIP
        return text, False

    def run(self) -> None:  # pragma: no cover  (requiere audio)
        self.tts.speak("Hola, soy tu asistente de citas. ¿En qué te ayudo?")
        while True:
            audio = self.recorder.record_utterance()
            if audio is None:
                continue
            heard = self.stt.transcribe(audio)
            print(f"🎤 {heard}")
            reply, done = self.turn_text(heard)
            if self._last_email:
                print(f"   ✉️  entendí el correo como: {self._last_email}")
            print(f"🤖 {reply}")
            self.tts.speak(reply)
            if done:
                return
