"""Base de datos: disparadores, vistas, UDF, roles/privilegios, transacciones y CRUD del panel «Base de datos»."""
import sqlite3
from datetime import date

import pytest
from fastapi.testclient import TestClient

from schedflow.api import create_api
from schedflow.db.roles import aplicar_rol
from schedflow.services.datos import DatoInvalido, DatosService


def _cita(app, **kw):
    c = app.booking.crear_cita("Ana Ruiz", 1, date(2026, 10, 16), "11:00", correo="ana@x.com", **kw)
    return c["id"]


# ------------------------------------------------------------------ disparadores
def test_historial_registra_alta_reprogramacion_y_cancelacion(app):
    cid = _cita(app)
    app.booking.reprogramar_cita(cid, date(2026, 10, 16), "12:00")
    app.booking.cancelar_cita(cid)
    h = app.db.all("SELECT accion, estado_anterior, estado_nuevo FROM historial_citas WHERE cita_id=? ORDER BY id", (cid,))
    assert [r["accion"] for r in h] == ["creada", "reprogramada", "cancelada"]
    assert h[2]["estado_anterior"] == "agendada" and h[2]["estado_nuevo"] == "cancelada"


def test_trigger_traslape_rechaza_insert_directo(app):
    cid = _cita(app)
    c = app.db.one("SELECT * FROM citas WHERE id=?", (cid,))
    with pytest.raises(sqlite3.IntegrityError, match="cita_traslapada"):
        app.db.insert("citas", cliente_id=c["cliente_id"], servicio_id=1, recurso_id=c["recurso_id"],
                      inicio_utc=c["inicio_utc"], fin_utc=c["fin_utc"])


def test_trigger_correo_y_titulo(app):
    with pytest.raises(sqlite3.IntegrityError, match="correo_invalido"):
        app.db.insert("clientes", nombre="X", correo="sin-arroba")
    with pytest.raises(sqlite3.IntegrityError, match="titulo_vacio"):
        app.db.insert("tareas", titulo="   ")


def test_check_y_llave_foranea(app):
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        app.db.insert("servicios", nombre="Nada", duracion_min=0)
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        app.db.insert("citas", cliente_id=999, servicio_id=1, recurso_id=1,
                      inicio_utc="2026-10-16T17:00:00Z", fin_utc="2026-10-16T17:30:00Z")


# ------------------------------------------------------------------ vistas y funciones
def test_vistas_y_udf(app):
    cid = _cita(app)
    v = app.db.one("SELECT * FROM v_agenda WHERE cita_id=?", (cid,))
    assert (v["fecha"], v["hora"], v["minutos"], v["cliente"]) == ("2026-10-16", "11:00", 30, "Ana Ruiz")
    r = app.db.one("SELECT * FROM v_resumen_servicios WHERE servicio_id=1")
    assert r["agendadas"] == 1 and r["ingreso_estimado"] == 150
    u = app.db.one("SELECT hora_local(inicio_utc) AS h, dia_semana(inicio_utc) AS d FROM citas WHERE id=?", (cid,))
    assert u == {"h": "2026-10-16 11:00", "d": "viernes"}


def test_transaccion_revierte_todo(app):
    antes = app.db.one("SELECT COUNT(*) n FROM clientes")["n"]
    with pytest.raises(sqlite3.IntegrityError):
        with app.db.tx():
            app.db.insert("clientes", nombre="Uno", correo="uno@x.com")
            app.db.insert("clientes", nombre="Dos", correo="uno@x.com")      # UNIQUE: aborta toda la transacción
    assert app.db.one("SELECT COUNT(*) n FROM clientes")["n"] == antes


# ------------------------------------------------------------------ roles
def test_roles_lector_y_operador(app):
    _cita(app)
    conn = app.db.conn
    try:
        aplicar_rol(conn, "lector")
        assert conn.execute("SELECT COUNT(*) FROM v_agenda").fetchone()[0] == 1
        with pytest.raises(sqlite3.DatabaseError, match="not authorized|prohibited"):
            conn.execute("SELECT * FROM clientes").fetchall()
        with pytest.raises(sqlite3.DatabaseError):
            conn.execute("INSERT INTO tareas (titulo) VALUES ('x')")
        aplicar_rol(conn, "operador")
        conn.execute("INSERT INTO tareas (titulo) VALUES ('comprar insumos')")
        with pytest.raises(sqlite3.DatabaseError):
            conn.execute("DELETE FROM tareas")
        with pytest.raises(sqlite3.DatabaseError):
            conn.execute("DROP TABLE tareas")
    finally:
        conn.set_authorizer(None)


