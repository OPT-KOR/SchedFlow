"""Base de la demo: catálogo de negocio.ejemplo.json + datos_demo.sembrar (mismos datos que el script SQL)."""
import os, sys
R = r"c:\UNI\Fundamentos de ingeneria de Software\PR_INTEGRADOR\schedflow\schedflow"
sys.path.insert(0, R); sys.path.insert(0, R + r"\docs\entrega_bd")
os.environ["SCHEDFLOW_ENV_FILE"] = os.path.join(os.path.dirname(__file__), "demo.env")
for k in ("NOTION_TOKEN", "NOTION_DATABASE_ID", "SMTP_HOST"):
    os.environ.pop(k, None)
from schedflow.bootstrap import build_from_env
from datos_demo import sembrar
app = build_from_env()
sembrar(app)
app.db.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
print("sembrada")
