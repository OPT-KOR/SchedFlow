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
