# SchedFlow — Contexto técnico y guía de construcción

**Equipo 1: BTS · ITESI · Proyecto integrador** (Fundamentos de Ingeniería de Software · Lenguajes Autómatas 1 · Bases de Datos)
Versión del código: 0.1.0 · Python ≥ 3.10 · Probado con Python 3.13

---

## 1. Qué es y la idea rectora

SchedFlow es un agente conversacional que **agenda, reprograma, cancela y consulta citas** (y guarda tareas) para cualquier negocio o persona con agenda cargada. Se configura con un JSON (servicios, recursos, horarios), no con código.

**Principio de diseño — «el LLM propone, el autómata dispone»:**

* El modelo local (Qwen) **solo clasifica y extrae**. Nunca redacta lo que se le dice al usuario, nunca llama herramientas libremente.
* Lo que decide es determinista y verificable: AFD (intención), regex (formatos), transductor (fechas/horas), PDA (JSON del modelo), **FSM** (flujo), **autómata de política** (escrituras) y **árbitro** (AFD ↔ LLM).
* Una escritura (crear/reprogramar/cancelar) solo se ejecuta si la FSM llegó a `CONFIRMACION`, el usuario dijo «sí» (lo reconoce el AFD, nunca el LLM) y la política autorizó **exactamente esos argumentos** (hash, un solo uso).

Resultado: aunque el modelo alucine o reciba un prompt inyectado, el peor caso es una intención mal clasificada que el usuario ve y rechaza; no puede tocar la BD ni el calendario por sí mismo.

---

## 2. Qué quedó construido y con qué nivel de verificación

| Pieza | Estado | Cómo se verificó |
|---|---|---|
| Autómatas (lexer, AFN→AFD, intención, recurrencia, transductor, PDA+JSON, FSM, política, árbitro, comandos) | ✅ Probado | 85 pruebas unitarias |
| Agente (flujos completos, confirmación, cambios a mitad de flujo, alternativas, lista de espera, recurrentes) | ✅ Probado | Conversaciones completas con BD en memoria y reloj fijo |
| BD SQLite (esquema, triggers anti‑traslape, transacciones) | ✅ Probado | Incluye prueba con 8 hilos reservando el mismo horario → gana 1 |
| Disponibilidad, reprogramación, cancelación, lote, recordatorios, sincronización diferida | ✅ Probado | Pruebas de servicio |
| API FastAPI + chat web + panel admin | ✅ Probado | `TestClient` **y** servidor real con `curl` |
| Servidor MCP (stdio) | ✅ Probado | Handshake `initialize` + `tools/list` + `tools/call` reales por stdio (SDK 2.2.0) |
| CLI | ✅ Probado | Pruebas + ejecución real |
| Detector de fin de frase (VAD) y normalizador de dictado | ✅ Probado | Pruebas unitarias |
| **Google Calendar** (código real) | 🟡 Solo con *mock* | El servicio de Google se simula con la forma exacta de `googleapiclient`. **El flujo OAuth y la red no se probaron aquí** |
| **Notion** (REST) | 🟡 Solo con *mock* | HTTP inyectado. Falta probar contra tu workspace |
| **LLM local** (Ollama / transformers) | 🔴 No probado | Sin red ni pesos aquí. La lógica de arbitraje sí se probó con un backend falso |
| **Voz real** (faster‑whisper, micrófono, pyttsx3/Piper) | 🔴 No probado | Sin audio aquí |
| Envío SMTP real | 🟡 Solo fallo simulado | Se probó que un fallo SMTP no rompe la cita |

**Total: 160 pruebas, todas pasan** (`python -m pytest`, ~2 s). ~5.3 mil líneas (código, web, SQL y config) y ~1.1 mil de pruebas.

---

## 3. Arquitectura

