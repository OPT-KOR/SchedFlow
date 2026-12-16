# SchedFlow: notas para Claude

Proyecto escolar del equipo OPT-KOR (ITESI). Agenda general (no consultorio dental), en español.
Responde en español, haz commits pequeños y no hagas push sin que te lo pidan. Nunca inventes resultados de pruebas.

## Si el repo se acaba de clonar en una máquina nueva

Git no guarda lo siguiente. Pídeselo al usuario uno por uno: **nunca lo subas a git ni lo imprimas**.

### 1. Archivos con secretos (el usuario los tiene respaldados aparte)
| Archivo | Para qué | Si no lo tiene |
|---|---|---|
| `.env` | Configuración y claves | Partir de `.env.example` y pedir los valores de abajo |
| `credentials.json` | OAuth de Google Calendar | Descargarlo de Google Cloud Console (cliente de escritorio) |
| `token.json` | Sesión de Google ya autorizada | Se crea solo al autorizar en el navegador la primera vez |
| `config/negocio.local.json` | Copia de `config/negocio.ejemplo.json` con los `calendar_id` reales | Copiar el ejemplo y pedir los IDs de calendario |
| `schedflow.db` | Citas y tareas reales | Si no hay respaldo, se crea vacía al arrancar |

Variables de `.env` (la `.env.example` no trae todas):
- Secretas, pedírselas al usuario: `NOTION_TOKEN`, `NOTION_DATABASE_ID`, `SMTP_USER`, `SMTP_PASSWORD` (contraseña de aplicación de Gmail), `SMTP_SENDER`, `SCHEDFLOW_ADMIN_KEY`.
- Valores que se usaban (no son secretos):
  ```
  SCHEDFLOW_NEGOCIO=config/negocio.local.json
  SCHEDFLOW_DB=schedflow.db
  SCHEDFLOW_CALENDAR=google
  GOOGLE_CREDENTIALS=credentials.json
  GOOGLE_TOKEN=token.json
  SCHEDFLOW_LLM_MODE=instruccion
  SCHEDFLOW_LLM=ollama
  OLLAMA_MODEL=qwen3-8b-8k:latest
  OLLAMA_HOST=http://127.0.0.1:11434
  SMTP_HOST=smtp.gmail.com
  SMTP_PORT=587
  WHISPER_MODEL=large-v3-turbo
  WHISPER_DEVICE=cuda
  WHISPER_COMPUTE=int8_float16
  PIPER_MODEL=voices/es_MX-claude-high.onnx
  SCHEDFLOW_ASISTENTE=Jarvis
  ```

### 2. Cosas que se descargan o instalan
- Python: crear `.venv` y `pip install -r requirements-dev.txt`; según lo que se use, también `requirements-google.txt`, `requirements-llm.txt`, `requirements-voice.txt`.
- Ollama + modelo: `ollama pull qwen3:8b`. `qwen3-8b-8k` era una copia local con contexto de 8k: crear un Modelfile con `FROM qwen3:8b` y `PARAMETER num_ctx 8192`, luego `ollama create qwen3-8b-8k -f Modelfile`.
- Voces de Piper en `voices/`: `python -m piper.download_voices --download-dir voices es_MX-claude-high` (la principal).
- Modelo de visión en `models/yolov10n`: `onnx-community/yolov10n` de Hugging Face.
- App de escritorio (`desktop/`): `npm install`; `desktop/dist/` es el instalador compilado y se vuelve a construir.
- Whisper con `cuda` necesita GPU NVIDIA; si no hay, usar `WHISPER_DEVICE=cpu` y `WHISPER_MODEL=small`.
- Video y PDF de la entrega de BD: ver `docs/entrega_bd/video_fuente/README.md` (Node + playwright-core, Chromium de Playwright y ffmpeg).

### 3. Comprobar
`pytest` debe pasar. Ver `README.md` y `docs/CONTEXTO_TECNICO.md` para el resto.
