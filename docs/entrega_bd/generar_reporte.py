"""Genera el reporte de evidencias (HTML listo para imprimir a PDF).

Fuentes, todas reales: el esquema (PRAGMA sobre una BD recién creada), el código del proyecto, las capturas y el
registro de consultas SQL (`evidencias/sqllog.json`) que guarda la corrida automatizada de la demo.

    python docs/entrega_bd/generar_reporte.py [paginas.json]   →  docs/entrega_bd/reporte.html
"""
from __future__ import annotations

import html
import json
import sys
from pathlib import Path

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parents[1]
sys.path.insert(0, str(RAIZ))
from schedflow.db.database import Database  # noqa: E402

EV = AQUI / "evidencias"
LOG = json.loads((EV / "sqllog.json").read_text(encoding="utf-8"))
PAGS = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")) if len(sys.argv) > 1 else {}
e = html.escape

INTEGRANTES = ["Alvarado Rivera José de Jesús", "Ortiz Vergara Leonardo", "Pérez Serrano Jhosue Andree",
               "Ramírez Ramírez Haziel", "Rodríguez García Axel", "Rojas Ramírez Juan Pablo"]

PROPOSITO = {
    "perfil_negocio": "Configuración del negocio (una sola fila: CHECK id = 1).",
    "servicios": "Catálogo de servicios con duración y precio.",
    "servicio_alias": "Sinónimos con que el cliente nombra un servicio.",
    "recursos": "Personas que atienden (o salas).",
    "recurso_servicio": "Relación muchos a muchos: qué recurso ofrece qué servicio.",
    "reglas_disponibilidad": "Horario semanal de cada recurso.",
    "excepciones_disponibilidad": "Ausencias o cambios de horario en fechas concretas.",
    "clientes": "Personas que agendan citas.",
    "citas_recurrentes": "Series de citas (p. ej. cada semana).",
    "citas": "Tabla central: cliente + servicio + recurso + horario y estado.",
    "historial_citas": "Bitácora de altas, reprogramaciones y cancelaciones (la llenan disparadores).",
    "lista_espera": "Clientes que esperan un lugar en una fecha.",
    "conversaciones": "Estado de la conversación de cada sesión del chat.",
    "bitacora_transiciones": "Transiciones de los autómatas del agente.",
    "validaciones": "Resultado de cada validación de datos del agente.",
    "auditoria_herramientas": "Auditoría de cada acción que ejecuta el agente.",
    "tareas": "Pendientes del dueño del negocio.",
    "outbox": "Correos salientes (confirmaciones y recordatorios).",
    "eventos_locales": "Eventos del calendario local (sin Google Calendar).",
}

# ------------------------------------------------------------------ utilidades
SECCIONES: list[tuple[str, str]] = []


def h(nivel: int, num: str, titulo: str) -> str:
    ident = "s" + num.replace(".", "_")
    if nivel <= 3:
        SECCIONES.append((num, titulo))
    return f'<h{nivel} id="{ident}">{num}. {e(titulo)}</h{nivel}>' if num else f"<h{nivel}>{e(titulo)}</h{nivel}>"


def busca(escena: str, contiene: str, k: int = 0) -> dict:
    """k-ésimo resultado (de la escena) cuyo SQL contiene el texto."""
    hits = [r for x in LOG if x["escena"] == escena for r in x["resultados"] if contiene in r["sql"]]
    if len(hits) <= k:
        raise KeyError(f"{escena}: {contiene} #{k}")
    return hits[k]


def tabla(r: dict, max_filas: int = 14, rol: str | None = None) -> str:
    cab = f'<div class="sqlq">{("[" + rol + "] ") if rol else ""}sqlite&gt; {e(r["sql"])}</div>'
    if not r["ok"]:
        return cab + f'<div class="sqlerr">Error: {e(r["error"])}</div>'
    if not r.get("columnas"):
        return cab + f'<div class="sqlok">OK · {r.get("afectadas", 0)} fila(s) afectada(s)</div>'
    filas = r["filas"][:max_filas]
    t = "<table class='res'><tr>" + "".join(f"<th>{e(str(c))}</th>" for c in r["columnas"]) + "</tr>"
    for f in filas:
        t += "<tr>" + "".join('<td class="nul">NULL</td>' if v is None else f'<td class="{"pre" if isinstance(v, str) and chr(10) in v else ""}">{e(str(v))}</td>' for v in f) + "</tr>"
    t += "</table>"
    n = len(r["filas"])
    return cab + t + f'<div class="nfil">({n} fila{"s" if n != 1 else ""}{", se muestran " + str(max_filas) if n > max_filas else ""})</div>'


def img(nombre: str, pie: str, ancho: str = "100%") -> str:
    return f'<figure><img src="evidencias/{nombre}.png" style="width:{ancho}"><figcaption>{e(pie)}</figcaption></figure>'


def codigo(ruta: str, desde: str, n: int) -> str:
    lineas = (RAIZ / ruta).read_text(encoding="utf-8").splitlines()
    i = next(k for k, l in enumerate(lineas) if desde in l)
    return f'<div class="codtit">{e(ruta)} (líneas {i + 1}–{i + n})</div><pre class="cod">{e(chr(10).join(lineas[i:i + n]))}</pre>'


def evidencia(titulo: str, antes: str, operacion: str, despues: str, explicacion: str) -> str:
    return (f'<div class="ev"><h4>{e(titulo)}</h4>'
            f'<div class="paso"><span class="et a">1 · Antes (consola SQL)</span>{antes}</div>'
            f'<div class="paso"><span class="et o">2 · Operación desde la interfaz</span>{operacion}</div>'
            f'<div class="paso"><span class="et d">3 · Después (consola SQL)</span>{despues}</div>'
            f'<div class="paso expl"><span class="et x">4 · Explicación</span><p>{explicacion}</p></div></div>')