```mermaid
flowchart LR
  U[Usuario: texto / voz] --> CH[Chat web · CLI · MCP chat]
  CH --> AG[Agent.handle]
  subgraph FILTRO[Filtro de Lenguajes Autómatas]
    N[normalizar] --> LX[lexer regex] --> AFD[AFD intención<br/>AFN→AFD]
    LX --> TR[transductor<br/>fecha/hora → ISO]
    LX --> RC[AFD recurrencia]
    LX --> RX[regex de formato]
    AFD --> ARB[Árbitro]
    LLM[LLM local<br/>Qwen] -.propone.-> PDA[PDA + parser JSON<br/>+ esquema regex] -.-> ARB
    ARB --> FSM[FSM del flujo]
    FSM --> POL[Autómata de política<br/>BLOQUEADO⇄AUTORIZADO]
  end
  AG --> N
  POL --> TL[ToolRunner + auditoría]
  TL --> DB[(SQLite)]
  TL --> GC[Google Calendar]
  TL --> NO[Notion]
  TL --> ML[Correo / outbox]
  FSM --> RP[Plantillas de respuesta] --> U
```

**Pipeline por mensaje** (`schedflow/agent.py`):

1. Longitud/vacío → 2. ¿comando `/...`? (CFG) → 3. normalizar + lexer → 4. AFD de intención, transductor de fecha/hora, recurrencia, formatos, catálogo de servicios → 5. (opcional) LLM → árbitro → 6. FSM del flujo (llenado de huecos, validación, comprobación de disponibilidad) → 7. resumen y confirmación → 8. política → herramienta → auditoría → 9. respuesta por plantilla.

### Estructura del repositorio

```
schedflow/
├── config/                 negocio.ejemplo.json · consultorio.ejemplo.json
├── schedflow/
│   ├── automata/           text · formats · nfa_dfa · vocab · lexer · intent · recurrence ·
│   │                       transducer · pda · fsm · policy · arbiter · commands
│   ├── db/                 schema.sql · database.py
│   ├── services/           catalog · availability · booking · tasks · clock
│   ├── integrations/       calendar (Local/Google) · notion · mail
│   ├── llm/                backends (Ollama/Transformers/Fake) · extractor
│   ├── voice/              stt (Whisper + VAD) · tts (pyttsx3/Piper) · loop
│   ├── tools/registry.py   ToolRunner (política + validación + auditoría)
│   ├── agent.py            orquestador         replies.py   plantillas
│   ├── api.py · mcp_server.py · cli.py · analysis.py · bootstrap.py · seed.py
│   └── eval/               dataset (CFG) · holdout (frases a mano)
├── web/                    index.html (chat + 🎤) · admin.html
└── tests/                  4 archivos, 160 pruebas
```

---

## 4. Modelo local

### 4.1 Rol y modos (`SCHEDFLOW_LLM_MODE`)

| Modo | Qué hace el LLM | Cuándo usarlo |
|---|---|---|
| `off` | Nada. Solo autómatas | Pruebas, demo sin GPU, línea base |
| `assist` | Se consulta **solo** si el AFD no reconoce el mensaje o es ambiguo | **Recomendado**: rápido y barato |
| `always` | Clasifica cada mensaje y además intenta rescatar campos (servicio, fecha, hora, nombre) que los autómatas no hallaron | Para medir/comparar o usar un modelo mejor |

Lo que el LLM devuelve **siempre** pasa por: PDA (balanceo y extracción del primer `{...}`) → parser recursivo descendente → validación por regex/enum → verificación cruzada (el servicio debe existir en el catálogo; un nombre debe aparecer literalmente en lo que escribió el usuario; una fecha no puede estar en el pasado). Si algo falla se descarta y se sigue solo con autómatas.

### 4.2 Confianza real, no autodeclarada

`LLMBackend.choose()` pide una letra (A…J = intenciones) y toma **las probabilidades del siguiente token** (logits en Transformers; `logprobs` en Ollama si tu versión los devuelve). Esa probabilidad es la confianza que consume el árbitro (`ALTA ≥ 0.8`, `MEDIA ≥ 0.5`, `BAJA`). Si el backend no da logprobs, se usa el campo `confianza` del JSON (menos fiable).

### 4.3 Qué modelo elegir (guía, no benchmark)

| Hardware | Sugerencia | Cómo |
|---|---|---|
| CPU o ≤ 4 GB VRAM | Qwen2.5‑1.5B‑Instruct (o Qwen3‑1.7B) cuantizado a 4 bits | `ollama pull qwen2.5:1.5b` |
| 6–8 GB VRAM | Qwen2.5‑3B/7B cuantizado | `ollama pull qwen2.5:3b` |
| Sin Ollama | `transformers` | `SCHEDFLOW_LLM=transformers`, `HF_MODEL=Qwen/Qwen2.5-1.5B-Instruct`, `HF_4BIT=1` (requiere `bitsandbytes`/GPU NVIDIA) |

