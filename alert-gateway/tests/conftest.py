import os
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("ROUTING_FILE", str(ROOT / "routing.yaml"))
os.environ.setdefault("TOPOLOGY_FILE", str(ROOT.parent / "lab" / "topology.json"))
os.environ.setdefault("DB_PATH", str(Path(tempfile.mkdtemp()) / "unit.db"))

import pytest  # noqa: E402


@pytest.fixture
def anyio_backend():
    return "asyncio"