# ------------------------------------------------------------------ esquema real
db = Database()
tablas = [r["name"] for r in db.all("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY rowid")]
vistas = [r["name"] for r in db.all("SELECT name FROM sqlite_master WHERE type='view' ORDER BY name")]
triggers = db.all("SELECT name, tbl_name FROM sqlite_master WHERE type='trigger' ORDER BY rowid")
indices = db.all("SELECT name, tbl_name FROM sqlite_master WHERE type='index' AND sql IS NOT NULL ORDER BY name")


def estructura_html() -> str:
    t = "<table class='doc'><tr><th>Tabla</th><th>Propósito</th><th>Col.</th><th>Llave primaria</th><th>Llaves foráneas</th></tr>"
    for n in tablas:
        info = db.all(f"PRAGMA table_info({n})")
        pk = ", ".join(c["name"] for c in sorted(info, key=lambda c: c["pk"]) if c["pk"])
        fks = db.all(f"PRAGMA foreign_key_list({n})")
        fk = "<br>".join(f'{f["from"]} → {f["table"]}({f["to"]})' for f in fks) or "—"
        t += f"<tr><td><b>{n}</b></td><td>{e(PROPOSITO.get(n, ''))}</td><td class='c'>{len(info)}</td><td>{pk}</td><td>{fk}</td></tr>"
    return t + "</table>"


def fks_html() -> str:
    t = "<table class='doc'><tr><th>Tabla (hijo)</th><th>Columna</th><th>Referencia (padre)</th><th>ON DELETE</th><th>Efecto</th></tr>"
    for n in tablas:
        for f in db.all(f"PRAGMA foreign_key_list({n})"):
            od = f["on_delete"]
            efecto = ("Al borrar el padre se borran sus filas" if od == "CASCADE"
                      else "Impide borrar el padre mientras tenga filas relacionadas")
            t += f"<tr><td>{n}</td><td>{f['from']}</td><td>{f['table']}({f['to']})</td><td>{od}</td><td>{efecto}</td></tr>"
    return t + "</table>"


def columnas_tabla(nombre: str) -> str:
    sql = db.one("SELECT sql FROM sqlite_master WHERE name=?", (nombre,))["sql"]
    return f'<pre class="cod">{e(sql)}</pre>'


# ------------------------------------------------------------------ documento
S = []
S.append(f"""
<section class="portada">
  <div class="inst">Instituto Tecnológico Superior de Irapuato (ITESI)</div>
  <div class="mat">Taller de Base de Datos</div>
  <h1>Evidencia final de implementación y funcionamiento de la base de datos del proyecto integrador</h1>
  <h2>SchedFlow · agente de agenda para negocios de servicios</h2>
  <div class="eqp"><b>Equipo OPT-KOR</b><br>{'<br>'.join(INTEGRANTES)}</div>
  <div class="datos">Docente: ______________________________<br>Grupo: ____________<br>Irapuato, Guanajuato · diciembre de 2026</div>
</section>""")

cuerpo = []
cuerpo.append(h(2, "1", "Objetivo"))
cuerpo.append("""<p>Demostrar la correcta implementación, integración y funcionamiento de la base de datos de SchedFlow,
mediante evidencias que permiten verificar la interacción entre las interfaces del sistema y la base de datos: el diseño
final (diagrama entidad-relación, estructura, script, llaves y restricciones), las operaciones de registro, consulta,
actualización y eliminación realizadas desde las interfaces con su impacto comprobado directamente en la base, la
validación de datos y el manejo de errores, y la aplicación de los temas del semestre (disparadores, transacciones,
vistas, consultas con funciones, funciones definidas por el usuario, roles y privilegios, y conectividad desde Python).</p>
<p><b>Entregables que acompañan a este reporte:</b> <code>schedflow_bd.sql</code> (script completo), el video
<code>SchedFlow_BD_evidencia.mp4</code> y el código fuente del proyecto.</p>""")

cuerpo.append(h(2, "2", "Descripción del sistema y método de evidencia"))
cuerpo.append("""<p>SchedFlow es un agente de agenda de uso general (citas, reuniones y tareas). Los clientes agendan,
reprogramam y cancelan citas conversando con un chat; el dueño del negocio administra sus tareas por el mismo chat y
mantiene los catálogos (clientes y servicios) en el panel web «Base de datos». Toda la información persiste en
<b>SQLite 3</b>, una base de datos relacional embebida que vive en un archivo (<code>schedflow.db</code>).</p>
<table class="doc"><tr><th>Capa</th><th>Tecnología</th><th>Función</th></tr>
<tr><td>Interfaces</td><td>HTML + JavaScript</td><td>Chat de clientes y del dueño (<code>/</code>), panel «Base de datos» (<code>/datos</code>), tablero en vivo (<code>/tablero</code>)</td></tr>
<tr><td>API</td><td>Python 3 · FastAPI</td><td>Endpoints REST (<code>/api/chat</code>, <code>/api/admin/clientes</code>, <code>/api/admin/servicios</code>, …)</td></tr>
<tr><td>Lógica</td><td>Python (servicios)</td><td>Reglas de negocio de citas, tareas y catálogos</td></tr>
<tr><td>Acceso a datos</td><td>Módulo <code>sqlite3</code> · clase <code>Database</code></td><td>Conexión, transacciones, consultas parametrizadas, UDF</td></tr>
<tr><td>Base de datos</td><td>SQLite 3 (archivo)</td><td>19 tablas, 4 vistas, 9 disparadores, 3 índices</td></tr></table>
<p><b>Método de evidencia.</b> Para comprobar que cada operación tiene un impacto real y persistente, se usó una
<b>consola SQL independiente</b> (<code>python -m schedflow.db.consola</code>) que abre el mismo archivo <code>.db</code>
con su propia conexión <code>sqlite3</code>, sin pasar por la aplicación. Por cada operación se consultó la base
<i>antes</i>, se ejecutó la operación desde la interfaz y se volvió a consultar <i>después</i>. Las tablas de resultados
de este reporte son la salida real de esas consultas, registrada automáticamente durante la ejecución.</p>""")