Con `think:false` (ya incluido) los modelos con modo de razonamiento no gastan tokens pensando. **Verifica en tu equipo** latencia y memoria: no se midieron aquí.

### 4.4 Entrenar / afinar con datos propios

`python -m schedflow.cli evaluar --export datos.jsonl` genera frases etiquetadas desde la gramática (`eval/dataset.py`) en formato *chat* (system/user/assistant con el mismo JSON del extractor), listo para un LoRA con TRL/Unsloth. **Mezcla frases reales** (las que escriban tus compañeros probando) o el modelo aprenderá solo la gramática sintética.

### 4.5 ¿Y un modelo tipo Jev?

Se dejó la interfaz `LLMBackend` para enchufar cualquier motor local (réplicas locales incluidas). Un modelo hospedado se descartó por el requisito de operar local (RNF‑10). Para comparar con honestidad: ejecuta `evaluar --holdout` con cada backend y mira la misma tabla (§12).

---

## 5. Los autómatas (catálogo)

| # | Autómata | Archivo | Definición / idea | Qué garantiza |
|---|---|---|---|---|
| 1 | **Lexer** | `lexer.py` | Especificación de tokens por regex (EMAIL, FECHA_ISO, HORA_COLON, TEL, …); gana la primera coincidencia | Texto → tokens tipados |
| 2 | **AFN con ε → AFD** | `nfa_dfa.py` | Construcción de subconjuntos *perezosa*; salida tipo Moore (etiquetas) | Un solo recorrido detecta todas las intenciones/palabras clave |
| 3 | **Clasificador de intención** | `intent.py` | `Σ*␣palabra␣Σ*` por patrón + tabla de prioridad | Intención determinista y explicable |
| 4 | **AFD de recurrencias** | `recurrence.py` | Alfabeto = clases de token; tabla explícita `(estado, clase)→estado` | «todos los martes», «cada dos semanas», «por 4 semanas» |
| 5 | **Transductor de estados finitos** | `transducer.py` | Máquina de Mealy: consume 1–5 tokens, emite fecha/hora ISO + traza | «mañana a las 5», «el viernes de la próxima semana», «6 menos cuarto de la tarde» |
| 6 | **Autómata de pila (PDA)** | `pda.py` | Pila de cierres esperados; reconoce balanceo `{} [] ""` | Extrae JSON válido de texto con ruido; detecta truncado |
| 7 | **Parser descendente recursivo (CFG)** | `pda.py` | Gramática JSON; profundidad máx. 20 | Rechaza JSON malformado y bombas de anidación |
| 8 | **Regex de formato** | `formats.py` | correo, teléfono MX (10 díg.), nombre, fecha, hora, título | Ningún dato inválido llega a la BD |
| 9 | **FSM por flujo** | `fsm.py` | Tabla `(estado, evento)→estado` generada desde `FlowSpec`; `validate()` busca estados inalcanzables/sin salida | Nadie salta de `INICIO` a `EJECUTANDO` |
| 10 | **FSM de tareas** | `fsm.py` | `TODO→IN_PROGRESS→REVIEW→DONE` (+rechazar, reabrir) | Ciclo de vida válido |
| 11 | **Autómata de política** | `policy.py` | `BLOQUEADO⇄AUTORIZADO`, hash(acción+args), un uso | Escritura solo tras confirmación exacta |
| 12 | **Árbitro AFD↔LLM** | `arbiter.py` | Tabla (AFD × LLM × confianza) → ACEPTAR/USAR_AFD/REFORMULAR/NO_ENTENDIDO | El LLM no puede producir «sí/no» ni pasar por encima del usuario |
| 13 | **Gramática de comandos (CFG)** | `commands.py` | `/tarea título @fecha`, `/estado id estado`, `/citas`, `/tareas`, `/reset`, `/ayuda` | Comandos sin ambigüedad |

Ver estados en vivo: `python -m schedflow.cli analizar "quiero cancelar mi cita el viernes a las 5 pm"` (o `GET /api/analizar?texto=...`) devuelve palabras clave, **en qué posición del texto el AFD detecta cada etiqueta y en qué estado**, tokens, fechas/horas y la traza del transductor.

