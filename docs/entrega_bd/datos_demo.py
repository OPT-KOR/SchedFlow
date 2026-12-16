"""Datos de ejemplo de la entrega de BD (los mismos del video), cargados con los servicios de la aplicación."""
from __future__ import annotations

from datetime import date


def sembrar(app) -> None:
    b = app.booking
    b.crear_cita("María López", 1, date(2026, 12, 10), "10:00", correo="maria.lopez@correo.com", enviar_correo=False)
    b.crear_cita("Jorge Ramírez", 2, date(2026, 12, 10), "16:00", correo="jorge.ramirez@correo.com", recurso_id=2,
                 enviar_correo=False)
    b.crear_cita("Sofía Hernández", 3, date(2026, 12, 11), "12:00", correo="sofia.hdz@correo.com", enviar_correo=False)
    b.crear_cita("Daniel Torres", 1, date(2026, 12, 12), "10:30", correo="daniel.torres@correo.com", recurso_id=2,
                 enviar_correo=False)
    b.crear_cita("María López", 2, date(2026, 12, 14), "11:00", correo="maria.lopez@correo.com", enviar_correo=False)
    from schedflow.services.datos import DatosService
    DatosService(app.db).crear_cliente("Fernanda Ruiz", "fernanda.ruiz@correo.com", "4621118899")
    app.tasks.crear("Pedir navajas al proveedor", "2026-12-12")
    app.tasks.crear("Pagar el recibo de luz", "2026-12-15")
    t = app.tasks.crear("Limpiar sillones", None)
    app.tasks.actualizar_estado(t["id"], "IN_PROGRESS")