# ---- 3. Diseño
cuerpo.append(h(2, "3", "Diseño e implementación de la base de datos"))
cuerpo.append(h(3, "3.1", "Diagrama entidad-relación actualizado"))
cuerpo.append("""<p>El diagrama se genera leyendo el esquema real con <code>PRAGMA table_info</code> y
<code>PRAGMA foreign_key_list</code> (<code>docs/entrega_bd/diagrama_er.py</code>), por lo que corresponde exactamente
a la versión final. La entidad central es <b>citas</b>, que relaciona a un cliente, un servicio y un recurso (quien
atiende); <b>recurso_servicio</b> resuelve la relación muchos a muchos entre recursos y servicios.</p>
<figure class="er"><img src="diagrama_er.svg"><figcaption>Figura 1. Diagrama entidad-relación de SchedFlow (notación pata de gallo).</figcaption></figure>""")
cuerpo.append(h(3, "3.2", "Estructura final de la base de datos"))
cuerpo.append(f"<p>La base final tiene <b>{len(tablas)} tablas</b>, <b>{len(vistas)} vistas</b> "
              f"({', '.join(vistas)}), <b>{len(triggers)} disparadores</b> y <b>{len(indices)} índices</b> "
              "(además de los índices automáticos de las llaves primarias y UNIQUE).</p>")
cuerpo.append(estructura_html())
cuerpo.append("<p>Índices creados explícitamente: " + ", ".join(f"<code>{i['name']}</code> ({i['tbl_name']})" for i in indices) + ".</p>")
cuerpo.append(h(3, "3.3", "Script de creación de la base de datos, tablas y restricciones"))
cuerpo.append("""<p>El script completo se entrega como <code>docs/entrega_bd/schedflow_bd.sql</code> (copia fiel de
<code>schedflow/db/schema.sql</code>, el mismo archivo que ejecuta la aplicación al arrancar, más datos de ejemplo y
consultas de comprobación). En SQLite no existe <code>CREATE DATABASE</code>: la base se crea al abrir el archivo.</p>
<pre class="cod">sqlite3 schedflow.db &lt; schedflow_bd.sql
-- o desde Python:
python -c "import sqlite3; sqlite3.connect('schedflow.db').executescript(open('schedflow_bd.sql', encoding='utf-8').read())"</pre>
<p>Se verificó ejecutándolo sobre una base vacía: crea 19 tablas, 4 vistas, 9 disparadores y 3 índices, y
<code>PRAGMA integrity_check</code> y <code>PRAGMA foreign_key_check</code> no reportan problemas. Como ejemplo, la
definición de la tabla central:</p>""" + columnas_tabla("citas"))
cuerpo.append(h(3, "3.4", "Llaves primarias y foráneas"))
cuerpo.append("""<p>Todas las tablas tienen llave primaria: entera autoincremental (<code>INTEGER PRIMARY KEY
AUTOINCREMENT</code>, que nunca reutiliza un id borrado), compuesta en <code>recurso_servicio (recurso_id, servicio_id)</code>,
de texto en <code>conversaciones (sesion)</code> y restringida a una sola fila en <code>perfil_negocio (CHECK id = 1)</code>.
Las llaves foráneas se activan en cada conexión con <code>PRAGMA foreign_keys = ON</code>:</p>""" + fks_html())
cuerpo.append(h(3, "3.5", "Restricciones de integridad"))
cuerpo.append("""<table class="doc"><tr><th>Tipo</th><th>Dónde</th><th>Regla</th></tr>
<tr><td>NOT NULL</td><td>Todas las columnas obligatorias</td><td>p. ej. <code>clientes.nombre</code>, <code>citas.inicio_utc</code></td></tr>
<tr><td>UNIQUE</td><td>servicios.nombre, servicio_alias.alias, recursos.nombre, clientes.correo, clientes.telefono</td><td>No se repiten</td></tr>
<tr><td>CHECK</td><td>citas.estado</td><td>IN ('agendada','cancelada','completada','no_asistio')</td></tr>
<tr><td>CHECK</td><td>citas</td><td>fin_utc &gt; inicio_utc</td></tr>
<tr><td>CHECK</td><td>servicios.duracion_min</td><td>&gt; 0</td></tr>
<tr><td>CHECK</td><td>reglas_disponibilidad</td><td>dia_semana BETWEEN 0 AND 6; inicio/fin con formato HH:MM (GLOB); fin &gt; inicio</td></tr>
<tr><td>CHECK</td><td>tareas.estado, citas.sync_estado, outbox.estado, historial_citas.accion</td><td>Dominio cerrado de valores</td></tr>
<tr><td>DEFAULT</td><td>Estados, fechas de creación</td><td>p. ej. <code>creado_en DEFAULT (strftime(... 'now'))</code></td></tr>
<tr><td>FOREIGN KEY</td><td>11 relaciones</td><td>CASCADE en catálogos; RESTRICT implícito (NO ACTION) en citas, lista de espera y series</td></tr>
<tr><td>TRIGGER</td><td>citas, clientes, servicios, tareas</td><td>No traslape de citas, formato de correo, servicio con citas futuras, título no vacío (sección 6.1)</td></tr></table>""")

