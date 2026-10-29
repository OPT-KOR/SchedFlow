"""Carga el perfil de un negocio desde un JSON (idempotente por nombre)."""
from __future__ import annotations

import json
from pathlib import Path

from .automata.formats import validate_time
from .automata.text import words_only
from .db.database import Database


def seed_from_dict(db: Database, cfg: dict) -> None:
    with db.tx():
        db.execute("DELETE FROM perfil_negocio")
        p = cfg["negocio"]
        db.execute(
            "INSERT INTO perfil_negocio (id, nombre, zona_horaria, slot_min, anticipacion_min, max_dias, datos_cliente, urgentes_json, "
            "correo_negocio, info_json) VALUES (1,?,?,?,?,?,?,?,?,?)",
            (p["nombre"], p.get("zona_horaria", "America/Mexico_City"), p.get("slot_min", 15),
             p.get("anticipacion_min", 60), p.get("max_dias", 60),
             json.dumps(p.get("datos_cliente", ["nombre", "correo"])),
             json.dumps(p.get("urgentes", [])), p.get("correo_negocio"), json.dumps({**p.get("info", {}), **({"pedir_motivo": True} if p.get("pedir_motivo") else {})},
                        ensure_ascii=False)))
        sid_by_name: dict[str, int] = {}
        for s in cfg["servicios"]:
            row = db.one("SELECT id FROM servicios WHERE nombre=?", (s["nombre"],))
            if row:
                sid = row["id"]
                db.update("servicios", sid, duracion_min=s["duracion_min"], precio=s.get("precio"), activo=1)
            else:
                sid = db.insert("servicios", nombre=s["nombre"], duracion_min=s["duracion_min"], precio=s.get("precio"))
            sid_by_name[s["nombre"]] = sid
            for a in s.get("alias", []):
                a = words_only(a)
                if a and not db.one("SELECT 1 FROM servicio_alias WHERE alias=?", (a,)):
                    db.insert("servicio_alias", servicio_id=sid, alias=a)
        # cambiar de giro (barbería → agenda general) no borra el historial: lo que ya no está en el JSON se desactiva
        names = [s["nombre"] for s in cfg["servicios"]]
        db.execute(f"UPDATE servicios SET activo=0 WHERE nombre NOT IN ({','.join('?' * len(names))})", tuple(names))
        rnames = [r["nombre"] for r in cfg["recursos"]]
        db.execute(f"UPDATE recursos SET activo=0 WHERE nombre NOT IN ({','.join('?' * len(rnames))})", tuple(rnames))
        for r in cfg["recursos"]:
            row = db.one("SELECT id FROM recursos WHERE nombre=?", (r["nombre"],))
            rid = row["id"] if row else db.insert("recursos", nombre=r["nombre"], calendar_id=r.get("calendar_id"))
            db.execute("UPDATE recursos SET activo=1, calendar_id=COALESCE(?, calendar_id) WHERE id=?",
                       (r.get("calendar_id"), rid))
            for sn in r.get("servicios", list(sid_by_name)):
                db.execute("INSERT OR IGNORE INTO recurso_servicio VALUES (?,?)", (rid, sid_by_name[sn]))
            db.execute("DELETE FROM reglas_disponibilidad WHERE recurso_id=?", (rid,))
            for regla in r.get("horario", []):
                for d in regla["dias"]:
                    for tramo in regla["tramos"]:
                        ini, fin = tramo
                        assert validate_time(ini)[0] and validate_time(fin)[0], f"hora inválida {tramo}"
                        db.insert("reglas_disponibilidad", recurso_id=rid, dia_semana=d, inicio=ini, fin=fin)


def seed_from_file(db: Database, path: str | Path) -> None:
    seed_from_dict(db, json.loads(Path(path).read_text(encoding="utf-8")))
