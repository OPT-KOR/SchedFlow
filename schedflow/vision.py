"""Visión local: «Jarvis, ¿qué ves?». YOLOv10n (ONNX, 9 MB, 80 clases COCO) en CPU con onnxruntime.

La página toma un cuadro de la cámara, lo escala a 640×640 con bordes grises (letterbox) y manda los bytes RGB.
YOLOv10 no necesita NMS: la salida ya son ≤300 cajas (x1, y1, x2, y2, confianza, clase).
"""
from __future__ import annotations

import threading
from pathlib import Path

import numpy as np

SIZE = 640
# COCO en español: (singular, plural, género)
ES = [
    ("persona", "personas", "f"), ("bicicleta", "bicicletas", "f"), ("carro", "carros", "m"), ("moto", "motos", "f"),
    ("avión", "aviones", "m"), ("autobús", "autobuses", "m"), ("tren", "trenes", "m"), ("camión", "camiones", "m"),
    ("barco", "barcos", "m"), ("semáforo", "semáforos", "m"), ("hidrante", "hidrantes", "m"),
    ("señal de alto", "señales de alto", "f"), ("parquímetro", "parquímetros", "m"), ("banca", "bancas", "f"),
    ("pájaro", "pájaros", "m"), ("gato", "gatos", "m"), ("perro", "perros", "m"), ("caballo", "caballos", "m"),
    ("borrego", "borregos", "m"), ("vaca", "vacas", "f"), ("elefante", "elefantes", "m"), ("oso", "osos", "m"),
    ("cebra", "cebras", "f"), ("jirafa", "jirafas", "f"), ("mochila", "mochilas", "f"), ("paraguas", "paraguas", "m"),
    ("bolsa", "bolsas", "f"), ("corbata", "corbatas", "f"), ("maleta", "maletas", "f"), ("frisbee", "frisbees", "m"),
    ("esquís", "esquís", "m"), ("snowboard", "snowboards", "m"), ("pelota", "pelotas", "f"), ("papalote", "papalotes", "m"),
    ("bate", "bates", "m"), ("guante de béisbol", "guantes de béisbol", "m"), ("patineta", "patinetas", "f"),
    ("tabla de surf", "tablas de surf", "f"), ("raqueta", "raquetas", "f"), ("botella", "botellas", "f"),
    ("copa", "copas", "f"), ("taza", "tazas", "f"), ("tenedor", "tenedores", "m"), ("cuchillo", "cuchillos", "m"),
    ("cuchara", "cucharas", "f"), ("tazón", "tazones", "m"), ("plátano", "plátanos", "m"), ("manzana", "manzanas", "f"),
    ("sándwich", "sándwiches", "m"), ("naranja", "naranjas", "f"), ("brócoli", "brócolis", "m"),
    ("zanahoria", "zanahorias", "f"), ("hot dog", "hot dogs", "m"), ("pizza", "pizzas", "f"), ("dona", "donas", "f"),
    ("pastel", "pasteles", "m"), ("silla", "sillas", "f"), ("sillón", "sillones", "m"), ("planta", "plantas", "f"),
    ("cama", "camas", "f"), ("mesa", "mesas", "f"), ("excusado", "excusados", "m"), ("pantalla", "pantallas", "f"),
    ("laptop", "laptops", "f"), ("mouse", "mouses", "m"), ("control remoto", "controles remotos", "m"),
    ("teclado", "teclados", "m"), ("celular", "celulares", "m"), ("microondas", "microondas", "m"),
    ("horno", "hornos", "m"), ("tostador", "tostadores", "m"), ("lavabo", "lavabos", "m"),
    ("refrigerador", "refrigeradores", "m"), ("libro", "libros", "m"), ("reloj", "relojes", "m"),
    ("florero", "floreros", "m"), ("tijeras", "tijeras", "f"), ("osito de peluche", "ositos de peluche", "m"),
    ("secadora de pelo", "secadoras de pelo", "f"), ("cepillo de dientes", "cepillos de dientes", "m"),
]
_NUM = {2: "dos", 3: "tres", 4: "cuatro", 5: "cinco", 6: "seis", 7: "siete", 8: "ocho", 9: "nueve", 10: "diez"}
# un toque de humor según lo que aparece (es una demo)
_JOKES = [
    ({"persona"}, {"celular"}, "¿Me vas a tomar una foto? Sal bien, ¿eh?"),
    ({"persona"}, {"taza"}, "Buen café, supongo. A mí con electricidad me basta."),
    ({"gato"}, set(), "¡Un gato! Lo saludo, pero seguro me ignora."),
    ({"perro"}, set(), "¡Un perrito! Ese sí me cae bien."),
    ({"persona"}, {"laptop"}, "Se nota que estás trabajando duro."),
    ({"persona"}, {"libro"}, "Leyendo, qué bien. ¿Agendo un rato de lectura?"),
]