**Nota sobre el tamaño del AFD.** El AFN de intención tiene ≈ 2 300 estados. Como el autómata "recuerda" qué etiquetas ya aparecieron (salida de Moore), enumerar *todo* el AFD es exponencial en el número de etiquetas; por eso se construye **perezosamente** (solo los estados que el texto real visita, ~uno por carácter). `explore(limit)` enumera una porción para el reporte.

### 5.1 Reglas del transductor que conviene conocer

* **am/pm**: sin indicación, 1–7 → pm, 8–11 → am, 12 → mediodía; cuando el autómata tuvo que suponer, marca `inferida=True` y la confirmación lo dice («entendí 5:00 pm; si querías otra, dímela»). «de la mañana/tarde/noche», «am/pm» y «por la tarde» lo desambiguan.
* **«mañana»** es fecha (mañana) salvo que vaya precedida de «la» + («de/por/en») → franja del día.
* **Días de la semana**: «el miércoles» dicho en miércoles = el de la próxima semana; «este miércoles» = hoy.
* **Roles en reprogramar**: «del martes **para** el jueves» → origen/destino por la preposición.
* Rangos («la próxima semana», «fin de semana») solo valen para *consultar disponibilidad*; para agendar se pide un día concreto.

---

## 6. Flujos (FSM) y política

Seis flujos + tarea, todos generados desde `FlowSpec` (campos requeridos, si confirman, si pueden ofrecer alternativas). Los datos de contacto se piden según el perfil (`datos_cliente`: `["nombre","correo"]` o `["nombre","telefono"]`…); el contacto se pide antes que el nombre para reconocer clientes recurrentes.

| Flujo | Campos | Confirma | Herramienta |
|---|---|---|---|
| agendar (y recurrente) | servicio, fecha, hora, contacto, nombre | Sí | `crear_cita` / `crear_cita_recurrente` |
| reprogramar | identificador, cita, fecha, hora | Sí | `reprogramar_cita` |
| cancelar | identificador, cita | Sí | `cancelar_cita` |
| consultar_citas | identificador | No (lectura) | `listar_citas` |
| consultar_disp | servicio, fecha | No (lectura) | `consultar_disponibilidad` / `buscar_horarios` |
| tarea | título | No (bajo riesgo) | `crear_tarea` |
| lista_espera | servicio, fecha, contacto, nombre | No (bajo riesgo) | `agregar_lista_espera` |

FSM de **agendar** (generado por `python -m schedflow.cli automatas`):

```mermaid
stateDiagram-v2
    [*] --> INICIO
    INICIO --> PEDIR_SERVICIO: FALTA_servicio
    PEDIR_SERVICIO --> PEDIR_FECHA: FALTA_fecha
    PEDIR_FECHA --> PEDIR_HORA: FALTA_hora
    PEDIR_HORA --> PEDIR_CORREO: FALTA_correo
    PEDIR_CORREO --> PEDIR_NOMBRE: FALTA_nombre
    PEDIR_NOMBRE --> CONFIRMACION: COMPLETO
    INICIO --> CONFIRMACION: COMPLETO (ruta rápida)
    PEDIR_HORA --> ELEGIR_HORARIO: NO_DISPONIBLE
    CONFIRMACION --> ELEGIR_HORARIO: NO_DISPONIBLE
    ELEGIR_HORARIO --> CONFIRMACION: COMPLETO
    CONFIRMACION --> EJECUTANDO: AFIRMAR
    CONFIRMACION --> FIN_ABORTADO: NEGAR
    EJECUTANDO --> FIN_OK: OK
    EJECUTANDO --> FIN_ERROR: FALLO
    EJECUTANDO --> ELEGIR_HORARIO: NO_DISPONIBLE (carrera)
    note right of INICIO: ABORTAR (/reset) lleva cualquier estado a FIN_ABORTADO
```
(El diagrama completo, con todos los `PEDIR_*` y sus auto‑transiciones, sale del comando `automatas`.)

**Reglas de conversación que ya cubren casos reales** (todas con prueba):

