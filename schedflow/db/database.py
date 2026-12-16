"""Acceso a SQLite: una conexión protegida por un lock, transacciones BEGIN IMMEDIATE."""
from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from .funciones import registrar as registrar_funciones

SCHEMA = Path(__file__).with_name("schema.sql")


class Database:
    def __init__(self, path: str = ":memory:") -> None:
        self.path = path
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self.conn.execute("PRAGMA foreign_keys = ON")
        registrar_funciones(self.conn)          # UDF: hora_local(), dia_semana()
        if path != ":memory:":
            self.conn.execute("PRAGMA journal_mode = WAL")
        self.conn.executescript(SCHEMA.read_text(encoding="utf-8"))
        self._migrate()
        self._depth = 0

    def _migrate(self) -> None:
        """Columnas nuevas en BDs creadas con un esquema anterior (CREATE TABLE IF NOT EXISTS no las añade)."""
        cols = {r["name"] for r in self.conn.execute("PRAGMA table_info(perfil_negocio)")}
        if "info_json" not in cols:
            self.conn.execute("ALTER TABLE perfil_negocio ADD COLUMN info_json TEXT NOT NULL DEFAULT '{}'")

    @contextmanager
    def tx(self) -> Iterator["Database"]:
        """Transacción atómica (anidable: sólo la más externa hace BEGIN/COMMIT)."""
        with self.lock:
            outer = self._depth == 0
            if outer:
                self.conn.execute("BEGIN IMMEDIATE")
            self._depth += 1
            try:
                yield self
            except BaseException:
                self._depth -= 1
                if outer:
                    self.conn.execute("ROLLBACK")
                raise
            else:
                self._depth -= 1
                if outer:
                    self.conn.execute("COMMIT")

    def execute(self, sql: str, params: tuple | dict = ()) -> sqlite3.Cursor:
        with self.lock:
            return self.conn.execute(sql, params)

    def one(self, sql: str, params: tuple | dict = ()) -> dict | None:
        with self.lock:
            r = self.conn.execute(sql, params).fetchone()
            return dict(r) if r else None

    def all(self, sql: str, params: tuple | dict = ()) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    def insert(self, table: str, **values: Any) -> int:
        cols = ", ".join(values)
        qs = ", ".join("?" for _ in values)
        with self.lock:
            return self.conn.execute(f"INSERT INTO {table} ({cols}) VALUES ({qs})", tuple(values.values())).lastrowid

    def update(self, table: str, row_id: int, **values: Any) -> None:
        sets = ", ".join(f"{k} = ?" for k in values)
        with self.lock:
            self.conn.execute(f"UPDATE {table} SET {sets} WHERE id = ?", (*values.values(), row_id))

    def close(self) -> None:
        self.conn.close()
