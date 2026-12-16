"""Registro de herramientas + ejecutor con política y auditoría.

Cada llamada: (1) PolicyAutomaton.check → (2) validación de argumentos con las regex → (3) ejecución →
(4) fila en `auditoria_herramientas`. Las herramientas de escritura sólo corren si la FSM autorizó
exactamente esos argumentos.
"""
from __future__ import annotations

import json
import logging
from datetime import date, timedelta
from typing import Any, Callable

from ..automata.formats import validate_date, validate_email, validate_name, validate_phone, validate_time, validate_title
from ..automata.policy import ALL_TOOLS, READ_TOOLS, WRITE_TOOLS, PolicyAutomaton
from ..db.database import Database
from ..integrations.desktop import Desktop
from ..integrations.mail import Mailer
from ..services.availability import Availability
from ..services.booking import BookingError, BookingService, NoDisponible
from ..services.catalog import Catalog
from ..services.clock import Clock
from ..services.tasks import TaskService

log = logging.getLogger("schedflow.tools")


class ArgError(ValueError):
    pass


def _d(v: str) -> date:
    ok, val, err = validate_date(v)
    if not ok:
        raise ArgError(f"fecha:{err}")
    return date.fromisoformat(val)


def _t(v: str) -> str:
    ok, val, err = validate_time(v)
    if not ok:
        raise ArgError(f"hora:{err}")
    return val


def _opt(fn, v, name):
    if v in (None, ""):
        return None
    ok, val, err = fn(v)
    if not ok:
        raise ArgError(f"{name}:{err}")
    return val


def _slot_dict(s) -> dict:
    return {"recurso_id": s.recurso_id, "recurso": s.recurso, "fecha": s.fecha, "hora": s.hora}


def _dur(v) -> int | None:
    """Duración pedida en minutos: de 5 min a 12 h (o None = la típica del servicio)."""
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, int) or not 5 <= v <= 720:
        raise ArgError("duracion_min:invalida")
    return v


def _cita_dict(c: dict) -> dict:
    keys = ("id", "servicio", "recurso", "cliente", "fecha", "hora", "cuando", "estado", "sync_estado")
    return {k: c[k] for k in keys} | {"notas": c.get("notas")}


