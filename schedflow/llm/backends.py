"""Backends del modelo de lenguaje local. El LLM sólo CLASIFICA / EXTRAE; nunca decide ni ejecuta.

Interfaz (duck typing):
    available() -> bool
    generate_json(system, user, schema|None) -> str        # texto (se parsea con el PDA)
    choose(prompt, options) -> dict[opción, prob] | None    # probabilidades sobre opciones A/B/C...

OllamaBackend        — servidor local de Ollama (http://127.0.0.1:11434). NO PROBADO en este entorno.
TransformersBackend  — Hugging Face transformers (Qwen2.5-1.5B / Qwen3-1.7B, 4-bit opcional). NO PROBADO aquí.
FakeBackend          — determinista, para pruebas.
"""
from __future__ import annotations

import json
import math
import urllib.request
from typing import Callable

LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def _softmax(logits: dict[str, float]) -> dict[str, float]:
    m = max(logits.values())
    ex = {k: math.exp(v - m) for k, v in logits.items()}
    z = sum(ex.values())
    return {k: v / z for k, v in ex.items()}


class OllamaBackend:
    name = "ollama"

    def __init__(self, model: str = "qwen2.5:1.5b", host: str = "http://127.0.0.1:11434", timeout: float = 30,
                 num_ctx: int = 4096, keep_alive: str = "30m") -> None:
        # num_ctx explícito: sin él Ollama puede reservar el contexto máximo del modelo (p. ej. 256k → decenas de GB)
        # keep_alive: Ollama descarga el modelo tras 5 min sin uso y la siguiente pregunta tarda ~9 s en recargarlo
        self.model, self.host, self.timeout, self.num_ctx = model, host.rstrip("/"), timeout, num_ctx
        self.keep_alive = keep_alive

    def warm(self) -> None:
        """Carga el modelo en memoria (prompt vacío) para que la primera pregunta real no espere la carga."""
        try:
            self._post("/api/generate", {"model": self.model, "prompt": "", "stream": False})
        except Exception:
            pass

    def _post(self, path: str, payload: dict) -> dict:
        payload = {**payload, "keep_alive": self.keep_alive}
        req = urllib.request.Request(f"{self.host}{path}", json.dumps(payload).encode(),
                                     {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            return json.loads(r.read())

    def available(self) -> bool:
        try:
            with urllib.request.urlopen(f"{self.host}/api/tags", timeout=2) as r:
                names = [m["name"] for m in json.loads(r.read()).get("models", [])]
            return any(n == self.model or n.split(":")[0] == self.model.split(":")[0] for n in names)
        except Exception:
            return False

    def generate_json(self, system: str, user: str, schema: dict | None = None) -> str:
        payload = {"model": self.model, "stream": False, "think": False, "options": {"temperature": 0, "num_predict": 256, "num_ctx": self.num_ctx},
                   "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        if schema:
            payload["format"] = schema
        return self._post("/api/chat", payload)["message"]["content"]

    def choose(self, prompt: str, options: list[str]) -> dict[str, float] | None:
        letters = LETTERS[:len(options)]
        body = {"model": self.model, "stream": False, "think": False, "logprobs": True, "top_logprobs": 20,
                "options": {"temperature": 0, "num_predict": 1, "num_ctx": self.num_ctx},
                "messages": [{"role": "user", "content": prompt + "\nResponde sólo con la letra."}]}
        try:
            resp = self._post("/api/chat", body)
        except Exception:
            return None
        lp = resp.get("logprobs")  # según la versión de Ollama; si no viene, devolvemos None
        if not lp:
            return None
        tops = lp[0].get("top_logprobs", [])
        # "A", " A", "a"… son el mismo voto: se suman sus probabilidades (logsumexp), no se pisan entre sí
        got: dict[str, float] = {}
        for t in tops:
            k = t["token"].strip().upper()
            if k in letters:
                got[k] = t["logprob"] if k not in got else max(got[k], t["logprob"]) + math.log1p(math.exp(-abs(got[k] - t["logprob"])))
        if not got:
            return None
        probs = _softmax(got)
        return {options[letters.index(k)]: v for k, v in probs.items()}


class TransformersBackend:
    name = "transformers"

    def __init__(self, model_id: str = "Qwen/Qwen2.5-1.5B-Instruct", load_4bit: bool = False, device: str = "auto") -> None:
        self.model_id, self.load_4bit, self.device = model_id, load_4bit, device
        self._tok = self._model = None

    def _load(self):
        if self._model is None:
            import torch
            from transformers import AutoModelForCausalLM, AutoTokenizer
            kw: dict = {"device_map": self.device}
            if self.load_4bit:
                from transformers import BitsAndBytesConfig
                kw["quantization_config"] = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_compute_dtype=torch.float16)
            else:
                kw["torch_dtype"] = "auto"
            self._tok = AutoTokenizer.from_pretrained(self.model_id)
            self._model = AutoModelForCausalLM.from_pretrained(self.model_id, **kw)
        return self._tok, self._model

    def available(self) -> bool:
        try:
            self._load()
            return True
        except Exception:
            return False

    def _chat_ids(self, system: str | None, user: str, tok):
        msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": user}]
        return tok.apply_chat_template(msgs, add_generation_prompt=True, return_tensors="pt")

    def generate_json(self, system: str, user: str, schema: dict | None = None) -> str:
        import torch
        tok, model = self._load()
        ids = self._chat_ids(system, user, tok).to(model.device)
        with torch.no_grad():
            out = model.generate(ids, max_new_tokens=256, do_sample=False)
        return tok.decode(out[0][ids.shape[1]:], skip_special_tokens=True)

    def choose(self, prompt: str, options: list[str]) -> dict[str, float] | None:
        import torch
        tok, model = self._load()
        letters = LETTERS[:len(options)]
        ids = self._chat_ids(None, prompt + "\nResponde sólo con la letra.", tok).to(model.device)
        with torch.no_grad():
            logits = model(ids).logits[0, -1]
        scores = {}
        for i, L in enumerate(letters):
            tid = tok.encode(L, add_special_tokens=False)[0]
            scores[options[i]] = float(logits[tid])
        return _softmax(scores)


class FakeBackend:
    """Backend de pruebas. `intent_fn(text) -> (opción, prob) | None`, `json_fn(user) -> str`."""
    name = "fake"

    def __init__(self, intent_fn: Callable | None = None, json_fn: Callable | None = None, up: bool = True) -> None:
        self.intent_fn, self.json_fn, self.up = intent_fn, json_fn, up
        self.calls: list[str] = []

    def available(self) -> bool:
        return self.up

    def generate_json(self, system, user, schema=None) -> str:
        self.calls.append("json")
        return self.json_fn(user) if self.json_fn else "{}"

    def choose(self, prompt, options):
        self.calls.append("choose")
        if not self.intent_fn:
            return None
        # el prompt termina con "Mensaje: <texto>\n..." — pasamos todo el prompt
        r = self.intent_fn(prompt)
        if not r:
            return None
        label, p = r
        rest = (1 - p) / max(1, len(options) - 1)
        return {o: (p if o == label else rest) for o in options}