# ---- 4. Interfaces
cuerpo.append(h(2, "4", "Conectividad y funcionamiento de las interfaces"))
cuerpo.append("""<p>Las interfaces se comunican con la API, y la API con la base mediante la clase <code>Database</code>.
La tabla resume qué operación de base de datos produce cada acción de la interfaz:</p>
<table class="doc"><tr><th>Interfaz</th><th>Acción</th><th>Endpoint</th><th>Efecto en la base</th></tr>
<tr><td>Panel «Base de datos»</td><td>Registrar cliente / servicio</td><td>POST /api/admin/clientes · /servicios</td><td>INSERT (en transacción)</td></tr>
<tr><td>Panel «Base de datos»</td><td>Listar clientes, servicios, agenda</td><td>GET /api/admin/…</td><td>SELECT sobre vistas v_clientes_resumen, v_resumen_servicios, v_agenda</td></tr>
<tr><td>Panel «Base de datos»</td><td>Editar</td><td>PUT /api/admin/clientes/{id}</td><td>UPDATE</td></tr>
<tr><td>Panel «Base de datos»</td><td>Eliminar</td><td>DELETE /api/admin/clientes/{id}</td><td>DELETE (rechazado por FK si tiene citas)</td></tr>
<tr><td>Chat del cliente</td><td>Agendar cita</td><td>POST /api/chat</td><td>INSERT cliente + INSERT cita en una transacción; trigger → historial</td></tr>
<tr><td>Chat del cliente</td><td>Ver mis citas</td><td>POST /api/chat</td><td>SELECT con JOIN</td></tr>
<tr><td>Chat del cliente</td><td>Reprogramar / cancelar</td><td>POST /api/chat</td><td>UPDATE de horario / estado; trigger → historial</td></tr>
<tr><td>Chat del dueño</td><td>Anotar, renombrar, borrar tarea</td><td>POST /api/chat</td><td>INSERT / UPDATE / DELETE en tareas</td></tr></table>
<p>Las rutas de administración exigen la cabecera <code>X-Admin-Key</code>; las sesiones del dueño sólo se aceptan
desde la propia computadora. Los errores de la base (UNIQUE, CHECK, FOREIGN KEY, disparadores) se traducen a mensajes
claros para la persona y se devuelven con el código HTTP adecuado (409 conflicto, 422 dato inválido, 404 no existe),
mostrando también el error original de SQLite.</p>""")
cuerpo.append('<div class="dos">' + img("registro_captura", "Figura 2. Panel «Base de datos»: captura de un cliente nuevo.") +
              img("chat_agendar", "Figura 3. Chat del cliente: agendar una cita conversando.") + "</div>")

# ---- 5. Evidencias
cuerpo.append(h(2, "5", "Evidencia del impacto directo en la base de datos"))
cuerpo.append("<p>Cada evidencia sigue el orden pedido: estado antes, operación desde la interfaz, estado después y explicación. "
              "Las operaciones se ejecutaron en este orden sobre la misma base.</p>")
cuerpo.append(h(3, "5.1", "Registro de un nuevo cliente (INSERT)"))
cuerpo.append(evidencia("Alta de «Ricardo Navarro» desde el panel",
    tabla(busca("registro", "FROM clientes", 0)),
    img("registro_captura", "Captura de datos en el formulario «Nuevo cliente».") + img("registro_despues", "La interfaz confirma «Registrado cliente #6» y lo muestra en la lista."),
    tabla(busca("registro", "FROM clientes", 1)),
    "La tabla <code>clientes</code> pasó de 5 a 6 filas. La fila nueva (id 6) tiene exactamente los datos capturados; el "
    "teléfono se guardó normalizado (<code>4625550101</code>, sin espacios) y el correo en minúsculas. El INSERT se ejecutó "
    "dentro de una transacción (<code>db.tx()</code>)."))
cuerpo.append(h(3, "5.2", "Consulta y visualización de información (SELECT)"))
cuerpo.append(evidencia("Pestaña «Agenda (vista)»",
    "<p>Consulta sin efectos: el estado de la base no cambia.</p>",
    img("consulta_agenda", "La pestaña Agenda lista las citas con cliente, servicio, quién atiende y día de la semana."),
    tabla(busca("consulta", "v_agenda")),
    "La interfaz y la consola muestran los mismos 5 registros porque ambas leen la vista <code>v_agenda</code>, que une "
    "citas, clientes, servicios y recursos. La columna «Día» la calcula la función definida por el usuario "
    "<code>dia_semana()</code>."))
cuerpo.append(h(3, "5.3", "Actualización de un registro existente (UPDATE)"))
cuerpo.append(evidencia("Corrección del correo y el teléfono del cliente 6",
    tabla(busca("actualizacion", "WHERE id = 6", 0)),
    img("actualizacion_edicion", "Modo edición: el formulario se llena con los datos actuales y se corrigen.") + img("actualizacion_despues", "La interfaz confirma «Cambios guardados en cliente #6»."),
    tabla(busca("actualizacion", "WHERE id = 6", 1)),
    "Se modificó la misma fila (id 6, misma fecha de creación): <code>correo</code> cambió de "
    "<code>ricardo.navarro@correo.com</code> a <code>ricardo.nav@correo.com</code> y <code>telefono</code> de "
    "<code>4625550101</code> a <code>4625550202</code>. No se creó ninguna fila nueva."))
