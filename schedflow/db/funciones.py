"""Funciones definidas por el usuario (UDF) que se registran en cada conexión SQLite.

SQLite no tiene CREATE FUNCTION en SQL: las funciones de usuario se escriben en el lenguaje anfitrión
(Python) y se registran con `Connection.create_function`. A partir de ahí se usan en cualquier consulta
como una función nativa: SELECT hora_local(inicio_utc) FROM citas.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

ZONA_NEGOCIO = "America/Mexico_City"
DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]


def hora_local(ts_utc: str | None, zona: str | None = None) -> str | None:
    """'2026-12-11T17:00:00Z' → '2026-12-11 11:00' en la zona del negocio (respeta horario de verano)."""
    if not ts_utc:
        return None
    dt = datetime.strptime(ts_utc, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    return dt.astimezone(ZoneInfo(zona or ZONA_NEGOCIO)).strftime("%Y-%m-%d %H:%M")


def dia_semana(ts_utc: str | None, zona: str | None = None) -> str | None:
    """Nombre del día en español de una fecha UTC, en la zona del negocio."""
    if not ts_utc:
        return None
    dt = datetime.strptime(ts_utc, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    return DIAS[dt.astimezone(ZoneInfo(zona or ZONA_NEGOCIO)).weekday()]


def registrar(conn: sqlite3.Connection) -> None:
    for nombre, fn in (("hora_local", hora_local), ("dia_semana", dia_semana)):
        conn.create_function(nombre, 1, fn, deterministic=True)
        conn.create_function(nombre, 2, fn, deterministic=True)
