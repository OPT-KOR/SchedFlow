"""Catálogo del negocio: servicios con alias (coincidencia por frase más larga) y recursos."""
from __future__ import annotations

import json
from dataclasses import dataclass, field

from ..automata.text import words_only
from ..db.database import Database


@dataclass
class ServiceMatch:
    servicio: dict | None = None
    ambiguous: list[dict] = field(default_factory=list)


class Catalog:
    def __init__(self, db: Database) -> None:
        self.db = db

    def perfil(self) -> dict:
        p = self.db.one("SELECT * FROM perfil_negocio WHERE id=1")
        if not p:
            raise RuntimeError("Falta el perfil del negocio (ejecuta el seed).")
        p["datos_cliente"] = tuple(json.loads(p["datos_cliente"]))
        p["urgentes"] = json.loads(p["urgentes_json"])
        p["info"] = json.loads(p.get("info_json") or "{}")
        p["pedir_motivo"] = bool(p["info"].pop("pedir_motivo", False))   # agenda genérica: «¿de qué es la cita?»
        return p

    def horario_semanal(self) -> dict[int, list[tuple[str, str]]]:
        """Horario de atención por día (0=lunes): unión de los tramos de todos los profesionales."""
        out: dict[int, list[tuple[str, str]]] = {}
        for r in self.db.all("SELECT dia_semana, inicio, fin FROM reglas_disponibilidad r JOIN recursos x "
                             "ON x.id = r.recurso_id WHERE x.activo = 1 ORDER BY dia_semana, inicio"):
            tramos = out.setdefault(r["dia_semana"], [])
            if tramos and r["inicio"] <= tramos[-1][1]:
                tramos[-1] = (tramos[-1][0], max(tramos[-1][1], r["fin"]))
            else:
                tramos.append((r["inicio"], r["fin"]))
        return out

    def servicios(self) -> list[dict]:
        return self.db.all("SELECT * FROM servicios WHERE activo=1 ORDER BY id")

    def servicio(self, sid: int) -> dict | None:
        return self.db.one("SELECT * FROM servicios WHERE id=?", (sid,))

    def recursos_de(self, servicio_id: int) -> list[dict]:
        return self.db.all(
            "SELECT r.* FROM recursos r JOIN recurso_servicio rs ON rs.recurso_id=r.id "
            "WHERE rs.servicio_id=? AND r.activo=1 ORDER BY r.id", (servicio_id,))

    def recurso(self, rid: int) -> dict | None:
        return self.db.one("SELECT * FROM recursos WHERE id=?", (rid,))

    def recursos(self) -> list[dict]:
        return self.db.all("SELECT * FROM recursos WHERE activo=1 ORDER BY id")

    def _aliases(self) -> list[tuple[str, int]]:
        pairs = [(words_only(s["nombre"]), s["id"]) for s in self.servicios()]
        rows = self.db.all("SELECT a.alias, a.servicio_id FROM servicio_alias a JOIN servicios s ON s.id=a.servicio_id WHERE s.activo=1")
        pairs += [(words_only(r["alias"]), r["servicio_id"]) for r in rows]
        return [(a, sid) for a, sid in pairs if a]

    def match_service(self, text: str) -> ServiceMatch:
        padded = f" {words_only(text)} "
        hits = [(len(a), a, sid) for a, sid in self._aliases() if f" {a} " in padded]
        if not hits:
            return ServiceMatch()
        best = max(h[0] for h in hits)
        # una coincidencia más corta contenida en una más larga no cuenta ("corte" dentro de "corte y barba")
        longest = [h for h in hits if h[0] == best]
        ids = sorted({sid for _, _, sid in longest})
        if len(ids) == 1:
            return ServiceMatch(self.servicio(ids[0]))
        return ServiceMatch(None, [self.servicio(i) for i in ids])

    def match_resource(self, text: str, servicio_id: int | None = None) -> dict | None:
        padded = f" {words_only(text)} "
        pool = self.recursos_de(servicio_id) if servicio_id else self.recursos()
        for r in pool:
            if f" {words_only(r['nombre'])} " in padded:
                return r
        return None