class ToolRunner:
    def __init__(self, db: Database, policy: PolicyAutomaton, catalog: Catalog, availability: Availability,
                 booking: BookingService, tasks: TaskService, mailer: Mailer, clock: Clock,
                 desktop: Desktop | None = None) -> None:
        self.db, self.policy, self.catalog, self.av, self.bk, self.tasks, self.mailer, self.clock = \
            db, policy, catalog, availability, booking, tasks, mailer, clock
        self.desktop = desktop or Desktop()      # sin opener: no abre nada (sólo registra)
        self._tools: dict[str, Callable[[dict], dict]] = {
            "obtener_hora": self.obtener_hora, "listar_servicios": self.listar_servicios,
            "consultar_disponibilidad": self.consultar_disponibilidad, "buscar_horarios": self.buscar_horarios,
            "listar_citas": self.listar_citas, "listar_tareas": self.listar_tareas,
            "crear_cita": self.crear_cita, "crear_cita_recurrente": self.crear_cita_recurrente,
            "reprogramar_cita": self.reprogramar_cita, "cancelar_cita": self.cancelar_cita,
            "crear_tarea": self.crear_tarea, "actualizar_estado_tarea": self.actualizar_estado_tarea,
            "eliminar_tarea": self.eliminar_tarea,
            "agregar_lista_espera": self.agregar_lista_espera, "enviar_correo": self.enviar_correo,
            "reprogramar_lote": self.reprogramar_lote, "despejar_agenda": self.despejar_agenda,
            "abrir": self.abrir, "buscar_web": self.buscar_web, "reproducir_musica": self.reproducir_musica,
            "editar_tarea": self.editar_tarea,
        }
        assert set(self._tools) == ALL_TOOLS

    # ---------------------------------------------------------------- ejecución
    def call(self, sesion: str, name: str, args: dict) -> dict:
        decision = self.policy.check(name, args)
        if not decision.allowed:
            res = {"ok": False, "error": "bloqueado_por_politica", "detalle": decision.reason}
        else:
            try:
                res = self._tools[name](args)
            except ArgError as e:
                res = {"ok": False, "error": "argumento_invalido", "detalle": str(e)}
            except NoDisponible as e:
                res = {"ok": False, "error": "horario_no_disponible",
                       "alternativas": [_slot_dict(s) for s in e.alternativas]}
            except BookingError as e:
                res = {"ok": False, "error": e.code, "detalle": e.detail}
            except Exception:  # no filtrar trazas al usuario
                log.exception("fallo en herramienta %s", name)
                res = {"ok": False, "error": "error_interno"}
        self.db.insert("auditoria_herramientas", sesion=sesion, herramienta=name,
                       args_json=json.dumps(args, ensure_ascii=False, default=str), permitido=int(decision.allowed),
                       razon=decision.reason, resultado_json=json.dumps(res, ensure_ascii=False, default=str)[:4000])
        return res

    def describe(self) -> list[dict]:
        return [{"nombre": n, "tipo": "lectura" if n in READ_TOOLS else "escritura",
                 "doc": (self._tools[n].__doc__ or "").strip()} for n in sorted(self._tools)]

    # ---------------------------------------------------------------- lectura
    def obtener_hora(self, a: dict) -> dict:
        """Hora actual del negocio."""
        n = self.clock.now()
        return {"ok": True, "ahora": n.isoformat(), "fecha": n.date().isoformat(), "hora": n.strftime("%H:%M")}

    def listar_servicios(self, a: dict) -> dict:
        """Servicios con duración y precio."""
        return {"ok": True, "servicios": [{"id": s["id"], "nombre": s["nombre"], "duracion_min": s["duracion_min"],
                                           "precio": s["precio"]} for s in self.catalog.servicios()]}

    def consultar_disponibilidad(self, a: dict) -> dict:
        """Horarios libres de un servicio en una fecha (opcional rango de horas)."""
        r = self.av.free_slots(int(a["servicio_id"]), _d(a["fecha"]), a.get("recurso_id"),
                               _t(a["hora_desde"]) if a.get("hora_desde") else "00:00",
                               a["hora_hasta"] if a.get("hora_hasta") else "24:00")
        return {"ok": True, "calendar_ok": r.calendar_ok, "horarios": [_slot_dict(s) for s in r.slots]}

    def buscar_horarios(self, a: dict) -> dict:
        """Próximos N horarios libres a partir de una fecha."""
        r = self.av.buscar_horarios(int(a["servicio_id"]), _d(a["desde_fecha"]), int(a.get("n", 5)), a.get("recurso_id"),
                                    hora_desde=a.get("hora_desde", "00:00"), hora_hasta=a.get("hora_hasta", "24:00"))
        return {"ok": True, "calendar_ok": r.calendar_ok, "horarios": [_slot_dict(s) for s in r.slots]}

    def listar_citas(self, a: dict) -> dict:
        """Citas futuras de un cliente (por correo o teléfono)."""
        if a.get("dueno"):                                  # el dueño (app/voz/CLI): todas las citas próximas
            hoy = self.bk.clock.now().date()
            return {"ok": True, "citas": [_cita_dict(c) for c in self.bk.agenda(hoy, hoy + timedelta(days=90))]}
        correo, tel = _opt(validate_email, a.get("correo"), "correo"), _opt(validate_phone, a.get("telefono"), "telefono")
        if not correo and not tel:
            raise ArgError("identificador:faltante")
        return {"ok": True, "citas": [_cita_dict(c) for c in self.bk.listar_citas(correo, tel)]}

    def listar_tareas(self, a: dict) -> dict:
        """Tareas pendientes."""
        return {"ok": True, "tareas": self.tasks.listar(bool(a.get("incluir_hechas")))}

    # ---------------------------------------------------------------- escritura
    def _owner_check(self, cita_id: int, a: dict) -> None:
        c = self.bk.full(cita_id)
        if not c:
            raise BookingError("cita_inexistente")
        if a.get("dueno"):           # sólo el agente lo pone, y sólo en los canales del dueño (app, voz, CLI)
            return
        correo, tel = _opt(validate_email, a.get("correo"), "correo"), _opt(validate_phone, a.get("telefono"), "telefono")
        if not ((correo and correo == c["cliente_correo"]) or (tel and tel == c["cliente_telefono"])):
            raise BookingError("no_autorizado")

    def crear_cita(self, a: dict) -> dict:
        """Crea una cita (valida formato, disponibilidad y sincroniza con el calendario)."""
        ok, nombre, err = validate_name(a.get("nombre", ""))
        if not ok:
            raise ArgError(f"nombre:{err}")
        notas = a.get("notas")
        if notas is not None and (not isinstance(notas, str) or len(notas) > 120):
            raise ArgError("notas:invalidas")
        c = self.bk.crear_cita(nombre, int(a["servicio_id"]), _d(a["fecha"]), _t(a["hora"]),
                               _opt(validate_email, a.get("correo"), "correo"),
                               _opt(validate_phone, a.get("telefono"), "telefono"), a.get("recurso_id"), notas or None,
                               duracion_min=_dur(a.get("duracion_min")))
        return {"ok": True, "cita": _cita_dict(c), "calendar_ok": c.get("calendar_ok", True)}

    def crear_cita_recurrente(self, a: dict) -> dict:
        """Crea una serie de citas (omite las fechas ocupadas)."""
        ok, nombre, err = validate_name(a.get("nombre", ""))
        if not ok:
            raise ArgError(f"nombre:{err}")
        fechas = [_d(f) for f in a["fechas"]][:26]
        r = self.bk.crear_cita_recurrente(nombre, int(a["servicio_id"]), fechas, _t(a["hora"]),
                                          _opt(validate_email, a.get("correo"), "correo"),
                                          _opt(validate_phone, a.get("telefono"), "telefono"),
                                          a.get("recurso_id"), a.get("regla"),
                                          duracion_min=_dur(a.get("duracion_min")))
        return {"ok": bool(r["creadas"]), "serie_id": r["serie_id"], "creadas": [_cita_dict(c) for c in r["creadas"]],
                "omitidas": r["omitidas"], **({} if r["creadas"] else {"error": "horario_no_disponible"})}

    def reprogramar_cita(self, a: dict) -> dict:
        """Mueve una cita a otra fecha/hora (verifica que sea del cliente)."""
        self._owner_check(int(a["cita_id"]), a)
        return {"ok": True, "cita": _cita_dict(self.bk.reprogramar_cita(int(a["cita_id"]), _d(a["fecha"]), _t(a["hora"])))}

    def cancelar_cita(self, a: dict) -> dict:
        """Cancela una cita (verifica que sea del cliente)."""
        self._owner_check(int(a["cita_id"]), a)
        return {"ok": True, "cita": _cita_dict(self.bk.cancelar_cita(int(a["cita_id"])))}

    def despejar_agenda(self, a: dict) -> dict:
        """Cancela varias citas y borra varias tareas («despeja mi agenda de mañana»). Sólo el dueño, tras confirmar."""
        cids, tids = a.get("cita_ids") or [], a.get("tarea_ids") or []
        for ids in (cids, tids):
            if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids):
                raise ArgError("ids:invalidos")
        if not cids and not tids:
            raise ArgError("ids:vacios")
        canceladas, fallidas = [], []
        for cid in cids[:50]:
            try:
                canceladas.append(_cita_dict(self.bk.cancelar_cita(cid)))
            except BookingError:
                fallidas.append(cid)
        tareas = self.tasks.eliminar(tids[:50]) if tids else {"borradas": [], "fallidas": []}
        return {"ok": bool(canceladas or tareas["borradas"]), "canceladas": canceladas, "citas_fallidas": fallidas,
                "borradas": tareas["borradas"], "tareas_fallidas": tareas["fallidas"],
                **({} if canceladas or tareas["borradas"] else {"error": "nada_borrado"})}

    # ------------------------------------------------------------ computadora del dueño (lista blanca)
    @staticmethod
    def _consulta(a: dict) -> str:
        q = a.get("consulta", "")
        if not isinstance(q, str) or len(q) > 100:
            raise ArgError("consulta:invalida")
        return q.strip()

    def abrir(self, a: dict) -> dict:
        """Abre un sitio o app de la lista blanca («abre YouTube», «abre la calculadora»)."""
        if not isinstance(a.get("destino"), str) or len(a["destino"]) > 60:
            raise ArgError("destino:invalido")
        return self.desktop.abrir(a["destino"])

    def buscar_web(self, a: dict) -> dict:
        """Busca en Google/YouTube/Wikipedia… (la consulta va escapada dentro de la URL)."""
        return self.desktop.buscar(self._consulta(a), str(a.get("sitio", "google")))

    def reproducir_musica(self, a: dict) -> dict:
        """Abre Spotify (o YouTube) buscando la canción/artista."""
        return self.desktop.reproducir(self._consulta(a), "youtube" if a.get("donde") == "youtube" else "spotify")

    def crear_tarea(self, a: dict) -> dict:
        """Crea una tarea/pendiente (y la sube a Notion si está configurado)."""
        ok, titulo, err = validate_title(a.get("titulo", ""))
        if not ok:
            raise ArgError(f"titulo:{err}")
        vence = _d(a["vence"]).isoformat() if a.get("vence") else None
        return {"ok": True, "tarea": self.tasks.crear(titulo, vence)}

    def actualizar_estado_tarea(self, a: dict) -> dict:
        """Cambia el estado de una tarea respetando la FSM TODO→IN_PROGRESS→REVIEW→DONE."""
        return self.tasks.actualizar_estado(int(a["tarea_id"]), str(a["estado"]))

    def editar_tarea(self, a: dict) -> dict:
        """Cambia el título y/o la fecha de una tarea («la tarea 14 es para el domingo»)."""
        titulo = None
        if a.get("titulo"):
            ok, titulo, err = validate_title(a["titulo"])
            if not ok:
                raise ArgError(f"titulo:{err}")
        vence = _d(a["vence"]).isoformat() if a.get("vence") else None
        return self.tasks.editar(int(a["tarea_id"]), titulo, vence, bool(a.get("quitar_fecha")))

    def eliminar_tarea(self, a: dict) -> dict:
        """Borra una o varias tareas (también de Notion). Sólo tras confirmación del usuario."""
        ids = a.get("tarea_ids")
        if not isinstance(ids, list) or not ids or not all(isinstance(i, int) for i in ids):
            raise ArgError("tarea_ids:invalido")
        return self.tasks.eliminar(ids[:50])

    def agregar_lista_espera(self, a: dict) -> dict:
        """Apunta al cliente en la lista de espera de un servicio/fecha."""
        ok, nombre, err = validate_name(a.get("nombre", ""))
        if not ok:
            raise ArgError(f"nombre:{err}")
        r = self.bk.agregar_lista_espera(nombre, _opt(validate_email, a.get("correo"), "correo"),
                                         _opt(validate_phone, a.get("telefono"), "telefono"),
                                         int(a["servicio_id"]), _d(a["fecha"]))
        return {"ok": True, **r}

    def enviar_correo(self, a: dict) -> dict:
        """Envía (o encola) un correo."""
        r = self.mailer.send(a.get("destino", ""), str(a.get("asunto", ""))[:150], str(a.get("cuerpo", ""))[:2000])
        return r

    def reprogramar_lote(self, a: dict) -> dict:
        """ADMIN: cierra un día de un recurso y mueve sus citas."""
        r = self.bk.reprogramar_lote(int(a["recurso_id"]), _d(a["fecha"]), str(a.get("motivo", "ausencia")))
        return {"ok": True, "movidas": [_cita_dict(c) for c in r["movidas"]], "sin_lugar": r["sin_lugar"]}
