"""Genera el script SQL completo de la entrega: esquema (tablas, restricciones, índices, disparadores, vistas)
+ datos de ejemplo + consultas de comprobación.

    python docs/entrega_bd/generar_sql.py      →  docs/entrega_bd/schedflow_bd.sql
"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from datos_demo import sembrar  # noqa: E402
from schedflow.bootstrap import build_app  # noqa: E402
from schedflow.services.clock import FixedClock  # noqa: E402

TABLAS_DATOS = ["perfil_negocio", "servicios", "servicio_alias", "recursos", "recurso_servicio",
                "reglas_disponibilidad", "clientes", "citas", "tareas"]

ENCABEZADO = """-- =====================================================================================================
-- SchedFlow · Script completo de la base de datos (SQLite 3)
-- Taller de Base de Datos · Evidencia final de implementación · Equipo OPT-KOR (ITESI)
--
-- Uso:   sqlite3 schedflow.db < schedflow_bd.sql
--        python -c "import sqlite3; sqlite3.connect('schedflow.db').executescript(open('schedflow_bd.sql', encoding='utf-8').read())"
--
-- Contenido:
--   1. Tablas con llaves primarias, llaves foráneas (ON DELETE CASCADE / RESTRICT), UNIQUE, NOT NULL, CHECK y DEFAULT
--   2. Índices
--   3. Disparadores (triggers): traslape de citas, historial de citas, formato de correo, servicio con citas, título de tarea
--   4. Vistas: v_agenda, v_resumen_servicios, v_clientes_resumen, v_tareas_pendientes
--   5. Datos de ejemplo
--   6. Consultas de comprobación (funciones de agregado, fecha y texto)
--
-- Notas de SQLite:
--   * SQLite es una base embebida (un archivo): no tiene CREATE DATABASE; la base se crea al abrir el archivo.
--   * Tampoco tiene CREATE USER / GRANT ni procedimientos almacenados: los roles se implementan por conexión con
--     sqlite3_set_authorizer (schedflow/db/roles.py) y las funciones de usuario se registran desde Python
--     (schedflow/db/funciones.py: hora_local(), dia_semana()).
--   * Las llaves foráneas se activan por conexión con PRAGMA foreign_keys = ON.
-- Generado: {fecha}
-- =====================================================================================================

"""


def literal(v) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, (int, float)):
        return repr(v)
    return "'" + str(v).replace("'", "''") + "'"


def main() -> None:
    esquema = (RAIZ / "schedflow" / "db" / "schema.sql").read_text(encoding="utf-8")
    app = build_app(negocio=str(RAIZ / "config" / "negocio.ejemplo.json"), clock=FixedClock(datetime(2026, 12, 9, 9, 0)))
    sembrar(app)
    datos = ["\n-- =====================================================================================================",
             "-- 5. Datos de ejemplo (las citas disparan trg_cita_historial_ins, que llena historial_citas)",
             "-- =====================================================================================================",
             "BEGIN TRANSACTION;"]
    for t in TABLAS_DATOS:
        filas = app.db.all(f"SELECT * FROM {t} ORDER BY 1")
        if not filas:
            continue
        cols = list(filas[0])
        datos.append(f"\n-- {t} ({len(filas)} filas)")
        for f in filas:
            datos.append(f"INSERT INTO {t} ({', '.join(cols)}) VALUES ({', '.join(literal(f[c]) for c in cols)});")
    datos.append("COMMIT;")
    consultas = """
-- =====================================================================================================
-- 6. Consultas de comprobación
-- =====================================================================================================
-- Agenda legible (vista que une citas, clientes, servicios y recursos)
SELECT * FROM v_agenda ORDER BY fecha, hora;

-- Funciones de agregado: carga de trabajo por persona que atiende
SELECT atiende, COUNT(*) AS citas, SUM(minutos) AS minutos, ROUND(AVG(minutos), 1) AS promedio_min
FROM v_agenda WHERE estado = 'agendada' GROUP BY atiende ORDER BY citas DESC;

-- Funciones de texto: dominio de correo de cada cliente
SELECT nombre, upper(nombre) AS mayusculas, length(nombre) AS letras,
       substr(correo, instr(correo, '@') + 1) AS dominio
FROM clientes WHERE correo IS NOT NULL;

-- Funciones de fecha: citas por día de la semana (0 = domingo)
SELECT strftime('%w', inicio_utc, '-6 hours') AS dia, COUNT(*) AS citas
FROM citas GROUP BY dia ORDER BY dia;

-- Resumen por servicio (ingreso estimado con SUM / COALESCE / ROUND)
SELECT * FROM v_resumen_servicios;

-- Historial generado por los disparadores
SELECT * FROM historial_citas ORDER BY id;
"""
    sql = ENCABEZADO.replace("{fecha}", datetime.now().strftime("%Y-%m-%d %H:%M")) + \
        "-- 1-4. Esquema (copia fiel de schedflow/db/schema.sql)\n" + esquema + "\n".join(datos) + "\n" + consultas
    dest = Path(__file__).with_name("schedflow_bd.sql")
    dest.write_text(sql, encoding="utf-8")
    print(dest, len(sql.splitlines()), "líneas")


if __name__ == "__main__":
    main()
