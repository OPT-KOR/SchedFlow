"""Notion (opcional) para tareas/pendientes, por la API REST oficial.

La base de datos de Notion debe tener estas propiedades:
  Name (title) · Estado (select: TODO, IN_PROGRESS, REVIEW, DONE) · Vence (date)
`http` es inyectable (método, url, headers, json) → (status, dict); por defecto usa urllib.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Callable

API = "https://api.notion.com/v1"
VERSION = "2022-06-28"


class NotionError(RuntimeError):
    pass


def _urllib_http(method: str, url: str, headers: dict, payload: dict | None) -> tuple[int, dict]:
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")
    except Exception as e:
        raise NotionError(str(e)) from e


class NotionTasks:
    def __init__(self, token: str, database_id: str, http: Callable | None = None) -> None:
        self.token, self.database_id = token, database_id
        self.http = http or _urllib_http

    def _h(self) -> dict:
        return {"Authorization": f"Bearer {self.token}", "Notion-Version": VERSION, "Content-Type": "application/json"}

    def _call(self, method: str, path: str, payload: dict | None = None) -> dict:
        status, body = self.http(method, f"{API}{path}", self._h(), payload)
        if status >= 400:
            raise NotionError(f"{status}: {body.get('message', body)}")
        return body

    def create(self, titulo: str, estado: str = "TODO", vence: str | None = None) -> str:
        props: dict = {"Name": {"title": [{"text": {"content": titulo}}]}, "Estado": {"select": {"name": estado}}}
        if vence:
            props["Vence"] = {"date": {"start": vence}}
        body = self._call("POST", "/pages", {"parent": {"database_id": self.database_id}, "properties": props})
        return body["id"]

    def update(self, page_id: str, titulo: str, estado: str, vence: str | None) -> None:
        """Título, estado y vencimiento (None = sin fecha) de una tarea ya subida."""
        self._call("PATCH", f"/pages/{page_id}", {"properties": {
            "Name": {"title": [{"text": {"content": titulo}}]}, "Estado": {"select": {"name": estado}},
            "Vence": {"date": {"start": vence} if vence else None}}})

    def set_status(self, page_id: str, estado: str) -> None:
        self._call("PATCH", f"/pages/{page_id}", {"properties": {"Estado": {"select": {"name": estado}}}})

    def archive(self, page_id: str) -> None:
        """Borra la tarea en Notion (la manda a la papelera; se puede restaurar desde ahí)."""
        self._call("PATCH", f"/pages/{page_id}", {"archived": True})

    def query_open(self) -> list[dict]:
        body = self._call("POST", f"/databases/{self.database_id}/query",
                          {"filter": {"property": "Estado", "select": {"does_not_equal": "DONE"}}})
        out = []
        for p in body.get("results", []):
            pr = p.get("properties", {})
            title = "".join(t.get("plain_text", "") for t in pr.get("Name", {}).get("title", []))
            out.append({"id": p["id"], "titulo": title, "estado": (pr.get("Estado", {}).get("select") or {}).get("name")})
        return out
