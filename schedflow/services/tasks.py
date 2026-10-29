"""Tareas/pendientes: SQLite siempre; Notion opcional (si falla, queda 'pendiente' y se reintenta)."""
from __future__ import annotations

from ..automata.fsm import task_transition
from ..db.database import Database
from ..integrations.notion import NotionError, NotionTasks

ESTADO_LABEL = {"TODO": "Por hacer", "IN_PROGRESS": "En progreso", "REVIEW": "En revisión", "DONE": "Hecha"}


class TaskService:
    def __init__(self, db: Database, notion: NotionTasks | None = None) -> None:
        self.db, self.notion = db, notion

    def crear(self, titulo: str, vence: str | None = None) -> dict:
        tid = self.db.insert("tareas", titulo=titulo, vence=vence,
                             sync_estado="pendiente" if self.notion else "sin_notion")
        if self.notion:
            self._push(tid)
        return self.obtener(tid)

    def _push(self, tid: int) -> None:
        t = self.db.one("SELECT * FROM tareas WHERE id=?", (tid,))
        try:
            if t["notion_page_id"]:
                self.notion.update(t["notion_page_id"], t["titulo"], t["estado"], t["vence"])
            else:
                page = self.notion.create(t["titulo"], t["estado"], t["vence"])
                self.db.update("tareas", tid, notion_page_id=page)
            self.db.update("tareas", tid, sync_estado="ok")
        except NotionError:
            self.db.update("tareas", tid, sync_estado="pendiente")

    def obtener(self, tid: int) -> dict | None:
        return self.db.one("SELECT * FROM tareas WHERE id=?", (tid,))

    def listar(self, incluir_hechas: bool = False) -> list[dict]:
        sql = "SELECT * FROM tareas" + ("" if incluir_hechas else " WHERE estado<>'DONE'") + " ORDER BY id"
        return self.db.all(sql)

    def actualizar_estado(self, tid: int, destino: str) -> dict:
        t = self.obtener(tid)
        if not t:
            return {"ok": False, "error": "tarea_inexistente"}
        ok, info = task_transition(t["estado"], destino)
        if not ok:
            return {"ok": False, "error": "transicion_invalida", "detalle": info}
        self.db.update("tareas", tid, estado=destino)
        if self.notion:
            self._push(tid)
        return {"ok": True, "tarea": self.obtener(tid)}

    def editar(self, tid: int, titulo: str | None = None, vence: str | None = None, quitar_fecha: bool = False) -> dict:
        """Cambia el título y/o el vencimiento («mueve la tarea 3 al domingo») y lo refleja en Notion."""
        t = self.obtener(tid)
        if not t:
            return {"ok": False, "error": "tarea_inexistente"}
        cambios = {k: v for k, v in (("titulo", titulo), ("vence", vence)) if v}
        if quitar_fecha:
            cambios["vence"] = None
        if not cambios:
            return {"ok": False, "error": "sin_cambios"}
        self.db.update("tareas", tid, **cambios, **({"sync_estado": "pendiente"} if self.notion else {}))
        if self.notion:
            self._push(tid)
        return {"ok": True, "tarea": self.obtener(tid), "antes": t}

    def eliminar(self, ids: list[int]) -> dict:
        """Borra tareas de SQLite y de Notion. Si Notion falla, la tarea NO se borra localmente
        (para no dejar una página huérfana en Notion) y se informa."""
        borradas, fallidas = [], []
        for tid in ids:
            t = self.obtener(tid)
            if not t:
                fallidas.append({"id": tid, "error": "tarea_inexistente"})
                continue
            if self.notion and t["notion_page_id"]:
                try:
                    self.notion.archive(t["notion_page_id"])
                except NotionError:
                    fallidas.append({"id": tid, "titulo": t["titulo"], "error": "notion_no_respondio"})
                    continue
            self.db.execute("DELETE FROM tareas WHERE id=?", (tid,))
            borradas.append({"id": tid, "titulo": t["titulo"]})
        return {"ok": bool(borradas), "borradas": borradas, "fallidas": fallidas,
                **({} if borradas else {"error": "nada_borrado"})}

    def sync_pending(self) -> int:
        if not self.notion:
            return 0
        n = 0
        for t in self.db.all("SELECT id FROM tareas WHERE sync_estado='pendiente'"):
            self._push(t["id"])
            n += 1
        return n