cuerpo.append(h(3, "5.4", "Validación de datos y manejo de errores"))
cuerpo.append('<div class="ev"><h4>Cuatro intentos inválidos: ninguno llega a guardarse</h4><div class="dos">' +
    img("val_unique", "a) Correo repetido → restricción UNIQUE (HTTP 409).") +
    img("val_correo", "b) Correo sin «@» → disparador trg_cliente_correo_ins (HTTP 422).") + "</div><div class='dos'>" +
    img("val_nombre", "c) Nombre vacío → validación de la aplicación (HTTP 422).") +
    img("val_check", "d) Servicio con duración 0 → restricción CHECK (HTTP 422).") + "</div>" +
    '<div class="paso"><span class="et d">Estado de la base después de los intentos</span>' +
    tabla(busca("validacion1", "COUNT(*)")) + tabla(busca("validacion1", "Mariana")) + "</div>" +
    '<div class="paso"><span class="et o">Corrección: duración 60 min</span>' + img("servicio_alta", "Con datos válidos, el servicio «Tinte» se registra.") +
    tabla(busca("validacion2", "FROM servicios")) + "</div>" +
    '<div class="paso expl"><span class="et x">Explicación</span><p>La validación está en capas: la aplicación revisa lo '
    'básico (nombre obligatorio, teléfono de 10 dígitos, tipos de dato) y la base de datos impone las reglas de integridad '
    '(UNIQUE, CHECK, llaves foráneas y disparadores), de modo que ningún dato inválido entra aunque se use otra vía. El '
    'servicio traduce cada error de SQLite a un mensaje claro y lo muestra junto al error original. La tabla '
    '<code>clientes</code> siguió con 6 filas y no existe ninguna «Mariana».</p></div></div>')
cuerpo.append(h(3, "5.5", "Eliminación de registros, cuando corresponde (DELETE)"))
cuerpo.append(evidencia("Baja de un cliente sin citas y rechazo de un cliente con citas",
    tabla(busca("eliminacion", "SELECT id, nombre FROM clientes", 0)),
    img("baja_ok", "El cliente #6 (sin citas) se elimina tras confirmar «¿Seguro?».") + img("baja_fk", "María López tiene citas: la llave foránea impide eliminarla."),
    tabla(busca("eliminacion", "SELECT id, nombre FROM clientes", 1)) + tabla(busca("eliminacion", "María López")),
    "La fila de Ricardo (id 6) desapareció de <code>clientes</code>. En cambio, el DELETE de María López falló con "
    "<code>FOREIGN KEY constraint failed</code> porque <code>citas.cliente_id</code> la referencia: sus dos citas siguen "
    "intactas. La eliminación sólo procede cuando no deja registros huérfanos."))
cuerpo.append(h(3, "5.6", "Chat del cliente: agendar una cita (INSERT en transacción)"))
cuerpo.append(evidencia("Carlos Méndez agenda un corte el viernes a las 4 pm",
    tabla(busca("agendar", "COUNT(*)")) + tabla(busca("agendar", "LIKE 'Carlos%'", 0)),
    img("chat_agendar", "El agente pide el correo, resume la cita y la guarda tras la confirmación «sí»."),
    tabla(busca("agendar", "v_agenda")) + tabla(busca("agendar", "LIKE 'Carlos%'", 1)),
    "Con una sola confirmación se insertaron dos filas relacionadas en una transacción: el cliente (id 7; el id 6 no se "
    "reutiliza por AUTOINCREMENT) y la cita 6, que referencia a ese cliente, al servicio Corte y a Ana. El disparador "
    "<code>trg_cita_no_traslape_ins</code> verificó que Ana estuviera libre y <code>trg_cita_historial_ins</code> registró el alta."))
cuerpo.append(h(3, "5.7", "Chat del cliente: reprogramar la cita (UPDATE)"))
cuerpo.append(evidencia("Mover la cita al sábado a las 11 am",
    tabla(busca("reprogramar", "WHERE id = 6", 0)),
    img("chat_reprogramar", "El agente confirma el cambio de horario."),
    tabla(busca("reprogramar", "WHERE id = 6", 1)) + tabla(busca("reprogramar", "historial_citas")),
    "La misma fila (cita 6) cambió <code>inicio_utc</code> de <code>2026-12-11T22:00:00Z</code> (viernes 4:00 pm en México, "
    "UTC−6) a <code>2026-12-12T17:00:00Z</code> (sábado 11:00 am) y se actualizó <code>actualizado_en</code>. El disparador "
    "<code>trg_cita_historial_upd</code> guardó el horario anterior y el nuevo sin que la aplicación lo pidiera."))
cuerpo.append(h(3, "5.8", "Chat del cliente: cancelar la cita (baja lógica)"))
cuerpo.append(evidencia("Cancelación de la cita 6",
    "<p>Estado previo: la cita 6 está <code>agendada</code> (ver 5.7).</p>",
    img("chat_cancelar", "El agente pide confirmación y cancela."),
    tabla(busca("cancelar", "SELECT id, estado")) + tabla(busca("cancelar", "historial_citas")) + tabla(busca("cancelar", "v_resumen_servicios")),
    "Cancelar una cita no borra la fila: su <code>estado</code> pasa a <code>cancelada</code>. Así se conservan el historial "
    "(tres movimientos: creada, reprogramada, cancelada) y las estadísticas: la vista de resumen cuenta ya una cancelación "
    "de «Corte» y deja de sumarla al ingreso estimado."))
cuerpo.append(h(3, "5.9", "Chat del dueño: tareas (INSERT, UPDATE y DELETE)"))
cuerpo.append(evidencia("Anotar, renombrar y borrar una tarea",
    tabla(busca("tareas1", "SELECT * FROM tareas;")),
    img("tareas_alta_edicion", "El dueño anota la tarea y luego le cambia el nombre.") + img("tareas_baja", "Al pedir borrarla, el agente pide confirmación."),
    tabla(busca("tareas1", "WHERE id = 4", 0)) + tabla(busca("tareas1", "WHERE id = 4", 1)) + tabla(busca("tareas2", "FROM tareas")),
    "La tarea 4 se insertó con su vencimiento (lunes 14 de diciembre), después se actualizó su título en la misma fila y "
    "finalmente se eliminó físicamente: la tabla volvió a sus tres tareas originales."))
cuerpo.append(h(3, "5.10", "Persistencia de la información"))
cuerpo.append(evidencia("Reinicio completo del servidor de la aplicación",
    "<p>Se detuvo el proceso del servidor (se pierde todo lo que estuviera en memoria) y se volvió a iniciar.</p>",
    img("persistencia", "Tras reiniciar, el panel vuelve a mostrar los clientes, incluido Carlos Méndez."),
    tabla(busca("persistencia", "v_clientes_resumen")),
    "Los datos sobreviven al reinicio porque se guardan en el archivo de la base de datos (modo WAL), no en memoria. "
    "La consola, que tiene su propia conexión al archivo, muestra los mismos registros."))

