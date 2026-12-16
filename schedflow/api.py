"""API HTTP (FastAPI): chat público + endpoints de administración protegidos con X-Admin-Key."""
from __future__ import annotations

import hmac
import json
import logging
import os
import re
import time
from collections import defaultdict, deque
from datetime import date
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from .agent import OWNER_PREFIXES, animacion_de
from .analysis import analyze_text
from .bootstrap import App

WEB = Path(__file__).resolve().parent.parent / "web"
SESSION_RE = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")
LOOPBACK = ("127.0.0.1", "::1", "testclient")
LOCAL_HOSTS = ("127.0.0.1", "localhost", "[::1]", "testserver")


def en_dos_tiempos(anticipo, resultado) -> StreamingResponse:
    """NDJSON: primero {"anticipo": animación} si el mensaje confirma una acción (la app arranca la escena ya),
    luego el resultado completo cuando la acción termina (calendario, Notion, correo…)."""
    def gen():
        anim = anticipo()
        if anim:
            yield json.dumps({"anticipo": anim}) + "\n"
        try:
            out = resultado()
        except ValueError as e:                      # validación (p. ej. audio inválido): mensaje pensado para el usuario
            out = {"error": str(e)}
        except Exception:                            # ya se mandaron encabezados: el detalle va al log, no al cliente
            logging.getLogger("schedflow.api").exception("falló un turno en dos tiempos")
            out = {"error": "No pude completar eso; intenta de nuevo."}
        yield json.dumps(out, ensure_ascii=False, default=str) + "\n"
    return StreamingResponse(gen(), media_type="application/x-ndjson")


def pagina(nombre: str) -> FileResponse:
    """Las páginas siempre se revalidan: si no, la app de escritorio puede seguir mostrando una versión vieja."""
    return FileResponse(WEB / nombre, headers={"Cache-Control": "no-cache"})


def es_local(request: Request) -> bool:
    """Petición hecha en esta computadora: origen loopback y Host loopback (evita DNS rebinding)."""
    origen = request.client.host if request.client else ""
    host = (request.headers.get("host") or "").lower()
    host = host.rsplit(":", 1)[0] if not host.endswith("]") else host
    return origen in LOOPBACK and host in LOCAL_HOSTS


def sesion_permitida(request: Request, sesion: str) -> None:
    """Las sesiones del dueño (app-, voz, cli) ven su agenda y su contacto: sólo desde esta computadora."""
    if not SESSION_RE.match(sesion):
        raise HTTPException(422, "session_id inválido")
    if sesion.lower().startswith(OWNER_PREFIXES) and not es_local(request):   # «APP-x» tampoco
        raise HTTPException(403, "Esa sesión sólo se puede usar desde la computadora del dueño.")


class ChatIn(BaseModel):
    session_id: str = Field(..., max_length=64)
    message: str = Field(..., max_length=2000)


class HablarIn(BaseModel):
    texto: str = Field(..., max_length=2000)
    voz: str | None = Field(None, max_length=80)
    velocidad: float = Field(1.0, ge=0.5, le=2.0)
    limpio: bool = False          # True: `texto` es una frase de /api/voz/frases (ya normalizada)


class VozIn(BaseModel):
    voz: str = Field(..., max_length=80)


class ClienteIn(BaseModel):
    nombre: str = Field(..., max_length=120)
    correo: str | None = Field(None, max_length=200)
    telefono: str | None = Field(None, max_length=20)


class ServicioIn(BaseModel):
    nombre: str = Field(..., max_length=120)
    duracion_min: int
    precio: float | None = None
    activo: bool = True


class LoteIn(BaseModel):
    recurso_id: int
    fecha: date
    motivo: str = "ausencia"


def _voice_service(app: App):
    """Servicio de voz local (Whisper + Piper). None si faltan dependencias (requirements-voice.txt)."""
    try:
        import faster_whisper  # noqa: F401
        import piper  # noqa: F401
    except ImportError:
        return None
    import threading
    from .bootstrap import ROOT
    from .voice.service import VoiceService
    from .voice.stt import WhisperSTT
    stt = WhisperSTT(os.getenv("WHISPER_MODEL", "base"), device=os.getenv("WHISPER_DEVICE", "cpu"),
                     compute_type=os.getenv("WHISPER_COMPUTE", "int8"))
    piper_model = os.getenv("PIPER_MODEL", "")
    svc = VoiceService(app.agent, os.getenv("SCHEDFLOW_ASISTENTE", "Jarvis"), stt, ROOT / "voices",
                       Path(piper_model).stem if piper_model else None)
    # voz por defecto: JARVIS_VOZ (p. ej. «kokoro-ef_dora» o «es_MX-claude-high»); si no, Kokoro si está instalado
    if os.getenv("JARVIS_VOZ"):
        svc.voice = os.environ["JARVIS_VOZ"]
    elif svc.kokoro_installed():
        svc.voice = "kokoro-em_alex"
    threading.Thread(target=stt._load, daemon=True).start()   # precarga: la primera frase no espera al modelo
    return svc


