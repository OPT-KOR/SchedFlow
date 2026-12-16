"""Ensamblado de todos los componentes (inyección de dependencias manual)."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from .agent import Agent
from .automata.policy import PolicyAutomaton
from .db.database import Database
from .integrations.calendar import CalendarBackend, GoogleCalendar, LocalCalendar
from .integrations.desktop import Desktop, system_opener
from .integrations.mail import Mailer
from .integrations.notion import NotionTasks
from .llm.extractor import LLMExtractor
from .seed import seed_from_dict, seed_from_file
from .services.availability import Availability
from .services.booking import BookingService
from .services.catalog import Catalog
from .services.clock import Clock
from .services.tasks import TaskService
from .tools.registry import ToolRunner

ROOT = Path(__file__).resolve().parent.parent


@dataclass
class App:
    db: Database
    catalog: Catalog
    availability: Availability
    booking: BookingService
    tasks: TaskService
    runner: ToolRunner
    agent: Agent
    calendar: CalendarBackend
    mailer: Mailer
    clock: Clock


def build_app(db_path: str = ":memory:", negocio: str | dict | None = None, calendar: CalendarBackend | str = "local",
              clock: Clock | None = None, llm_backend=None, llm_mode: str = "off", notion: NotionTasks | None = None,
              smtp: dict | None = None, desktop: Desktop | None = None) -> App:
    db = Database(db_path)
    if isinstance(negocio, dict):
        seed_from_dict(db, negocio)
    elif negocio:
        seed_from_file(db, negocio)
    catalog = Catalog(db)
    prof = catalog.perfil()
    clock = clock or Clock(prof["zona_horaria"])
    if calendar == "local":
        cal: CalendarBackend = LocalCalendar(db)
    elif calendar == "google":
        cal = GoogleCalendar(prof["zona_horaria"], os.getenv("GOOGLE_CREDENTIALS", "credentials.json"),
                             os.getenv("GOOGLE_TOKEN", "token.json"))
    else:
        cal = calendar  # type: ignore[assignment]
    mailer = Mailer(db, smtp)
    av = Availability(db, catalog, cal, clock)
    booking = BookingService(db, catalog, av, cal, mailer, clock)
    tasks = TaskService(db, notion)
    runner = ToolRunner(db, PolicyAutomaton(), catalog, av, booking, tasks, mailer, clock, desktop)
    llm = LLMExtractor(llm_backend) if llm_backend is not None else None
    agent = Agent(db, catalog, av, runner, tasks, clock, llm, llm_mode if llm else "off")
    return App(db, catalog, av, booking, tasks, runner, agent, cal, mailer, clock)


def load_dotenv(path: Path | None = None) -> None:
    """Lector mínimo de .env (KEY=VALUE); no pisa variables ya definidas en el entorno."""
    # instalado con el .exe, el código queda en una carpeta y los datos del usuario (.env, BD, logs) en otra
    f = path or Path(os.getenv("SCHEDFLOW_ENV_FILE") or ROOT / ".env")
    if not f.exists():
        return
    for line in f.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            v = v.strip()
            if v[:1] in ('"', "'"):
                v = v[1:].split(v[0], 1)[0]
            else:
                v = re.split(r"\s+#", v, maxsplit=1)[0].strip()  # comentario al final de la línea
            os.environ.setdefault(k.strip(), v)


def build_from_env() -> App:
    """Configuración por variables de entorno (ver .env.example)."""
    load_dotenv()
    negocio = os.getenv("SCHEDFLOW_NEGOCIO", str(ROOT / "config" / "negocio.ejemplo.json"))
    db_path = os.getenv("SCHEDFLOW_DB", str(ROOT / "schedflow.db"))
    existing = Path(db_path).exists()
    backend = None
    mode = os.getenv("SCHEDFLOW_LLM_MODE", "off")
    kind = os.getenv("SCHEDFLOW_LLM", "")
    if mode != "off":
        if kind == "ollama":
            from .llm.backends import OllamaBackend
            backend = OllamaBackend(os.getenv("OLLAMA_MODEL", "qwen2.5:1.5b"), os.getenv("OLLAMA_HOST", "http://127.0.0.1:11434"),
                                    num_ctx=int(os.getenv("OLLAMA_NUM_CTX", "4096")),
                                    keep_alive=os.getenv("OLLAMA_KEEP_ALIVE", "30m"))
            import threading
            threading.Thread(target=backend.warm, daemon=True).start()   # precarga en segundo plano
        elif kind == "transformers":
            from .llm.backends import TransformersBackend
            backend = TransformersBackend(os.getenv("HF_MODEL", "Qwen/Qwen2.5-1.5B-Instruct"),
                                          load_4bit=os.getenv("HF_4BIT", "0") == "1")
    notion = None
    if os.getenv("NOTION_TOKEN") and os.getenv("NOTION_DATABASE_ID"):
        notion = NotionTasks(os.environ["NOTION_TOKEN"], os.environ["NOTION_DATABASE_ID"])
    smtp = None
    if os.getenv("SMTP_HOST"):
        smtp = {"host": os.environ["SMTP_HOST"], "port": os.getenv("SMTP_PORT", "587"), "user": os.environ["SMTP_USER"],
                "password": os.environ["SMTP_PASSWORD"], "sender": os.getenv("SMTP_SENDER", os.environ["SMTP_USER"])}
    app = build_app(db_path, None if existing else negocio, os.getenv("SCHEDFLOW_CALENDAR", "local"),
                    llm_backend=backend, llm_mode=mode, notion=notion, smtp=smtp,
                    desktop=Desktop(system_opener() if os.getenv("SCHEDFLOW_PC", "1") not in ("0", "no") else None))
    if existing:  # el perfil ya está en la BD; si falta, se siembra
        try:
            app.catalog.perfil()
        except RuntimeError:
            seed_from_file(app.db, negocio)
    if os.getenv("SCHEDFLOW_LOG", "1") not in ("0", "", "no"):
        from .turnlog import TurnLog
        app.agent.turnlog = TurnLog(os.getenv("SCHEDFLOW_LOG_PATH", str(ROOT / "logs" / "turnos.jsonl")))
    return app
