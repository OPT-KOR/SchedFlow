"""Acciones en la computadora del dueño: abrir sitios y apps, buscar en la web y poner música.

Seguridad: sólo LISTA BLANCA (sitios y apps conocidos) y búsquedas con la consulta escapada en la URL. Nunca se
ejecuta un comando armado con lo que dijo el usuario. Sin `opener` (pruebas) no abre nada: sólo registra.
"""
from __future__ import annotations

import os
import re
from typing import Callable
from urllib.parse import quote, quote_plus

from ..automata.text import normalize

SITES = {
    "youtube": ("YouTube", "https://www.youtube.com"),
    "google": ("Google", "https://www.google.com"),
    "gmail": ("Gmail", "https://mail.google.com"),
    "correo": ("Gmail", "https://mail.google.com"),
    "google calendar": ("Google Calendar", "https://calendar.google.com"),
    "calendario de google": ("Google Calendar", "https://calendar.google.com"),
    "notion": ("Notion", "https://www.notion.so"),
    "whatsapp": ("WhatsApp Web", "https://web.whatsapp.com"),
    "facebook": ("Facebook", "https://www.facebook.com"),
    "instagram": ("Instagram", "https://www.instagram.com"),
    "tiktok": ("TikTok", "https://www.tiktok.com"),
    "github": ("GitHub", "https://github.com"),
    "netflix": ("Netflix", "https://www.netflix.com"),
    "maps": ("Google Maps", "https://maps.google.com"),
    "google maps": ("Google Maps", "https://maps.google.com"),
    "mapas": ("Google Maps", "https://maps.google.com"),
    "drive": ("Google Drive", "https://drive.google.com"),
    "google drive": ("Google Drive", "https://drive.google.com"),
    "classroom": ("Classroom", "https://classroom.google.com"),
    "outlook": ("Outlook", "https://outlook.live.com"),
    "chatgpt": ("ChatGPT", "https://chatgpt.com"),
    "claude": ("Claude", "https://claude.ai"),
    "wikipedia": ("Wikipedia", "https://es.wikipedia.org"),
    "traductor": ("el traductor", "https://translate.google.com"),
    "amazon": ("Amazon", "https://www.amazon.com.mx"),
    "mercado libre": ("Mercado Libre", "https://www.mercadolibre.com.mx"),
}
APPS = {
    "calculadora": ("la calculadora", "calc.exe"),
    "bloc de notas": ("el bloc de notas", "notepad.exe"),
    "notas": ("el bloc de notas", "notepad.exe"),
    "paint": ("Paint", "mspaint.exe"),
    "explorador": ("el explorador de archivos", "explorer.exe"),
    "explorador de archivos": ("el explorador de archivos", "explorer.exe"),
    "archivos": ("el explorador de archivos", "explorer.exe"),
    "mis archivos": ("el explorador de archivos", "explorer.exe"),
    "configuracion": ("la configuración", "ms-settings:"),
    "ajustes": ("la configuración", "ms-settings:"),
    "camara": ("la cámara", "microsoft.windows.camera:"),
    "reloj": ("el reloj", "ms-clock:"),
    "alarmas": ("el reloj", "ms-clock:"),
    "spotify": ("Spotify", "spotify:"),
    "word": ("Word", "winword.exe"),
    "excel": ("Excel", "excel.exe"),
    "powerpoint": ("PowerPoint", "powerpnt.exe"),
}
SEARCH = {
    "google": ("Google", "https://www.google.com/search?q={}"),
    "internet": ("Google", "https://www.google.com/search?q={}"),
    "la web": ("Google", "https://www.google.com/search?q={}"),
    "youtube": ("YouTube", "https://www.youtube.com/results?search_query={}"),
    "wikipedia": ("Wikipedia", "https://es.wikipedia.org/w/index.php?search={}"),
    "amazon": ("Amazon", "https://www.amazon.com.mx/s?k={}"),
    "mercado libre": ("Mercado Libre", "https://listado.mercadolibre.com.mx/{}"),
    "maps": ("Google Maps", "https://www.google.com/maps/search/{}"),
    "google maps": ("Google Maps", "https://www.google.com/maps/search/{}"),
}
_FILLER = re.compile(r"^(?:(?:el|la|los|las|un|una|mi|mis|me|tu)\s+)*(?:(?:pestana|pagina|ventana|app|aplicacion|programa|"
                     r"sitio|web)\s+(?:de\s+|del\s+|con\s+)?)?(?:(?:el|la)\s+)?|\s+(?:por favor|porfa|porfavor|ahorita|rapido)$")