def create_api(app: App, admin_key: str | None = None, rate_per_min: int = 30, voice=False) -> FastAPI:
    """`voice`: False = sin voz local; True = crearla si hay dependencias; o un VoiceService ya hecho (pruebas)."""
    api = FastAPI(title="SchedFlow", version="0.1.0")
    voz = _voice_service(app) if voice is True else (voice or None)
    key = admin_key if admin_key is not None else os.getenv("SCHEDFLOW_ADMIN_KEY", "")
    hits: dict[str, deque] = defaultdict(deque)

    def admin(x_admin_key: str | None = Header(default=None)) -> None:
        if not key:
            raise HTTPException(403, "Panel de administración deshabilitado: define SCHEDFLOW_ADMIN_KEY.")
        if not x_admin_key or not hmac.compare_digest(x_admin_key, key):
            raise HTTPException(401, "Clave de administración inválida.")

    @api.get("/api/health")
    def health():
        return {"ok": True, "negocio": app.catalog.perfil()["nombre"], "calendario": app.calendar.name,
                "llm": app.agent.llm_mode}

    @api.post("/api/chat")
    def chat(body: ChatIn, request: Request, stream: bool = Query(False)):
        sesion_permitida(request, body.session_id)
        q = hits[body.session_id]
        now = time.monotonic()
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= rate_per_min:
            raise HTTPException(429, "Demasiados mensajes; espera un momento.")
        q.append(now)
        def resultado():
            r = app.agent.handle(body.session_id, body.message)
            if voz is not None:
                voz.sync_estado(body.session_id, r.estado)
            return {"texto": r.text, "flujo": r.flujo, "estado": r.estado, "intent": r.intent, "accion": r.accion,
                    "animacion": animacion_de(r.trace)}
        if stream:
            return en_dos_tiempos(lambda: app.agent.anticipar(body.session_id, body.message), resultado)
        return resultado()

    # ---------------------------------------------------------------- visión local («¿qué ves?»)
    from .bootstrap import ROOT as _ROOT
    from .vision import Detector, describe
    vision = Detector(os.getenv("SCHEDFLOW_VISION_MODEL", str(_ROOT / "models" / "yolov10n" / "onnx" / "model.onnx")))

    @api.post("/api/vision")
    async def vision_ver(request: Request):
        """Cuerpo: 640×640 RGB crudo (la página hace el letterbox). Devuelve la descripción y las cajas."""
        if not vision.available:
            raise HTTPException(503, "Falta el modelo de visión (models/yolov10n).")
        raw = await request.body()
        try:
            dets = vision.detect(raw)
        except ValueError as e:
            raise HTTPException(422, str(e))
        texto = describe(dets)
        if app.agent.turnlog:
            app.agent.turnlog.write({"tipo": "vision", "objetos": [d["nombre"] for d in dets], "respuesta": texto})
        return {"texto": texto, "objetos": dets}

    @api.get("/api/analizar")
    def analizar(texto: str = Query(..., max_length=500)):
        """Sin efectos secundarios: muestra palabras clave, estados del AFD y la traza del transductor."""
        return analyze_text(texto, app.clock.now(), app.agent.classifier)

    # ---------------------------------------------------------------- voz local (app de escritorio)
    def need_voice():
        if voz is None:
            raise HTTPException(503, "Voz local no disponible: pip install -r requirements-voice.txt")
        return voz

    @api.get("/api/voz/config")
    def voz_config():
        if voz is None:
            return {"disponible": False}
        return {"disponible": True, "asistente": voz.assistant, "voz": voz.voice, "voces": voz.installed_voices()}

    @api.post("/api/voz/escuchar")
    async def voz_escuchar(request: Request, session_id: str = Query(..., max_length=64),
                           modo: str = Query("despertar"), hablando: str = Query("", max_length=2000),
                           stream: bool = Query(False)):
        v = need_voice()
        sesion_permitida(request, session_id)
        wav = await request.body()
        if not wav or len(wav) > 4_000_000:   # ~2 min de audio a 16 kHz
            raise HTTPException(413, "Audio vacío o demasiado largo")
        try:
            if not stream:
                return v.listen(session_id, wav, modo, hablando)
            heard = v.transcribe(wav, v._session(session_id).estado)
        except ValueError as e:
            raise HTTPException(422, str(e))
        return en_dos_tiempos(lambda: v.anticipar(session_id, heard, modo, hablando),
                              lambda: v.handle_heard(session_id, heard, modo, hablando))

    @api.post("/api/voz/hablar")
    def voz_hablar(body: HablarIn):
        v = need_voice()
        try:
            return Response(v.speak_wav(body.texto, body.voz, body.velocidad, body.limpio), media_type="audio/wav")
        except (RuntimeError, FileNotFoundError) as e:
            raise HTTPException(404, str(e))

    @api.post("/api/voz/frases")
    def voz_frases(body: HablarIn):
        """Divide la respuesta en frases ya listas para decir (la app las sintetiza una por una con limpio=True)."""
        return {"frases": need_voice().frases(body.texto)}

    @api.get("/api/voz/catalogo")
    def voz_catalogo():
        try:
            return need_voice().catalog()
        except OSError as e:
            raise HTTPException(502, f"No pude descargar el catálogo (¿sin internet?): {e}")

    @api.post("/api/voz/descargar")
    def voz_descargar(body: VozIn):
        v = need_voice()
        try:
            v.download(body.voz)
        except ValueError as e:
            raise HTTPException(422, str(e))
        except OSError as e:
            raise HTTPException(502, f"No pude descargar la voz: {e}")
        return {"ok": True, "voces": v.installed_voices()}

    # ---------------------------------------------------------------- administración
    @api.get("/api/admin/citas", dependencies=[Depends(admin)])
    def admin_citas(estado: str | None = None, limit: int = Query(100, le=500)):
        sql = ("SELECT c.id FROM citas c " + ("WHERE c.estado=? " if estado else "") + "ORDER BY c.inicio_utc DESC LIMIT ?")
        ids = app.db.all(sql, (estado, limit) if estado else (limit,))
        return [{k: v for k, v in app.booking.full(r["id"]).items()
                 if k in ("id", "servicio", "recurso", "cliente", "cliente_correo", "cuando", "estado", "sync_estado")}
                for r in ids]

    @api.get("/api/admin/auditoria", dependencies=[Depends(admin)])
    def admin_auditoria(limit: int = Query(100, le=500)):
        return app.db.all("SELECT * FROM auditoria_herramientas ORDER BY id DESC LIMIT ?", (limit,))

    @api.get("/api/admin/bitacora", dependencies=[Depends(admin)])
    def admin_bitacora(sesion: str | None = None, limit: int = Query(200, le=1000)):
        if sesion:
            return app.db.all("SELECT * FROM bitacora_transiciones WHERE sesion=? ORDER BY id DESC LIMIT ?", (sesion, limit))
        return app.db.all("SELECT * FROM bitacora_transiciones ORDER BY id DESC LIMIT ?", (limit,))

    @api.get("/api/admin/outbox", dependencies=[Depends(admin)])
    def admin_outbox(limit: int = Query(100, le=500)):
        return app.db.all("SELECT * FROM outbox ORDER BY id DESC LIMIT ?", (limit,))

    @api.get("/api/admin/tareas", dependencies=[Depends(admin)])
    def admin_tareas():
        return app.tasks.listar(True)

    @api.post("/api/admin/sync", dependencies=[Depends(admin)])
    def admin_sync():
        return {"citas": app.booking.sync_pending(), "tareas": app.tasks.sync_pending()}

    @api.post("/api/admin/recordatorios", dependencies=[Depends(admin)])
    def admin_recordatorios():
        return {"enviados": app.booking.send_due_reminders()}

    @api.post("/api/admin/lote", dependencies=[Depends(admin)])
    def admin_lote(body: LoteIn):
        app.runner.policy.authorize("reprogramar_lote", {"recurso_id": body.recurso_id, "fecha": body.fecha.isoformat(),
                                                         "motivo": body.motivo}, "ADMIN")
        return app.runner.call("admin", "reprogramar_lote", {"recurso_id": body.recurso_id, "fecha": body.fecha.isoformat(),
                                                             "motivo": body.motivo})

    # ---------------------------------------------------------------- base de datos: clientes y servicios (CRUD)
    from .services.datos import DatoInvalido, DatosService
    datos = DatosService(app.db)

    def dato(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except DatoInvalido as e:
            raise HTTPException(e.status, {"mensaje": e.mensaje, "sqlite": e.restriccion})

    @api.get("/api/admin/clientes", dependencies=[Depends(admin)])
    def admin_clientes():
        return datos.clientes()

    @api.post("/api/admin/clientes", dependencies=[Depends(admin)], status_code=201)
    def admin_cliente_alta(body: ClienteIn):
        return dato(datos.crear_cliente, body.nombre, body.correo, body.telefono)

    @api.put("/api/admin/clientes/{cid}", dependencies=[Depends(admin)])
    def admin_cliente_editar(cid: int, body: ClienteIn):
        return dato(datos.actualizar_cliente, cid, body.nombre, body.correo, body.telefono)

    @api.delete("/api/admin/clientes/{cid}", dependencies=[Depends(admin)])
    def admin_cliente_baja(cid: int):
        return dato(datos.eliminar_cliente, cid)

    @api.get("/api/admin/servicios", dependencies=[Depends(admin)])
    def admin_servicios():
        return datos.servicios()

    @api.post("/api/admin/servicios", dependencies=[Depends(admin)], status_code=201)
    def admin_servicio_alta(body: ServicioIn):
        return dato(datos.crear_servicio, body.nombre, body.duracion_min, body.precio, body.activo)

    @api.put("/api/admin/servicios/{sid}", dependencies=[Depends(admin)])
    def admin_servicio_editar(sid: int, body: ServicioIn):
        return dato(datos.actualizar_servicio, sid, body.nombre, body.duracion_min, body.precio, body.activo)

    @api.delete("/api/admin/servicios/{sid}", dependencies=[Depends(admin)])
    def admin_servicio_baja(sid: int):
        return dato(datos.eliminar_servicio, sid)

    @api.get("/api/admin/agenda", dependencies=[Depends(admin)])
    def admin_agenda(limit: int = Query(100, le=500)):
        """Vista v_agenda (citas con nombres) + la UDF dia_semana()."""
        return app.db.all("SELECT cita_id, dia_semana(c.inicio_utc) AS dia, v.fecha, v.hora, v.minutos, v.servicio, "
                          "v.atiende, v.cliente, v.estado FROM v_agenda v JOIN citas c ON c.id = v.cita_id "
                          "ORDER BY c.inicio_utc DESC LIMIT ?", (limit,))

    # ---------------------------------------------------------------- tablero en vivo (sin internet)
    def solo_local(request: Request) -> None:
        """El tablero muestra la agenda del dueño: sólo se sirve a la propia máquina (127.0.0.1 / ::1)."""
        if not es_local(request):
            raise HTTPException(403, "El tablero sólo se abre desde esta computadora.")

    @api.get("/api/tablero", dependencies=[Depends(solo_local)])
    def tablero(desde: date | None = None, dias: int = Query(7, ge=1, le=62)):
        """Citas de `dias` días desde `desde` (por omisión, el lunes de esta semana) y todas las tareas."""
        from datetime import timedelta
        from .timeutil import from_utc_iso, to_utc_iso
        tz = app.booking.tz
        now = app.clock.now()
        hoy = now.date()
        d0 = desde or hoy - timedelta(days=hoy.weekday())
        a, b = to_utc_iso(d0, "00:00", tz), to_utc_iso(d0 + timedelta(days=dias), "00:00", tz)
        rows = app.db.all(
            "SELECT c.id, c.inicio_utc, c.fin_utc, c.notas, c.estado, c.serie_id, s.nombre AS servicio, "
            "r.nombre AS recurso, cl.nombre AS cliente FROM citas c JOIN servicios s ON s.id=c.servicio_id "
            "JOIN recursos r ON r.id=c.recurso_id JOIN clientes cl ON cl.id=c.cliente_id "
            "WHERE c.estado='agendada' AND c.inicio_utc < ? AND c.fin_utc > ? ORDER BY c.inicio_utc", (b, a))
        from .replies import etiqueta_cita
        citas = []
        for r in rows:
            i, f = from_utc_iso(r["inicio_utc"], tz), from_utc_iso(r["fin_utc"], tz)
            citas.append({"id": r["id"], "fecha": i.date().isoformat(), "inicio": i.strftime("%H:%M"),
                          "fin": f.strftime("%H:%M"), "titulo": etiqueta_cita(r["servicio"], r["notas"]),
                          "cliente": r["cliente"], "recurso": r["recurso"], "serie": r["serie_id"]})
        horario = {str(k): v for k, v in app.catalog.horario_semanal().items()}
        return {"hoy": hoy.isoformat(), "ahora": now.strftime("%H:%M"), "desde": d0.isoformat(), "dias": dias,
                "negocio": app.catalog.perfil()["nombre"], "horario": horario, "citas": citas,
                "tareas": app.tasks.listar(True)}

    @api.get("/tablero", include_in_schema=False)
    @api.get("/tablero/{vista}", include_in_schema=False)
    def tablero_page(vista: str = "calendario"):
        return pagina("tablero.html")

    # ---------------------------------------------------------------- estáticos
    @api.get("/", include_in_schema=False)
    def index():
        return pagina("index.html")

    @api.get("/voz", include_in_schema=False)
    def voz_page():
        return pagina("voz.html")

    @api.get("/admin", include_in_schema=False)
    def admin_page():
        return pagina("admin.html")

    @api.get("/datos", include_in_schema=False)
    def datos_page():
        return pagina("datos.html")

    return api