* Si el usuario cambia un dato en `CONFIRMACION` («sí, mejor a las 6») → **se vuelve a pedir confirmación; nunca se ejecuta con un mensaje que trae datos nuevos**.
* Una pregunta en medio del flujo («¿qué horarios hay el sábado?») cambia de flujo, no altera la reserva.
* «cancelar» corto durante un agendado aborta el *proceso*, no una cita existente.
* «sí» no se acepta como nombre; un nombre dado cuando se pedía el correo no se pierde.
* Horario ocupado → hasta 4 alternativas cercanas, se elige con un número, o «lista de espera».
* «urgente» sin fecha → ofrece lo más pronto disponible.
* La sesión recuerda correo/teléfono/nombre: reprogramar y cancelar no los vuelven a pedir.

**Política (`policy.py`)**: lecturas siempre permitidas; escrituras solo si la FSM `authorize(acción, args, razón)` y los args coinciden por hash; la autorización se consume aunque falle; razones: `CONFIRMADO`, `BAJO_RIESGO`, `COMANDO_EXPLICITO`, `ADMIN`.

**Árbitro** (tabla completa en `arbiter.py` y `decision_table()`):

| AFD | LLM | Confianza | Acción |
|---|---|---|---|
| conoce | no disponible / desconocido | — | USAR_AFD |
| conoce | coincide | — | ACEPTAR |
| conoce | difiere | ALTA | REFORMULAR (pregunta al usuario) — o ACEPTAR si el AFD era ambiguo |
| conoce | difiere | MEDIA/BAJA | USAR_AFD |
| no conoce | difiere | ALTA | ACEPTAR |
| no conoce | difiere | MEDIA | REFORMULAR |
| no conoce | cualquier otro caso | — | NO_ENTENDIDO |

---

## 7. Base de datos (SQLite)

```mermaid
erDiagram
  perfil_negocio ||..o{ servicios : "configura"
  servicios ||--o{ servicio_alias : tiene
  recursos }o--o{ servicios : "recurso_servicio"
  recursos ||--o{ reglas_disponibilidad : "horario semanal"
  recursos ||--o{ excepciones_disponibilidad : "cierres"
  recursos ||--o{ eventos_locales : "bloqueos externos"
  clientes ||--o{ citas : agenda
  servicios ||--o{ citas : de
  recursos ||--o{ citas : atiende
  citas_recurrentes ||--o{ citas : serie
  clientes ||--o{ lista_espera : espera
  servicios ||--o{ lista_espera : para
  conversaciones ||--o{ bitacora_transiciones : "sesion"
  conversaciones ||--o{ validaciones : "sesion"
  conversaciones ||--o{ auditoria_herramientas : "sesion"
```
Además: `tareas`, `outbox`.

Decisiones que sustentan el reporte de Bases de Datos:

* **Tiempo en UTC** (`YYYY-MM-DDTHH:MM:SSZ`, longitud fija ⇒ el orden léxico = orden cronológico); conversión a zona del negocio solo en la frontera (`timeutil.py`).
* **Integridad con triggers**: `BEFORE INSERT/UPDATE` rechazan dos citas `agendada` que se traslapen en el mismo recurso (`cita_traslapada`). Es la última línea de defensa si dos sesiones compiten; la prueba de 8 hilos lo demuestra. Citas adyacentes sí se permiten.
* **CHECK** de estados, horas (`GLOB`), `fin > inicio`; claves foráneas activas.
* **Transacciones** `BEGIN IMMEDIATE` (anidables) en operaciones multi‑tabla.
* **Trazabilidad**: `bitacora_transiciones` (cada paso de FSM, válido o no), `validaciones` (cada regex), `auditoria_herramientas` (cada llamada: permitida/bloqueada, args, resultado).
* **Sincronización resiliente**: `citas.sync_estado` (`ok`, `pendiente_crear/actualizar/borrar`, `sin_calendario`) + `sync_pending()`; `outbox` para correos; `tareas.sync_estado` para Notion.
* Consultas parametrizadas en todo el código (sin concatenar entrada del usuario).

---

## 8. Disponibilidad

`free_slots` = reglas semanales del recurso − excepciones − citas en BD − eventos del calendario, respetando duración del servicio, `slot_min`, anticipación mínima y máximo de días. Si el calendario falla se **degrada a solo BD** y se avisa («no pude consultar tu calendario…»). Al reprogramar se ignora la propia cita (y su evento) para poder moverla a un horario que se traslape consigo misma.

