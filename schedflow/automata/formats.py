"""Expresiones regulares de validación de formato (RF-03).

Cada validador devuelve (ok, valor_normalizado, error). Los valores que llegan del
modelo de lenguaje o del usuario pasan SIEMPRE por aquí antes de usarse.
"""
from __future__ import annotations

import re
from datetime import date

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+$")
PHONE_RE = re.compile(r"^\d{10}$")
NAME_RE = re.compile(r"^[A-Za-zÁÉÍÓÚÜÑáéíóúüñ][A-Za-zÁÉÍÓÚÜÑáéíóúüñ'\- ]{1,59}$")
DATE_ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TIME_RE = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")
TITLE_RE = re.compile(r"^[^\x00-\x1f]{1,120}$")

Result = tuple[bool, str, str]


def validate_email(v: str) -> Result:
    v = (v or "").strip().lower()
    if EMAIL_RE.match(v):
        return True, v, ""
    return False, "", "correo_invalido"


def validate_phone(v: str) -> Result:
    digits = re.sub(r"\D", "", v or "")
    if len(digits) == 12 and digits.startswith("52"):
        digits = digits[2:]
    if PHONE_RE.match(digits):
        return True, digits, ""
    return False, "", "telefono_invalido"


def validate_name(v: str) -> Result:
    v = re.sub(r"\s+", " ", (v or "").strip())
    if NAME_RE.match(v):
        return True, v, ""
    return False, "", "nombre_invalido"


def validate_date(v: str) -> Result:
    v = (v or "").strip()
    if not DATE_ISO_RE.match(v):
        return False, "", "fecha_formato"
    try:
        date.fromisoformat(v)
    except ValueError:
        return False, "", "fecha_inexistente"
    return True, v, ""


def validate_time(v: str) -> Result:
    v = (v or "").strip()
    if TIME_RE.match(v):
        return True, v, ""
    return False, "", "hora_formato"


def validate_title(v: str) -> Result:
    v = re.sub(r"\s+", " ", (v or "").strip())
    if TITLE_RE.match(v):
        return True, v, ""
    return False, "", "titulo_invalido"


VALIDATORS = {
    "correo": validate_email,
    "telefono": validate_phone,
    "nombre": validate_name,
    "fecha": validate_date,
    "hora": validate_time,
    "titulo": validate_title,
}


def validate_slot(kind: str, value: str) -> Result:
    fn = VALIDATORS.get(kind)
    if fn is None:
        return False, "", f"campo_desconocido:{kind}"
    return fn(value)