# ------------------------------------------------------------------ CRUD del panel
def test_crud_clientes(app):
    d = DatosService(app.db)
    c = d.crear_cliente("Luis Pérez", "LUIS@x.com", "462 123 4567")
    assert c["correo"] == "luis@x.com" and c["telefono"] == "4621234567"
    with pytest.raises(DatoInvalido, match="correo"):
        d.crear_cliente("Otro", "luis@x.com")
    with pytest.raises(DatoInvalido, match="formato"):
        d.crear_cliente("Otro", "malo")
    with pytest.raises(DatoInvalido, match="teléfono"):
        d.crear_cliente("Otro", telefono="12")
    c2 = d.actualizar_cliente(c["cliente_id"], "Luis Pérez G.", "luis@x.com", None)
    assert c2["nombre"] == "Luis Pérez G." and c2["telefono"] is None
    d.eliminar_cliente(c["cliente_id"])
    assert app.db.one("SELECT 1 FROM clientes WHERE id=?", (c["cliente_id"],)) is None


def test_no_se_elimina_cliente_con_citas(app):
    _cita(app)
    cid = app.db.one("SELECT id FROM clientes WHERE correo='ana@x.com'")["id"]
    with pytest.raises(DatoInvalido, match="llave foránea") as e:
        DatosService(app.db).eliminar_cliente(cid)
    assert e.value.status == 409


def test_crud_servicios(app):
    d = DatosService(app.db)
    s = d.crear_servicio("Masaje", 50, 300)
    assert app.catalog.recursos_de(s["servicio_id"])           # queda asignado al personal: se puede agendar
    with pytest.raises(DatoInvalido, match="duración"):
        d.crear_servicio("Malo", 0)
    with pytest.raises(DatoInvalido, match="Ya existe"):
        d.crear_servicio("Masaje", 30)
    s = d.actualizar_servicio(s["servicio_id"], "Masaje relajante", 60, 350)
    assert (s["servicio"], s["duracion_min"], s["precio"]) == ("Masaje relajante", 60, 350)
    d.eliminar_servicio(s["servicio_id"])                         # alias y recurso_servicio se van en cascada
    assert app.db.one("SELECT COUNT(*) n FROM recurso_servicio WHERE servicio_id=?", (s["servicio_id"],))["n"] == 0


def test_api_datos(app):
    api = TestClient(create_api(app, admin_key="k"))
    h = {"X-Admin-Key": "k"}
    assert api.get("/api/admin/clientes").status_code == 403 or api.get("/api/admin/clientes").status_code == 401
    r = api.post("/api/admin/clientes", json={"nombre": "Eva", "correo": "eva@x.com"}, headers=h)
    assert r.status_code == 201
    cid = r.json()["cliente_id"]
    r = api.post("/api/admin/clientes", json={"nombre": "Eva 2", "correo": "eva@x.com"}, headers=h)
    assert r.status_code == 409 and "UNIQUE" in r.json()["detail"]["sqlite"]
    assert api.put(f"/api/admin/clientes/{cid}", json={"nombre": "Eva M."}, headers=h).json()["nombre"] == "Eva M."
    assert api.delete(f"/api/admin/clientes/{cid}", headers=h).json()["ok"]
    assert api.delete(f"/api/admin/clientes/{cid}", headers=h).status_code == 404
    r = api.post("/api/admin/servicios", json={"nombre": "X", "duracion_min": 0}, headers=h)
    assert r.status_code == 422 and "CHECK" in r.json()["detail"]["sqlite"]
    assert api.get("/api/admin/agenda", headers=h).status_code == 200
    assert api.get("/datos").status_code == 200


def test_consola_rechaza_peticiones_ajenas(tmp_path):
    from schedflow.db.consola import crear
    from schedflow.db.database import Database
    db = tmp_path / "c.db"
    Database(str(db)).close()
    c = TestClient(crear(str(db), 8001), base_url="http://127.0.0.1:8001")
    pagina = c.get("/").text
    token = pagina.split("'X-Console-Token':'")[1].split("'")[0]
    ok = {"X-Console-Token": token}
    assert c.post("/sql", json={"sql": "SELECT 1", "rol": "admin"}, headers=ok).json()["resultados"][0]["ok"]
    assert c.post("/sql", json={"sql": "SELECT 1"}).status_code == 401                      # sin token
    assert c.post("/sql", json={"sql": "SELECT 1"}, headers={**ok, "Origin": "http://malo.example"}).status_code == 403
    assert c.post("/sql", content='{"sql":"SELECT 1"}', headers={**ok, "Content-Type": "text/plain"}).status_code in (415, 422)
    r = c.post("/sql", json={"sql": "ATTACH 'x.db' AS x", "rol": "admin"}, headers=ok).json()["resultados"][0]
    assert not r["ok"]
    assert TestClient(crear(str(db), 8001), base_url="http://evil.example:8001").get("/").status_code == 403
