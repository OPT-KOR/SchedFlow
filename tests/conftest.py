import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from schedflow.bootstrap import build_app  # noqa: E402
from schedflow.services.clock import FixedClock  # noqa: E402

CFG = Path(__file__).resolve().parent.parent / "config"
NOW = datetime(2026, 10, 14, 10, 0)   # miércoles


@pytest.fixture
def now():
    return NOW


@pytest.fixture
def app():
    return build_app(negocio=str(CFG / "negocio.ejemplo.json"), clock=FixedClock(NOW))


@pytest.fixture
def talk(app):
    def _talk(sid, *msgs):
        r = None
        for m in msgs:
            r = app.agent.handle(sid, m)
        return r
    return _talk