def _phrase(i: int, n: int) -> str:
    sing, plur, g = ES[i]
    if n == 1:
        return ("una " if g == "f" else "un ") + sing
    return f"{_NUM.get(n, str(n))} {plur}"


def describe(dets: list[dict]) -> str:
    """[{clase, conf}] → «Veo a una persona, un celular y dos tazas.»"""
    if not dets:
        return ("No reconozco nada en particular. Acércame el objeto o prende más luz. "
                "(Distingo unos 80 tipos de cosas: personas, celulares, tazas, libros, laptops…)")
    counts: dict[int, int] = {}
    for d in dets:
        counts[d["clase"]] = counts.get(d["clase"], 0) + 1
    order = sorted(counts, key=lambda c: (c != 0, -counts[c], c))          # personas primero
    parts = [_phrase(c, counts[c]) for c in order[:6]]
    lista = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " y " + parts[-1]
    texto = ("Veo a " if order[0] == 0 else "Veo ") + lista + "."
    if list(counts) == [0] and counts[0] == 1:
        texto += " Supongo que eres tú. ¡Hola!"
    names = {ES[c][0] for c in counts}
    for need, extra, joke in _JOKES:
        if need <= names and extra <= names:
            texto += " " + joke
            break
    return texto


class Detector:
    def __init__(self, model_path: str | Path, conf: float = 0.4) -> None:
        self.model_path, self.conf = Path(model_path), conf
        self._sess = None
        self._lock = threading.Lock()

    @property
    def available(self) -> bool:
        return self.model_path.exists()

    def _session(self):
        if self._sess is None:
            import onnxruntime as ort
            so = ort.SessionOptions()
            so.enable_cpu_mem_arena = False          # la laptop anda justa de memoria comprometida (ver voz/Piper)
            self._sess = ort.InferenceSession(str(self.model_path), so, providers=["CPUExecutionProvider"])
        return self._sess

    def detect(self, rgb: bytes | np.ndarray) -> list[dict]:
        """`rgb`: 640×640×3 bytes (letterbox ya hecho por la página). Cajas en coordenadas de esa imagen."""
        img = np.frombuffer(rgb, dtype=np.uint8) if isinstance(rgb, (bytes, bytearray)) else np.asarray(rgb, np.uint8)
        if img.size != SIZE * SIZE * 3:
            raise ValueError(f"se esperaban {SIZE}x{SIZE} RGB")
        x = img.reshape(SIZE, SIZE, 3).transpose(2, 0, 1)[None].astype(np.float32) / 255.0
        with self._lock:
            sess = self._session()
            out = sess.run(None, {sess.get_inputs()[0].name: x})[0][0]      # (300, 6)
        dets = []
        for x1, y1, x2, y2, score, cls in out:
            if score >= self.conf and 0 <= int(cls) < len(ES):
                dets.append({"clase": int(cls), "nombre": ES[int(cls)][0], "conf": round(float(score), 2),
                             "caja": [round(float(v)) for v in (x1, y1, x2, y2)]})
        return dets
