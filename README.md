# SchedFlow

Agente de agendamiento universal (barberías, consultorios, talleres, personas con agenda cargada) donde **el LLM local propone y los autómatas deciden**. Integra *Lenguajes Autómatas*, *Fundamentos de Ingeniería de Software* y *Bases de Datos* (SQLite).

> Documentación técnica completa: **[CONTEXTO_TECNICO.md](CONTEXTO_TECNICO.md)**

## Arranque en 2 minutos (sin LLM, sin red)

```bash
python -m venv .venv && source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
python -m pytest                                          # 160 pruebas
python -m schedflow.cli chat --debug                      # conversar por consola
python -m schedflow.cli analizar "quiero un corte el viernes por la tarde"   # palabras clave y estados del AFD
python -m schedflow.cli serve                             # http://127.0.0.1:8000  (chat)  ·  /admin  ·  /docs
```

## Activar piezas opcionales

| Qué | Cómo |
|---|---|
| Modelo local Qwen (Ollama) | `ollama pull qwen2.5:1.5b` → en `.env`: `SCHEDFLOW_LLM_MODE=assist`, `SCHEDFLOW_LLM=ollama` |
| Google Calendar | `pip install -r requirements-google.txt`, `credentials.json` de Google Cloud, `SCHEDFLOW_CALENDAR=google` |
| Notion (tareas) | `NOTION_TOKEN` y `NOTION_DATABASE_ID` en `.env` |
| Voz | `pip install -r requirements-voice.txt` → `python -m schedflow.cli voz` (o el botón 🎤 del chat web) |
| MCP | `python -m schedflow.mcp_server` (config de cliente en CONTEXTO_TECNICO.md §9.2) |
| Otro negocio | copia `config/negocio.ejemplo.json`, edítalo, `SCHEDFLOW_NEGOCIO=...` y `python -m schedflow.cli seed` |

Copia `.env.example` a `.env` y ajusta. Los pasos detallados de cada integración están en el documento técnico.

## Comandos útiles

`chat` · `voz` · `analizar "texto"` · `automatas` (FSM en Mermaid) · `serve` · `mcp` · `evaluar [--holdout]` · `seed` · `sync` · `recordatorios`