# ---- 6. Temas
cuerpo.append(h(2, "6", "Aplicación de los temas abordados durante el semestre"))
cuerpo.append("<p>Se implementaron y comprobaron siete de los ocho elementos de la lista (se piden al menos tres). "
              "SQLite no tiene procedimientos almacenados; su papel lo cumplen los servicios de Python que encapsulan "
              "cada operación dentro de una transacción.</p>")
cuerpo.append(h(3, "6.1", "Disparadores (triggers)"))
cuerpo.append("<p><b>Finalidad:</b> ejecutar reglas automáticamente en la propia base ante INSERT o UPDATE, sin depender de "
              "la aplicación. <b>Aportación:</b> garantizan que nunca haya dos citas traslapadas para el mismo recurso, "
              "llevan el historial de cada cita, validan el formato del correo, impiden desactivar un servicio con citas "
              "futuras y evitan tareas sin título.</p>" +
              "<table class='doc'><tr><th>Disparador</th><th>Tabla</th></tr>" +
              "".join(f"<tr><td><code>{t['name']}</code></td><td>{t['tbl_name']}</td></tr>" for t in triggers) + "</table>" +
              codigo("schedflow/db/schema.sql", "CREATE TRIGGER IF NOT EXISTS trg_cita_no_traslape_ins", 8) +
              codigo("schedflow/db/schema.sql", "CREATE TRIGGER IF NOT EXISTS trg_cita_historial_upd", 12) +
              "<p><b>Evidencia:</b> un INSERT directo que copia la cita 1 es rechazado; una tarea con título en blanco también.</p>" +
              tabla(busca("triggers", "INSERT INTO citas")) + tabla(busca("triggers", "INSERT INTO tareas")))
cuerpo.append(h(3, "6.2", "Transacciones"))
cuerpo.append("<p><b>Finalidad:</b> agrupar varias sentencias en una unidad atómica (todo o nada). <b>Aportación:</b> al "
              "agendar, el cliente y su cita se guardan juntos; si el disparador de traslape rechaza la cita, también se "
              "deshace el alta del cliente. La clase <code>Database</code> abre <code>BEGIN IMMEDIATE</code> (bloqueo de "
              "escritura desde el inicio, evita condiciones de carrera entre dos clientes que piden el mismo horario), hace "
              "<code>COMMIT</code> al terminar y <code>ROLLBACK</code> ante cualquier excepción.</p>" +
              codigo("schedflow/db/database.py", "def tx(self)", 20) + codigo("schedflow/services/booking.py", "with self.db.tx():", 4) +
              "<p><b>Evidencia en la consola:</b> dentro de la transacción el cliente de prueba existe; tras ROLLBACK, no.</p>" +
              tabla(busca("transacciones", "dentro_de_la_transaccion")) + tabla(busca("transacciones", "despues_del_rollback")))
cuerpo.append(h(3, "6.3", "Vistas y consultas con funciones"))
cuerpo.append("<p><b>Finalidad:</b> guardar consultas complejas con nombre y calcular información con funciones de "
              "agregado, de fecha y de texto. <b>Aportación:</b> las pantallas del panel leen directamente de las vistas "
              "(<code>v_clientes_resumen</code>, <code>v_resumen_servicios</code>, <code>v_agenda</code>), así la lógica de "
              "unión y cálculo está en un solo lugar. Funciones usadas: COUNT, SUM, AVG, MIN, ROUND, COALESCE, CASE, "
              "strftime, julianday, upper, substr, instr.</p>" +
              codigo("schedflow/db/schema.sql", "CREATE VIEW v_resumen_servicios", 15) +
              tabla(busca("vistas", "type = 'view'")) + tabla(busca("vistas", "SELECT * FROM v_resumen_servicios")) +
              tabla(busca("vistas", "GROUP BY atiende")) + tabla(busca("vistas", "upper(nombre)")))
cuerpo.append(h(3, "6.4", "Funciones definidas por el usuario"))
cuerpo.append("<p><b>Finalidad:</b> extender el SQL con funciones propias. SQLite no tiene <code>CREATE FUNCTION</code>: "
              "las funciones se escriben en Python y se registran en cada conexión con <code>create_function</code>. "
              "<b>Aportación:</b> las fechas se guardan en UTC (orden correcto y sin ambigüedad), y "
              "<code>hora_local()</code> / <code>dia_semana()</code> las presentan en la hora de México y en español, "
              "respetando la zona horaria real.</p>" +
              codigo("schedflow/db/funciones.py", "def hora_local", 7) + codigo("schedflow/db/funciones.py", "def registrar", 4) +
              tabla(busca("udf", "hora_local")))
cuerpo.append(h(3, "6.5", "Usuarios, roles y privilegios"))
cuerpo.append("<p><b>Finalidad:</b> que cada usuario tenga sólo los permisos necesarios. SQLite no tiene "
              "<code>CREATE USER</code> ni <code>GRANT</code>; los privilegios se controlan por conexión con un "
              "<i>authorizer</i> (<code>set_authorizer</code>): antes de ejecutar cada sentencia, SQLite consulta al "
              "callback por cada acción y éste permite o niega. <b>Aportación:</b> tres roles — <b>admin</b> (todo), "
              "<b>operador</b> (consultar, insertar y actualizar; sin DELETE ni DDL) y <b>lector</b> (sólo SELECT y sólo a "
              "través de las vistas). A nivel de aplicación, las rutas de administración exigen la clave "
              "<code>X-Admin-Key</code> y las sesiones del dueño sólo se aceptan desde la propia computadora.</p>" +
              codigo("schedflow/db/roles.py", "def check(", 30) +
              "".join(tabla(r, rol=x["rol"]) for x in LOG if x["escena"] == "roles" for r in x["resultados"]))