def lookup(raw: str) -> tuple[str, str, str] | None:
    """«la pestaña de YouTube» → ("sitio", "YouTube", url). Coincidencia exacta tras quitar relleno (lista blanca)."""
    key = _FILLER.sub("", " ".join(re.findall(r"[a-z0-9]+", normalize(raw)))).strip()
    key = _FILLER.sub("", key).strip()
    if key in APPS:
        return ("app",) + APPS[key]
    if key in SITES:
        return ("sitio",) + SITES[key]
    words = [w[:-2] if w.endswith("es") and len(w) > 5 else w[:-1] if w.endswith("s") and len(w) > 4 else w
             for w in key.split() if w not in ("de", "del", "la", "el", "y")]
    if not words or len(words) > 4:
        return None
    best = None
    for table, kind in ((APPS, "app"), (SITES, "sitio")):
        for k, v in table.items():
            kw = [w for w in k.split() if w not in ("de", "del", "la", "el")]
            if all(any(w.startswith(x) or x.startswith(w) for x in kw) for w in words) and \
                    all(any(w.startswith(x) or x.startswith(w) for w in words) for x in kw):
                if best is None or len(k) > len(best[1]):
                    best = ((kind,) + v, k)
    return best[0] if best else None


def spotify_installed() -> bool:
    if os.name != "nt":
        return False
    try:
        import winreg
        winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, "spotify").Close()
        return True
    except OSError:
        return False


class Desktop:
    def __init__(self, opener: Callable[[str], None] | None = None, spotify_app: bool | None = None) -> None:
        self.opener = opener
        self.spotify_app = spotify_installed() if spotify_app is None else spotify_app
        self.opened: list[str] = []          # lo que se abrió (o se habría abierto, en pruebas)

    def _open(self, target: str) -> None:
        self.opened.append(target)
        if self.opener:
            self.opener(target)

    def abrir(self, destino: str) -> dict:
        hit = lookup(destino)
        if not hit:
            return {"ok": False, "error": "no_permitido"}
        kind, nombre, target = hit
        self._open(target)
        return {"ok": True, "tipo": kind, "nombre": nombre}

    def buscar(self, consulta: str, sitio: str) -> dict:
        nombre, tpl = SEARCH.get(sitio, SEARCH["google"])
        self._open(tpl.format(quote_plus(consulta)))
        return {"ok": True, "nombre": nombre}

    def reproducir(self, consulta: str, donde: str = "spotify") -> dict:
        if donde == "youtube":
            self._open(SEARCH["youtube"][1].format(quote_plus(consulta)) if consulta else SITES["youtube"][1])
            return {"ok": True, "nombre": "YouTube"}
        if self.spotify_app:
            self._open(f"spotify:search:{quote(consulta)}" if consulta else "spotify:")
        else:
            self._open(f"https://open.spotify.com/search/{quote(consulta)}" if consulta else "https://open.spotify.com")
        return {"ok": True, "nombre": "Spotify"}


def system_opener() -> Callable[[str], None]:
    if os.name == "nt":
        return os.startfile                   # type: ignore[attr-defined]  # ShellExecute: URL, URI o .exe del sistema
    import webbrowser
    return webbrowser.open
