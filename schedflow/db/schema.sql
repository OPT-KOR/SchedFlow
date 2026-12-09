PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS perfil_negocio (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  nombre TEXT NOT NULL,
  zona_horaria TEXT NOT NULL DEFAULT 'America/Mexico_City',
  slot_min INTEGER NOT NULL DEFAULT 15,
  anticipacion_min INTEGER NOT NULL DEFAULT 60,
  max_dias INTEGER NOT NULL DEFAULT 60,
  datos_cliente TEXT NOT NULL DEFAULT '["nombre","correo"]',
  urgentes_json TEXT NOT NULL DEFAULT '[]',
  correo_negocio TEXT,
  info_json TEXT NOT NULL DEFAULT '{}'      -- dirección, teléfono, pagos… (respuestas informativas)
);

CREATE TABLE IF NOT EXISTS servicios (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  nombre TEXT NOT NULL UNIQUE,
  duracion_min INTEGER NOT NULL CHECK (duracion_min > 0),
  precio REAL,
  activo INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS servicio_alias (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  servicio_id INTEGER NOT NULL REFERENCES servicios(id) ON DELETE CASCADE,
  alias TEXT NOT NULL,
  UNIQUE (alias)
);

CREATE TABLE IF NOT EXISTS recursos (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  nombre TEXT NOT NULL UNIQUE,
  calendar_id TEXT,
  activo INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS recurso_servicio (
  recurso_id INTEGER NOT NULL REFERENCES recursos(id) ON DELETE CASCADE,
  servicio_id INTEGER NOT NULL REFERENCES servicios(id) ON DELETE CASCADE,
  PRIMARY KEY (recurso_id, servicio_id)
);

CREATE TABLE IF NOT EXISTS reglas_disponibilidad (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  recurso_id INTEGER NOT NULL REFERENCES recursos(id) ON DELETE CASCADE,
  dia_semana INTEGER NOT NULL CHECK (dia_semana BETWEEN 0 AND 6),
  inicio TEXT NOT NULL CHECK (inicio GLOB '[0-2][0-9]:[0-5][0-9]'),
  fin TEXT NOT NULL CHECK (fin GLOB '[0-2][0-9]:[0-5][0-9]'),
  CHECK (fin > inicio)
);

CREATE TABLE IF NOT EXISTS excepciones_disponibilidad (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  recurso_id INTEGER NOT NULL REFERENCES recursos(id) ON DELETE CASCADE,
  fecha TEXT NOT NULL,
  inicio TEXT,
  fin TEXT,
  motivo TEXT
);

CREATE TABLE IF NOT EXISTS clientes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  nombre TEXT NOT NULL,
  correo TEXT UNIQUE,
  telefono TEXT UNIQUE,
  creado_en TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

CREATE TABLE IF NOT EXISTS citas_recurrentes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  cliente_id INTEGER NOT NULL REFERENCES clientes(id),
  servicio_id INTEGER NOT NULL REFERENCES servicios(id),
  regla_json TEXT NOT NULL,
  creado_en TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

CREATE TABLE IF NOT EXISTS citas (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  cliente_id INTEGER NOT NULL REFERENCES clientes(id),
  servicio_id INTEGER NOT NULL REFERENCES servicios(id),
  recurso_id INTEGER NOT NULL REFERENCES recursos(id),
  inicio_utc TEXT NOT NULL,
  fin_utc TEXT NOT NULL,
  estado TEXT NOT NULL DEFAULT 'agendada'
    CHECK (estado IN ('agendada','cancelada','completada','no_asistio')),
  notas TEXT,
  calendar_event_id TEXT,
  sync_estado TEXT NOT NULL DEFAULT 'sin_calendario'
    CHECK (sync_estado IN ('ok','pendiente_crear','pendiente_actualizar','pendiente_borrar','sin_calendario')),
  recordatorio_enviado INTEGER NOT NULL DEFAULT 0,
  serie_id INTEGER REFERENCES citas_recurrentes(id),
  creado_en TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
  actualizado_en TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
  CHECK (fin_utc > inicio_utc)
);
CREATE INDEX IF NOT EXISTS ix_citas_recurso_inicio ON citas(recurso_id, inicio_utc);
CREATE INDEX IF NOT EXISTS ix_citas_cliente ON citas(cliente_id, estado);

CREATE TRIGGER IF NOT EXISTS trg_cita_no_traslape_ins
BEFORE INSERT ON citas
WHEN NEW.estado = 'agendada'
BEGIN
  SELECT RAISE(ABORT, 'cita_traslapada')
  WHERE EXISTS (SELECT 1 FROM citas c WHERE c.recurso_id = NEW.recurso_id AND c.estado = 'agendada'
                AND c.inicio_utc < NEW.fin_utc AND c.fin_utc > NEW.inicio_utc);
END;

CREATE TRIGGER IF NOT EXISTS trg_cita_no_traslape_upd
BEFORE UPDATE OF inicio_utc, fin_utc, estado, recurso_id ON citas
WHEN NEW.estado = 'agendada'
BEGIN
  SELECT RAISE(ABORT, 'cita_traslapada')
  WHERE EXISTS (SELECT 1 FROM citas c WHERE c.id <> NEW.id AND c.recurso_id = NEW.recurso_id
                AND c.estado = 'agendada' AND c.inicio_utc < NEW.fin_utc AND c.fin_utc > NEW.inicio_utc);
END;

CREATE TABLE IF NOT EXISTS lista_espera (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  cliente_id INTEGER NOT NULL REFERENCES clientes(id),
  servicio_id INTEGER NOT NULL REFERENCES servicios(id),
  fecha TEXT NOT NULL,
  notificado INTEGER NOT NULL DEFAULT 0,
  creado_en TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

CREATE TABLE IF NOT EXISTS conversaciones (
  sesion TEXT PRIMARY KEY,
  flujo TEXT,
  estado_fsm TEXT NOT NULL DEFAULT 'INICIO',
  slots_json TEXT NOT NULL DEFAULT '{}',
  accion_pendiente_json TEXT,
  actualizado_en TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

CREATE TABLE IF NOT EXISTS bitacora_transiciones (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  sesion TEXT NOT NULL, flujo TEXT NOT NULL, origen TEXT NOT NULL, evento TEXT NOT NULL,
  destino TEXT NOT NULL, valida INTEGER NOT NULL DEFAULT 1,
  ts TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

CREATE TABLE IF NOT EXISTS validaciones (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  sesion TEXT NOT NULL, campo TEXT NOT NULL, valor TEXT, ok INTEGER NOT NULL, error TEXT,
  ts TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

CREATE TABLE IF NOT EXISTS auditoria_herramientas (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  sesion TEXT NOT NULL, herramienta TEXT NOT NULL, args_json TEXT NOT NULL,
  permitido INTEGER NOT NULL, razon TEXT, resultado_json TEXT,
  ts TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

CREATE TABLE IF NOT EXISTS tareas (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  titulo TEXT NOT NULL,
  estado TEXT NOT NULL DEFAULT 'TODO' CHECK (estado IN ('TODO','IN_PROGRESS','REVIEW','DONE')),
  vence TEXT,
  notion_page_id TEXT,
  sync_estado TEXT NOT NULL DEFAULT 'sin_notion'
    CHECK (sync_estado IN ('ok','pendiente','sin_notion')),
  creado_en TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

CREATE TABLE IF NOT EXISTS outbox (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  tipo TEXT NOT NULL DEFAULT 'correo',
  destino TEXT NOT NULL, asunto TEXT NOT NULL, cuerpo TEXT NOT NULL,
  estado TEXT NOT NULL DEFAULT 'pendiente' CHECK (estado IN ('pendiente','enviado','error')),
  error TEXT,
  creado_en TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
  enviado_en TEXT
);

CREATE TABLE IF NOT EXISTS eventos_locales (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  recurso_id INTEGER NOT NULL REFERENCES recursos(id) ON DELETE CASCADE,
  inicio_utc TEXT NOT NULL, fin_utc TEXT NOT NULL, titulo TEXT
);

-- =====================================================================================================
-- Integridad y auditoría a nivel de base de datos (Taller de Base de Datos)
-- =====================================================================================================

-- Historial de cada cita: lo llenan los disparadores, no el código de la aplicación.
CREATE TABLE IF NOT EXISTS historial_citas (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  cita_id INTEGER NOT NULL REFERENCES citas(id) ON DELETE CASCADE,
  accion TEXT NOT NULL CHECK (accion IN ('creada','reprogramada','cancelada','cambio_estado')),
  estado_anterior TEXT,
  estado_nuevo TEXT NOT NULL,
  inicio_anterior TEXT,
  inicio_nuevo TEXT NOT NULL,
  ts TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE INDEX IF NOT EXISTS ix_historial_cita ON historial_citas(cita_id);

CREATE TRIGGER IF NOT EXISTS trg_cita_historial_ins
AFTER INSERT ON citas
BEGIN
  INSERT INTO historial_citas (cita_id, accion, estado_nuevo, inicio_nuevo)
  VALUES (NEW.id, 'creada', NEW.estado, NEW.inicio_utc);
END;

CREATE TRIGGER IF NOT EXISTS trg_cita_historial_upd
AFTER UPDATE OF inicio_utc, estado ON citas
WHEN OLD.inicio_utc <> NEW.inicio_utc OR OLD.estado <> NEW.estado
BEGIN
  INSERT INTO historial_citas (cita_id, accion, estado_anterior, estado_nuevo, inicio_anterior, inicio_nuevo)
  VALUES (NEW.id,
          CASE WHEN NEW.estado = 'cancelada' AND OLD.estado <> 'cancelada' THEN 'cancelada'
               WHEN OLD.inicio_utc <> NEW.inicio_utc THEN 'reprogramada'
               ELSE 'cambio_estado' END,
          OLD.estado, NEW.estado, OLD.inicio_utc, NEW.inicio_utc);
END;

-- Correo con forma mínima válida (algo@algo.algo) aunque el dato entre por otra vía que no sea la aplicación.
CREATE TRIGGER IF NOT EXISTS trg_cliente_correo_ins
BEFORE INSERT ON clientes
WHEN NEW.correo IS NOT NULL AND NEW.correo NOT LIKE '%_@_%._%'
BEGIN
  SELECT RAISE(ABORT, 'correo_invalido');
END;

CREATE TRIGGER IF NOT EXISTS trg_cliente_correo_upd
BEFORE UPDATE OF correo ON clientes
WHEN NEW.correo IS NOT NULL AND NEW.correo NOT LIKE '%_@_%._%'
BEGIN
  SELECT RAISE(ABORT, 'correo_invalido');
END;

-- Un servicio no se puede desactivar mientras tenga citas futuras agendadas.
CREATE TRIGGER IF NOT EXISTS trg_servicio_desactivar
BEFORE UPDATE OF activo ON servicios
WHEN NEW.activo = 0 AND OLD.activo = 1
BEGIN
  SELECT RAISE(ABORT, 'servicio_con_citas_futuras')
  WHERE EXISTS (SELECT 1 FROM citas c WHERE c.servicio_id = NEW.id AND c.estado = 'agendada'
                AND c.inicio_utc > strftime('%Y-%m-%dT%H:%M:%SZ','now'));
END;

-- Una tarea siempre tiene título con contenido.
CREATE TRIGGER IF NOT EXISTS trg_tarea_titulo_ins
BEFORE INSERT ON tareas
WHEN trim(NEW.titulo) = ''
BEGIN
  SELECT RAISE(ABORT, 'titulo_vacio');
END;

CREATE TRIGGER IF NOT EXISTS trg_tarea_titulo_upd
BEFORE UPDATE OF titulo ON tareas
WHEN trim(NEW.titulo) = ''
BEGIN
  SELECT RAISE(ABORT, 'titulo_vacio');
END;

-- =====================================================================================================
-- Vistas (se recrean en cada arranque para que una BD vieja tome la definición nueva)
-- Zona horaria del negocio: America/Mexico_City = UTC-6 todo el año (sin horario de verano desde 2022).
-- =====================================================================================================

DROP VIEW IF EXISTS v_agenda;
CREATE VIEW v_agenda AS
SELECT c.id                                              AS cita_id,
       strftime('%Y-%m-%d', c.inicio_utc, '-6 hours')    AS fecha,
       strftime('%H:%M',    c.inicio_utc, '-6 hours')    AS hora,
       CAST(round((julianday(c.fin_utc) - julianday(c.inicio_utc)) * 1440) AS INTEGER) AS minutos,
       s.nombre                                          AS servicio,
       r.nombre                                          AS atiende,
       cl.nombre                                         AS cliente,
       COALESCE(cl.correo, cl.telefono, '—')             AS contacto,
       c.estado
FROM citas c
JOIN servicios s  ON s.id  = c.servicio_id
JOIN recursos r   ON r.id  = c.recurso_id
JOIN clientes cl  ON cl.id = c.cliente_id;

DROP VIEW IF EXISTS v_resumen_servicios;
CREATE VIEW v_resumen_servicios AS
SELECT s.id                                                          AS servicio_id,
       s.nombre                                                      AS servicio,
       s.duracion_min,
       s.precio,
       COUNT(c.id)                                                   AS total_citas,
       SUM(CASE WHEN c.estado = 'agendada'  THEN 1 ELSE 0 END)       AS agendadas,
       SUM(CASE WHEN c.estado = 'cancelada' THEN 1 ELSE 0 END)       AS canceladas,
       ROUND(COALESCE(SUM(CASE WHEN c.estado IN ('agendada','completada') THEN s.precio END), 0), 2)
                                                                     AS ingreso_estimado
FROM servicios s
LEFT JOIN citas c ON c.servicio_id = s.id
GROUP BY s.id;

DROP VIEW IF EXISTS v_clientes_resumen;
CREATE VIEW v_clientes_resumen AS
SELECT cl.id                                                         AS cliente_id,
       cl.nombre,
       cl.correo,
       cl.telefono,
       COUNT(c.id)                                                   AS total_citas,
       SUM(CASE WHEN c.estado = 'agendada' THEN 1 ELSE 0 END)        AS agendadas,
       MIN(CASE WHEN c.estado = 'agendada' AND c.inicio_utc > strftime('%Y-%m-%dT%H:%M:%SZ','now')
                THEN strftime('%Y-%m-%d %H:%M', c.inicio_utc, '-6 hours') END) AS proxima_cita,
       cl.creado_en
FROM clientes cl
LEFT JOIN citas c ON c.cliente_id = cl.id
GROUP BY cl.id;

DROP VIEW IF EXISTS v_tareas_pendientes;
CREATE VIEW v_tareas_pendientes AS
SELECT id, titulo, estado, vence,
       CASE WHEN vence IS NULL THEN NULL
            ELSE CAST(julianday(vence) - julianday(date('now', '-6 hours')) AS INTEGER) END AS dias_restantes
FROM tareas
WHERE estado <> 'DONE';
