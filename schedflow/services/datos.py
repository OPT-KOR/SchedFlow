"""Mantenimiento de catálogos desde el panel «Base de datos»: clientes y servicios (alta, consulta, edición, baja).

Cada operación corre en una transacción. Las reglas las impone la base de datos (UNIQUE, CHECK, llaves
foráneas y disparadores); aquí sólo se traduce el error de SQLite a un mensaje para la persona.
"""
from __future__ import annotations

import re
import sqlite3

from ..db.database import Database


class DatoInvalido(Exception):
    def __init__(self, mensaje: str, status: int = 422, restriccion: str = "") -> None:
        super().__init__(mensaje)
        self.mensaje, self.status, self.restriccion = mensaje, status, restriccion


# (fragmento del error de SQLite, mensaje, código HTTP)
ERRORES = [
    ("UNIQUE constraint failed: clientes.correo", "Ya existe un cliente con ese correo.", 409),
    ("UNIQUE constraint failed: clientes.telefono", "Ya existe un cliente con ese teléfono.", 409),
    ("UNIQUE constraint failed: servicios.nombre", "Ya existe un servicio con ese nombre.", 409),
    ("FOREIGN KEY constraint failed", "No se puede eliminar: tiene citas u otros registros que dependen de él "
                                      "(llave foránea). Cancela o reasigna esas citas primero.", 409),
    ("CHECK constraint failed", "Valor fuera de rango: la duración debe ser mayor que 0 minutos.", 422),
    ("correo_invalido", "El correo no tiene un formato válido (algo@dominio.com).", 422),
    ("servicio_con_citas_futuras", "No se puede desactivar: el servicio tiene citas futuras agendadas.", 409),
    ("NOT NULL constraint failed", "Falta un dato obligatorio.", 422),
]


def traducir(e: sqlite3.Error) -> DatoInvalido:
    txt = str(e)
    for frag, msg, status in ERRORES:
        if frag in txt:
            return DatoInvalido(msg, status, txt)
    return DatoInvalido("La base de datos rechazó la operación.", 422, txt)


def _limpio(v: str | None) -> str | None:
    v = (v or "").strip()
    return v or None


class DatosService:
    def __init__(self, db: Database) -> None:
        self.db = db

    def _ejecutar(self, fn):
        try:
            with self.db.tx():
                return fn()
        except sqlite3.Error as e:
            raise traducir(e) from e

    # ------------------------------------------------------------ clientes
    def clientes(self) -> list[dict]:
        return self.db.all("SELECT * FROM v_clientes_resumen ORDER BY cliente_id")

    def cliente(self, cid: int) -> dict:
        r = self.db.one("SELECT * FROM v_clientes_resumen WHERE cliente_id=?", (cid,))
        if not r:
            raise DatoInvalido(f"No existe el cliente #{cid}.", 404)
        return r

    def _validar_cliente(self, nombre: str | None, telefono: str | None) -> tuple[str, str | None]:
        nombre = _limpio(nombre)
        if not nombre:
            raise DatoInvalido("El nombre es obligatorio.")
        telefono = _limpio(telefono)
        if telefono:
            telefono = re.sub(r"[\s\-()]", "", telefono)
            if not re.fullmatch(r"\+?\d{10,13}", telefono):
                raise DatoInvalido("El teléfono debe tener 10 dígitos (puede llevar lada +52).")
        return nombre, telefono

    def crear_cliente(self, nombre: str, correo: str | None = None, telefono: str | None = None) -> dict:
        nombre, telefono = self._validar_cliente(nombre, telefono)
        correo = _limpio(correo)
        if correo:
            correo = correo.lower()
        cid = self._ejecutar(lambda: self.db.insert("clientes", nombre=nombre, correo=correo, telefono=telefono))
        return self.cliente(cid)

    def actualizar_cliente(self, cid: int, nombre: str, correo: str | None = None, telefono: str | None = None) -> dict:
        self.cliente(cid)
        nombre, telefono = self._validar_cliente(nombre, telefono)
        correo = _limpio(correo)
        if correo:
            correo = correo.lower()
        self._ejecutar(lambda: self.db.update("clientes", cid, nombre=nombre, correo=correo, telefono=telefono))
        return self.cliente(cid)

    def eliminar_cliente(self, cid: int) -> dict:
        antes = self.cliente(cid)
        self._ejecutar(lambda: self.db.execute("DELETE FROM clientes WHERE id=?", (cid,)))
        return {"ok": True, "eliminado": antes}

    # ------------------------------------------------------------ servicios
    def servicios(self) -> list[dict]:
        return self.db.all("SELECT v.*, s.activo FROM v_resumen_servicios v JOIN servicios s ON s.id=v.servicio_id "
                           "ORDER BY v.servicio_id")

    def servicio(self, sid: int) -> dict:
        r = self.db.one("SELECT v.*, s.activo FROM v_resumen_servicios v JOIN servicios s ON s.id=v.servicio_id "
                        "WHERE v.servicio_id=?", (sid,))
        if not r:
            raise DatoInvalido(f"No existe el servicio #{sid}.", 404)
        return r

    def crear_servicio(self, nombre: str, duracion_min: int, precio: float | None = None, activo: bool = True) -> dict:
        nombre = _limpio(nombre)
        if not nombre:
            raise DatoInvalido("El nombre del servicio es obligatorio.")
        if precio is not None and precio < 0:
            raise DatoInvalido("El precio no puede ser negativo.")

        def alta():
            sid = self.db.insert("servicios", nombre=nombre, duracion_min=duracion_min, precio=precio, activo=int(activo))
            # lo atiende todo el personal activo, para que el agente pueda agendarlo de inmediato
            self.db.execute("INSERT INTO recurso_servicio (recurso_id, servicio_id) SELECT id, ? FROM recursos WHERE activo=1",
                            (sid,))
            if not self.db.one("SELECT 1 FROM servicio_alias WHERE alias=?", (nombre.lower(),)):
                self.db.insert("servicio_alias", servicio_id=sid, alias=nombre.lower())
            return sid
        return self.servicio(self._ejecutar(alta))

    def actualizar_servicio(self, sid: int, nombre: str, duracion_min: int, precio: float | None = None,
                            activo: bool = True) -> dict:
        self.servicio(sid)
        nombre = _limpio(nombre)
        if not nombre:
            raise DatoInvalido("El nombre del servicio es obligatorio.")
        if precio is not None and precio < 0:
            raise DatoInvalido("El precio no puede ser negativo.")
        self._ejecutar(lambda: self.db.update("servicios", sid, nombre=nombre, duracion_min=duracion_min,
                                              precio=precio, activo=int(activo)))
        return self.servicio(sid)

    def eliminar_servicio(self, sid: int) -> dict:
        antes = self.servicio(sid)
        self._ejecutar(lambda: self.db.execute("DELETE FROM servicios WHERE id=?", (sid,)))
        return {"ok": True, "eliminado": antes}