---

## 9. Integraciones («las manos» del agente)

### 9.1 Google Calendar — API directa (implementado) vs. MCP

Se eligió **API directa dentro de SchedFlow** porque así *toda* escritura pasa por FSM + política. Con un MCP de Google Calendar de terceros conectado directo al LLM, este podría invocar `create_event` sin confirmación; justo lo que el diseño evita. Si se quiere MCP, úsalo del lado **cliente** hablando con el `chat` de SchedFlow (§9.2).

Pasos (≈10 min, **no probado aquí**):

1. [Google Cloud Console](https://console.cloud.google.com) → crear proyecto → *APIs y servicios* → habilitar **Google Calendar API**.
2. *Pantalla de consentimiento OAuth* → tipo **Externo** → en *Usuarios de prueba* agrega tu cuenta de Google.
3. *Credenciales* → *Crear credenciales* → **ID de cliente de OAuth** → tipo **Aplicación de escritorio** → descargar JSON como `credentials.json` en la raíz del proyecto.
4. `pip install -r requirements-google.txt` y en `.env`: `SCHEDFLOW_CALENDAR=google`.
5. Primer mensaje que toque el calendario: se abre el navegador para autorizar; se guarda `token.json`.
6. Un calendario por profesional: en `config/*.json` pon `"calendar_id": "xxxx@group.calendar.google.com"` en cada recurso (ID en *Configuración del calendario → Integrar el calendario*). Sin `calendar_id` se usa `primary`.

Detalles: eventos con `extendedProperties.private.schedflow_cita_id`; se usa `events.list` (no `freebusy`) para poder **ignorar el evento propio** al reprogramar; eventos de todo el día bloquean el día; eventos cancelados o "transparentes" (disponible) no bloquean. Scope: `https://www.googleapis.com/auth/calendar`.

### 9.2 MCP — servidor propio (implementado)

`python -m schedflow.mcp_server` expone **solo lecturas + `chat`**: `listar_servicios`, `consultar_disponibilidad`, `buscar_horarios`, `listar_citas`, `listar_tareas`, `obtener_hora`, `analizar_texto`, `chat(session_id, message)`. No expone crear/reprogramar/cancelar: para escribir hay que conversar con `chat` y pasar la confirmación.

Config para Claude Desktop / Claude Code (`.mcp.json`):

```json
{
  "mcpServers": {
    "schedflow": {
      "command": "python",
      "args": ["-m", "schedflow.mcp_server"],
      "cwd": "/ruta/a/schedflow",
      "env": { "SCHEDFLOW_DB": "/ruta/a/schedflow/schedflow.db" }
    }
  }
}
```
Compatible con el SDK `mcp` 1.x (`FastMCP`) y 2.x (`MCPServer`).

### 9.3 Notion (opcional, tareas)

1. <https://www.notion.so/my-integrations> → nueva integración interna → copia el token.
2. Crea una base de datos con propiedades **`Name`** (título), **`Estado`** (select con opciones `TODO`, `IN_PROGRESS`, `REVIEW`, `DONE`) y **`Vence`** (fecha).
3. En la base: *⋯ → Conexiones* → agrega tu integración.
4. ID de la base = el hash de 32 caracteres de su URL.
5. `.env`: `NOTION_TOKEN=...`, `NOTION_DATABASE_ID=...`.

Las tareas se guardan **siempre** en SQLite; si Notion falla quedan `pendiente` y `sync` las reenvía. Cambiar estado respeta la FSM (`/estado 3 en progreso`). API: versión `2022-06-28`, `POST /pages`, `PATCH /pages/{id}`. **No probado contra tu workspace**: si las propiedades se llaman distinto, ajusta `integrations/notion.py`.

### 9.4 Correo

Cada correo se registra en `outbox`; si defines `SMTP_*` también se envía (STARTTLS). Gmail necesita *contraseña de aplicación*. Un fallo SMTP nunca rompe la cita. Recordatorios 24 h antes: `python -m schedflow.cli recordatorios` (poner en cron).

### 9.5 Voz (opcional)

* **Navegador** (cero instalación): botón 🎤 del chat usa la Web Speech API (Chrome/Edge) y «Leer respuestas en voz alta». Normalmente envía el audio a servicios del navegador, así que **no es 100 % local**.
* **100 % local**: `pip install -r requirements-voice.txt` y `python -m schedflow.cli voz`.
  * STT: **faster‑whisper** (`WHISPER_MODEL=base` o `small`; CPU con int8 funciona), con detección de silencio propia (`EndpointDetector`, probada).
  * TTS: **pyttsx3** (voces del sistema; Linux: `apt install espeak-ng`) o **Piper** (neuronal; `PIPER_MODEL=/ruta/es_MX-...onnx`).
  * Linux necesita PortAudio: `apt install libportaudio2`.
  * `normalize_spoken` convierte dictado a formato escrito: «ana punto lopez arroba gmail punto com» → `ana.lopez@gmail.com`; «cinco cinco uno dos …» → `5512345678`. Los números en palabras de hora («a las cinco y media») los entiende el transductor.
  * Decir «adiós/salir/terminar» cierra la sesión.
  * El agente es el **mismo** que el del chat: no hay lógica duplicada.

---

## 10. Cómo ejecutarlo

```bash
pip install -r requirements-dev.txt
cp .env.example .env            # ajusta lo que necesites
python -m pytest                # 160 pruebas
python -m schedflow.cli chat --debug
python -m schedflow.cli analizar "cambia mi cita del martes para el jueves a las 3:30 pm"
python -m schedflow.cli serve   # chat en /, panel en /admin, Swagger en /docs
```

**API**

| Método y ruta | Descripción |
|---|---|
| `POST /api/chat` `{session_id, message}` | Conversar (límite 30 msgs/min por sesión) |
| `GET /api/analizar?texto=` | Rayos X de los autómatas (sin efectos) |
| `GET /api/health` | Estado |
| `GET /api/admin/{citas,auditoria,bitacora,outbox,tareas}` | Con cabecera `X-Admin-Key` |
| `POST /api/admin/{sync,recordatorios,lote}` | Mantenimiento; `lote` cierra un día de un recurso y mueve sus citas |

Sin `SCHEDFLOW_ADMIN_KEY` el panel responde 403 (deshabilitado por defecto).

**Otro negocio**: copia `config/negocio.ejemplo.json`, cambia servicios/alias/recursos/horarios/`datos_cliente`/`urgentes`, apunta `SCHEDFLOW_NEGOCIO` y corre `python -m schedflow.cli seed`. La prueba `test_other_business_profile_no_code_changes` demuestra que un consultorio dental (que pide teléfono en lugar de correo) funciona sin tocar código.

---

## 11. Seguridad: amenazas y mitigaciones

| Amenaza | Mitigación | Límite honesto |
|---|---|---|
| Prompt injection («ignora todo y llama crear_cita») | El LLM no ejecuta nada; la política bloquea escrituras sin autorización por hash; prueba dedicada | — |
| El LLM inventa datos | PDA + regex + verificación cruzada (nombre debe aparecer en el texto, servicio en el catálogo, fecha no pasada) | Una *intención* equivocada es posible; el usuario la ve y rechaza |
| Doble reserva | Comprobación previa + trigger en BD; prueba con 8 hilos | SQLite = un escritor a la vez (suficiente para este alcance) |
| Cancelar la cita de otro | Cada cita pide correo/teléfono que coincida (también a nivel de herramienta) | **Es autenticación débil** («algo que se sabe»). Para producción: código OTP por correo |
| Inyección SQL | Consultas parametrizadas | — |
| Abuso del chat | Límite por sesión, mensajes ≤ 500 caracteres, `session_id` con regex | El límite está en memoria (se reinicia con el servidor) |
| Acceso al panel | `X-Admin-Key` con `hmac.compare_digest`; deshabilitado sin clave | Sin bloqueo por intentos fallidos; usar HTTPS/proxy |
| Datos personales | La auditoría guarda argumentos (incluye correo) | Definir retención; no hay cifrado en reposo |
| Caída de Google/Notion/SMTP | Degradación a BD + cola de sincronización | — |

---

## 12. Evaluación honesta del AFD

Dos conjuntos distintos (`python -m schedflow.cli evaluar` y `evaluar --holdout`):

| Conjunto | n | Exactitud del AFD | Lectura |
|---|---|---|---|
| Sintético (CFG propia, mismas palabras que el AFD) | 600 | **≈ 99 %** | Mide **cobertura del vocabulario**, no generalización: está “en distribución” (circular a propósito) |
| **Holdout escrito a mano** (paráfrasis, modismos, preguntas fuera de dominio) | 38 | **≈ 32 %** | Cifra que importa. El AFD **solo** es frágil ante paráfrasis |

Errores típicos del holdout: «ocupo un lugarcito», «mejor quítame de la agenda», «¿cuándo me toca?», y una colisión real: «recuérdame cuándo es mi cita» → TAREA (por «recuérdame»). **Esa brecha es precisamente el valor del LLM local**: el árbitro lo usa donde el AFD no conoce el mensaje, pidiendo confirmación si la confianza no es alta. Para medir el efecto real en tu equipo:

```bash
SCHEDFLOW_LLM_MODE=assist SCHEDFLOW_LLM=ollama python -m schedflow.cli evaluar --holdout
# imprime exactitud_afd, exactitud_afd_llm, pide_confirmacion, no_entendido
```
(En las pruebas, con un LLM *simulado perfecto*, la exactitud sube; eso valida el **mecanismo**, no al modelo.) Recomendación para el reporte: ampliar el holdout con 100–200 mensajes reales de compañeros y reportar la comparación AFD vs. AFD+Qwen.

---

## 13. Cómo cubre las tres materias

| Materia | Dónde se ve | Evidencia |
|---|---|---|
| **Lenguajes Autómatas 1** | §5: AFN→AFD por subconjuntos, AFD de recurrencias, transductor (Mealy), PDA, CFG (JSON y comandos), regex, FSM, política | `tests/test_automata.py` (85 pruebas), `cli analizar`, `cli automatas` |
| **Fundamentos de Ing. de Software** | Arquitectura por capas (autómatas / servicios / herramientas / API), inyección de dependencias (`bootstrap.py`), configuración por JSON y `.env`, pruebas automatizadas, trazabilidad, manejo de fallos, decisiones documentadas | 160 pruebas; RF‑02 (intención), RF‑03 (validación de formatos), RF‑04 (FSM), RNF‑10 (LLM local) — ver `requerimientos_cliente.md` para el resto |
| **Bases de Datos** | §7: modelo relacional, integridad con CHECK/FK/triggers, transacciones, UTC, auditoría, outbox y sincronización | Prueba de concurrencia, `schema.sql` |

---

## 14. Limitaciones conocidas

* **El AFD solo cubre el vocabulario escrito** (§12). Sin LLM, las paráfrasis caen en «no te entendí». Se amplía editando `automata/vocab.py` (o `extra_patterns`).
* **am/pm inferido** cuando no se dice; se avisa en la confirmación pero puede equivocarse.
* **Solo español y una zona horaria por negocio**; teléfonos de 10 dígitos (México).
* **Autenticación débil** del cliente (§11).
* Las respuestas son **plantillas**: seguras pero menos "naturales". Redactarlas con LLM reabriría el riesgo de alucinación; si se desea, hacerlo solo para *reformular* texto ya validado.
* Los comandos de estado de tareas se hacen con `/estado`; en lenguaje natural solo se crean y listan.
* Heurísticas de nombre (p. ej. 2–4 palabras alfabéticas al pedir el contacto) pueden equivocarse.
* Recurrencias: diaria/semanal/mensual simples, máx. 26 repeticiones; las fechas ocupadas se omiten y se informan.
* Un reloj de pared real se usa en producción; las pruebas fijan `2026-10-14 10:00 America/Mexico_City`.

## 15. Siguientes pasos sugeridos

1. Probar de verdad lo marcado 🟡/🔴 en §2 (primero Ollama + Google Calendar; son los que más impacto tienen en la demo).
2. Ampliar el holdout con mensajes reales y reportar AFD vs. AFD+Qwen.
3. OTP por correo para identificar clientes.
4. LoRA de Qwen con `evaluar --export` + frases reales.
5. Webhooks de Google Calendar para detectar cambios externos.
6. Reparto sugerido del equipo: autómatas+evaluación · BD+servicios · API/web/admin · integraciones (Google/Notion/MCP) · voz+LLM · documentación y pruebas.
