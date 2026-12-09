"""Usuarios, roles y privilegios sobre SQLite.

SQLite es una base embebida: no tiene CREATE USER ni GRANT. El control de privilegios se hace por
conexión con un *authorizer* (sqlite3_set_authorizer): antes de ejecutar cada sentencia, SQLite pregunta
por cada acción (leer una columna, insertar en una tabla, crear un objeto…) y el callback responde
SQLITE_OK o SQLITE_DENY. Así cada rol recibe sólo los privilegios que necesita:

  admin     → todo (dueño del negocio / mantenimiento del esquema).
  operador  → SELECT, INSERT y UPDATE en las tablas de operación; sin DELETE ni cambios de esquema.
  lector    → sólo SELECT y sólo a través de las vistas v_* (reportes); las tablas base le son invisibles.
"""
from __future__ import annotations

import sqlite3

TABLAS_OPERACION = {"citas", "clientes", "tareas", "lista_espera", "historial_citas", "outbox",
                    "conversaciones", "bitacora_transiciones", "validaciones", "auditoria_herramientas",
                    "sqlite_sequence"}

ROLES = {
    "admin": "Todos los privilegios.",
    "operador": "SELECT/INSERT/UPDATE en tablas de operación; sin DELETE ni DDL.",
    "lector": "Sólo SELECT a través de las vistas v_*.",
}

_LECTURA = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION}


def autorizador(rol: str):
    if rol not in ROLES:
        raise ValueError(f"rol desconocido: {rol}")

    def check(accion: int, arg1, arg2, db_name, origen) -> int:
        if accion in (sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH):   # nadie abre otros archivos desde aquí
            return sqlite3.SQLITE_DENY
        if rol == "admin":
            return sqlite3.SQLITE_OK
        if accion == sqlite3.SQLITE_SELECT or accion == sqlite3.SQLITE_FUNCTION:
            return sqlite3.SQLITE_OK
        if accion == sqlite3.SQLITE_READ:            # arg1 = tabla, origen = vista o trigger que la lee
            tabla = arg1 or ""
            if rol == "operador":
                return sqlite3.SQLITE_OK
            # lector: lee columnas de una tabla base sólo si la lectura viene de una vista v_*
            # (columna '' = acceso a la tabla sin leer columnas, p. ej. los JOIN internos de la vista)
            if tabla.startswith("v_") or (origen or "").startswith("v_") or not arg2:
                return sqlite3.SQLITE_OK
            return sqlite3.SQLITE_DENY
        if rol == "operador":
            if accion in (sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE) and arg1 in TABLAS_OPERACION:
                return sqlite3.SQLITE_OK
            if accion in (sqlite3.SQLITE_TRANSACTION, sqlite3.SQLITE_SAVEPOINT):
                return sqlite3.SQLITE_OK
            # INSERT/UPDATE que hacen los triggers sobre historial_citas (origen = nombre del trigger)
            if accion in (sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE) and (origen or "").startswith("trg_"):
                return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY

    return check


def aplicar_rol(conn: sqlite3.Connection, rol: str) -> None:
    conn.set_authorizer(autorizador(rol))