cuerpo.append(h(3, "6.6", "Conectividad desde un lenguaje de programación"))
cuerpo.append("<p><b>Finalidad:</b> que la aplicación lea y escriba en la base. <b>Aportación:</b> la clase "
              "<code>Database</code> (Python, módulo estándar <code>sqlite3</code>) abre la conexión, activa las llaves "
              "foráneas y el modo WAL, registra las funciones, ejecuta el esquema y ofrece métodos con <b>consultas "
              "parametrizadas</b> (marcadores <code>?</code>), que evitan la inyección SQL. Los servicios y la API FastAPI "
              "la usan; las interfaces web llaman a la API.</p>" +
              codigo("schedflow/db/database.py", "class Database:", 22) + codigo("schedflow/api.py", '@api.post("/api/admin/clientes"', 3) +
              tabla(busca("conectividad", "PRAGMA")))
cuerpo.append(h(3, "6.7", "Pruebas automatizadas"))
cuerpo.append("<p>Además de la demostración, <code>tests/test_bd.py</code> comprueba con <code>pytest</code> los disparadores, "
              "vistas, UDF, roles, transacciones, CHECK, llaves foráneas, el CRUD del panel y de la API y que la consola SQL rechace peticiones de otros sitios "
              "(<b>12 pruebas, todas aprobadas</b>).</p>")

# ---- 7. Video
cuerpo.append(h(2, "7", "Video demostrativo"))
linea = json.loads((AQUI / "linea.json").read_text(encoding="utf-8")) if (AQUI / "linea.json").exists() else []
guion = {g["id"]: g["titulo"] for g in json.loads((AQUI / "guion.json").read_text(encoding="utf-8"))} if (AQUI / "guion.json").exists() else {}
filas = "".join(f"<tr><td>{int(x['inicio'] // 60)}:{int(x['inicio'] % 60):02d}</td><td>{e(guion.get(x['id'], x['id']))}</td></tr>" for x in linea)
cuerpo.append("<p>El archivo <code>SchedFlow_BD_evidencia.mp4</code> muestra la ejecución real de todas las operaciones de "
              "este reporte, con la interfaz a la izquierda y la consola SQL independiente a la derecha, narrado. "
              "Contenido por minuto:</p><table class='doc'><tr><th>Minuto</th><th>Contenido</th></tr>" + filas + "</table>")

# ---- 8. Conclusiones
cuerpo.append(h(2, "8", "Conclusiones individuales"))
CONC = {
    "Alvarado Rivera José de Jesús": "Diseñar primero el modelo entidad-relación nos obligó a decidir qué es una cita antes de escribir código: un cliente, un servicio, un recurso y un horario. Esa decisión se nota en todo el proyecto, porque cuando la tabla central está bien relacionada las consultas salen solas con JOIN y las vistas. Aprendí que un buen diagrama ahorra mucho trabajo después.",
    "Ortiz Vergara Leonardo": "Lo que más me sirvió fue ver que las restricciones de integridad no son un detalle: UNIQUE, CHECK y las llaves foráneas detuvieron datos inválidos aun cuando intentamos meterlos directo desde la consola. Mover las reglas a la base, en lugar de confiar sólo en la interfaz, hace que el sistema sea confiable aunque se agreguen otras formas de capturar datos.",
    "Pérez Serrano Jhosue Andree": "Los disparadores fueron el tema que más aplicamos. El de traslape de citas resuelve un problema real del negocio, y el de historial nos dio auditoría sin escribir una línea extra en la aplicación. Entendí la diferencia entre BEFORE (para validar y abortar) y AFTER (para registrar consecuencias), y que la base puede encargarse de reglas que antes pensaba que eran sólo de programación.",
    "Ramírez Ramírez Haziel": "Integrar la base con Python me mostró la importancia de las transacciones: agendar implica crear al cliente y su cita, y si una parte falla no debe quedar la otra a medias. Con BEGIN IMMEDIATE, COMMIT y ROLLBACK en un solo método evitamos datos inconsistentes y choques entre dos clientes que piden el mismo horario. También confirmé que las consultas parametrizadas son la forma correcta de evitar inyección SQL.",
    "Rodríguez García Axel": "Las vistas y las consultas con funciones hicieron que las pantallas fueran simples: el panel sólo lee v_resumen_servicios o v_agenda y la base calcula totales, cancelaciones e ingresos con COUNT, SUM y COALESCE. Además, guardar las fechas en UTC y convertirlas con una función definida por nosotros me enseñó que el diseño de los datos debe pensar en cómo se van a presentar.",
    "Rojas Ramírez Juan Pablo": "Comprobar cada operación con una consola independiente, antes y después, me dejó claro que una interfaz que «se ve bien» no prueba nada si no se verifica el dato guardado. También aprendí que aunque SQLite no tiene GRANT, el control de privilegios se puede implementar con su autorizador, y que cada motor resuelve los mismos conceptos del curso de forma distinta.",
}
cuerpo.append("".join(f'<div class="conc"><h4>{e(n)}</h4><p>{e(c)}</p></div>' for n, c in CONC.items()))

cuerpo.append(h(2, "9", "Referencias"))
cuerpo.append("""<ul class="ref"><li>SQLite. <i>SQL As Understood By SQLite</i> (CREATE TABLE, CREATE TRIGGER, CREATE VIEW). https://www.sqlite.org/lang.html</li>
<li>SQLite. <i>SQLite Foreign Key Support</i>. https://www.sqlite.org/foreignkeys.html</li>
<li>SQLite. <i>Compile-Time Authorization Callbacks</i> (sqlite3_set_authorizer). https://www.sqlite.org/c3ref/set_authorizer.html</li>
<li>Python Software Foundation. <i>sqlite3 — DB-API 2.0 interface for SQLite databases</i>. https://docs.python.org/3/library/sqlite3.html</li>
<li>Elmasri, R. y Navathe, S. (2016). <i>Fundamentals of Database Systems</i> (7.ª ed.). Pearson.</li></ul>""")

