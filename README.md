# SchedFlow

Agente de agenda de uso general (citas, reuniones, llamadas y tareas) donde **el LLM local propone y los autómatas deciden**. Integra *Lenguajes Autómatas*, *Fundamentos de Ingeniería de Software* y *Bases de Datos* (SQLite).

> Documentación técnica completa: **[CONTEXTO_TECNICO.md](CONTEXTO_TECNICO.md)** · Artículo IEEE: **[docs/articulo/schedflow_ieee.pdf](docs/articulo/schedflow_ieee.pdf)**

## Arranque en 2 minutos (sin LLM, sin red)

```bash
python -m venv .venv && source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
python -m pytest                                          # 316 pruebas
python -m schedflow.cli chat --debug                      # conversar por consola
python -m schedflow.cli analizar "quiero un corte el viernes por la tarde"   # palabras clave y estados del AFD
python -m schedflow.cli serve                             # http://127.0.0.1:8000  (chat)  ·  /admin  ·  /docs
```

## Agente con LLM (Actividad Integradora)

El LLM traduce cada petición a una instrucción del lenguaje formal **SFL**; un lexer y un AFD la aceptan o
rechazan, un validador comprueba tipos, reglas de negocio y que cada dato lo haya dicho el usuario, y la FSM
pide confirmación antes de escribir. Código: `schedflow/automata/sfl.py`, `schedflow/instruccion.py`,
`schedflow/llm/instructor.py`.

```bash
# 1. Ollama corriendo con un modelo (en la máquina de la demo: qwen3-8b-8k, Qwen3 8B Q4_K_M)
ollama list
# 2. En .env: SCHEDFLOW_LLM_MODE=instruccion  SCHEDFLOW_LLM=ollama  OLLAMA_MODEL=qwen3-8b-8k:latest
python -m schedflow.cli chat --debug          # muestra trace["sfl"]: salida del LLM, tokens, estados, validación
# 3. Las 20 pruebas del PDF contra el modelo real → docs/resultados/pruebas_instruccion.csv
python -m schedflow.eval.pruebas_llm          # --modo off para la línea base sin LLM
# 4. Diagrama de estados del AFD de SFL (generado desde el código) → docs/estados_sfl.html
python -m schedflow.automata.sfl_html
```

Resultados (24/11/2026, Qwen3 8B, RTX 5050): interpretación 90 %, acciones 100 %, rechazos/aclaraciones 100 %,
0 escrituras sin confirmación, 0,57 s de mediana por llamada al modelo. Detalle en `docs/resultados/`.

## Activar piezas opcionales

| Qué | Cómo |
|---|---|
| Modelo local Qwen (Ollama) | `ollama pull qwen3:8b` (o usa el que tengas) → en `.env`: `SCHEDFLOW_LLM_MODE=instruccion`, `SCHEDFLOW_LLM=ollama`, `OLLAMA_MODEL=...` |
| Google Calendar | `pip install -r requirements-google.txt`, `credentials.json` de Google Cloud, `SCHEDFLOW_CALENDAR=google` |
| Notion (tareas) | `NOTION_TOKEN` y `NOTION_DATABASE_ID` en `.env` |
| Voz | `pip install -r requirements-voice.txt` → `python -m schedflow.cli voz` (o el botón 🎤 del chat web) |
| MCP | `python -m schedflow.mcp_server` (config de cliente en CONTEXTO_TECNICO.md §9.2) |
| Otro negocio | copia `config/negocio.ejemplo.json`, edítalo, `SCHEDFLOW_NEGOCIO=...` y `python -m schedflow.cli seed` |

Copia `.env.example` a `.env` y ajusta. Los pasos detallados de cada integración están en el documento técnico.

## Tablero en vivo (sin internet)

Sustituye a Google Calendar y Notion en pantalla cuando no hay red: lee la base local cada segundo y anima cada
cambio que hace Jarvis (cita nueva resaltada, cita movida que se desliza, cita cancelada tachada, tarjeta de tarea
que cambia de columna, aviso con lo que acaba de pasar).

- `http://127.0.0.1:8000/tablero` — calendario y tareas juntos · `/tablero/calendario` · `/tablero/tareas`
- Dos monitores extra: `powershell -ExecutionPolicy Bypass -File desktop\tablero.ps1` abre el calendario en uno y
  las tareas en el otro, en pantalla completa (con un solo monitor extra abre la vista conjunta).
- Sólo responde a la propia computadora (127.0.0.1).

## Base de datos (Taller de Base de Datos)

- Esquema: `schedflow/db/schema.sql` (19 tablas, 4 vistas, 9 disparadores) · script de entrega completo: `docs/entrega_bd/schedflow_bd.sql`
- Panel CRUD de clientes y servicios: `http://127.0.0.1:8000/datos` (requiere `SCHEDFLOW_ADMIN_KEY`)
- Consola SQL independiente (evidencia antes/después, roles admin/operador/lector):
  `python -m schedflow.db.consola --db schedflow.db --port 8001`
- Funciones definidas por el usuario: `schedflow/db/funciones.py` · roles y privilegios: `schedflow/db/roles.py`
- Diagrama E-R generado del esquema: `python docs/entrega_bd/diagrama_er.py` · pruebas: `python -m pytest tests/test_bd.py`

## Comandos útiles

`chat` · `voz` · `analizar "texto"` · `automatas` (FSM en Mermaid) · `serve` · `mcp` · `evaluar [--holdout]` · `seed` · `sync` · `recordatorios`
