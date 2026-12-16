import os, sys
sys.path.insert(0, r"c:\UNI\Fundamentos de ingeneria de Software\PR_INTEGRADOR\schedflow\schedflow")
os.environ["SCHEDFLOW_ENV_FILE"] = os.path.join(os.path.dirname(__file__), "demo.env")
for k in ("NOTION_TOKEN", "NOTION_DATABASE_ID", "SMTP_HOST"):
    os.environ.pop(k, None)
from schedflow.bootstrap import build_from_env
from schedflow.api import create_api
import uvicorn
uvicorn.run(create_api(build_from_env(), voice=False), host="127.0.0.1", port=int(sys.argv[1]) if len(sys.argv) > 1 else 8010, log_level="warning")