indice = "<section class='indice'><h2>Índice</h2><table>" + "".join(
    f"<tr class='{'n2' if '.' not in num else 'n3'}'><td><a href='#s{num.replace('.', '_')}'>{num}. {e(t)}</a></td><td class='pg'>{PAGS.get(num, '')}</td></tr>"
    for num, t in SECCIONES) + "</table></section>"

CSS = """
@page { size: Letter; margin: 2cm 2cm 2cm 2cm;}
body { font: 10.5pt/1.5 "Segoe UI", Calibri, sans-serif; color:#1f2937; }
h2 { font-size:17pt; color:#0f766e; border-bottom:2px solid #0f766e; padding-bottom:3px; margin:0 0 10px; break-before:page; }
h3 { font-size:13pt; color:#134e4a; margin:18px 0 6px; break-after:avoid; }
h4 { font-size:11pt; margin:6px 0; color:#0f172a; }
p { margin:5px 0 8px; text-align:justify; }
code { font-family:Consolas,monospace; font-size:9pt; background:#f1f5f9; padding:0 3px; border-radius:3px; }
.portada { height:23cm; display:flex; flex-direction:column; justify-content:center; text-align:center; gap:14px; break-after:page; }
.portada .inst { font-size:15pt; font-weight:600; color:#0f766e; } .portada .mat { font-size:13pt; letter-spacing:.08em; text-transform:uppercase; color:#475569; }
.portada h1 { font-size:22pt; margin:30px 0 4px; color:#0f172a; } .portada h2 { font-size:14pt; border:0; color:#134e4a; font-weight:500; break-before:auto; }
.portada .eqp { margin-top:40px; font-size:12pt; line-height:1.7; } .portada .datos { margin-top:40px; font-size:11pt; color:#475569; line-height:1.8; }
.indice h2 { break-before:page; } .indice table { width:100%; border-collapse:collapse; font-size:11pt; }
.indice td { padding:3px 0; border-bottom:1px dotted #cbd5e1; } .indice a { color:#1f2937; text-decoration:none; }
.indice tr.n3 td:first-child { padding-left:22px; font-size:10pt; } .indice .pg { text-align:right; width:40px; }
table.doc { width:100%; border-collapse:collapse; font-size:9pt; margin:6px 0 10px; break-inside:auto; }
table.doc th { background:#0f766e; color:#fff; text-align:left; padding:4px 6px; } table.doc td { border-bottom:1px solid #e2e8f0; padding:3px 6px; vertical-align:top; }
table.doc td.c { text-align:center; }
pre.cod { font:8pt/1.35 Consolas,monospace; background:#0d1117; color:#e6edf3; padding:8px 10px; border-radius:6px; white-space:pre-wrap; margin:2px 0 10px; break-inside:avoid; }
.codtit { font:8.5pt Consolas,monospace; color:#475569; margin-top:6px; }
.sqlq { font:8.5pt Consolas,monospace; color:#065f46; background:#ecfdf5; padding:3px 6px; border-left:3px solid #10b981; margin-top:6px; white-space:pre-wrap; }
.sqlerr { font:8.5pt Consolas,monospace; color:#b42318; background:#fef3f2; padding:3px 6px; border-left:3px solid #f04438; }
.sqlok { font:8.5pt Consolas,monospace; color:#475569; padding:2px 6px; }
table.res { border-collapse:collapse; font:7.8pt Consolas,monospace; margin:3px 0 0; break-inside:avoid; }
table.res th { background:#1e293b; color:#93c5fd; padding:2px 5px; text-align:left; } table.res td { border:1px solid #cbd5e1; padding:1px 5px; }
table.res td.nul { color:#94a3b8; font-style:italic; } table.res td.pre { white-space:pre; }
.nfil { font:7.5pt Consolas,monospace; color:#64748b; margin-bottom:4px; }
figure { margin:6px 0 10px; text-align:center; break-inside:avoid; } figure img { border:1px solid #cbd5e1; border-radius:4px; }
figcaption { font-size:8.5pt; color:#475569; margin-top:3px; }
figure.er img { width:100%; border:0; }
.dos { display:flex; gap:10px; } .dos figure { flex:1; } .dos figure img { width:100%!important; }
.ev { border:1px solid #cbd5e1; border-radius:8px; padding:8px 12px; margin:8px 0 14px; }
.paso { margin:6px 0 10px; } .et { display:inline-block; font-size:8.5pt; font-weight:700; padding:1px 8px; border-radius:99px; color:#fff; margin-bottom:3px; }
.et.a { background:#64748b; } .et.o { background:#0f766e; } .et.d { background:#b45309; } .et.x { background:#1d4ed8; }
.ev figure img { width:82%!important; } .dos figure img { width:100%!important; }
.conc { margin:8px 0 12px; break-inside:avoid; } .conc h4 { color:#0f766e; }
.ref li { margin-bottom:4px; font-size:9.5pt; }
"""
doc = f"<!doctype html><html lang='es'><head><meta charset='utf-8'><title>Reporte de evidencias · Base de datos SchedFlow</title><style>{CSS}</style></head><body>{''.join(S)}{indice}{''.join(cuerpo)}</body></html>"
(AQUI / "reporte.html").write_text(doc, encoding="utf-8")
(AQUI / "secciones.json").write_text(json.dumps(SECCIONES, ensure_ascii=False), encoding="utf-8")
print("reporte.html", len(doc) // 1024, "KB")
