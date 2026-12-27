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


@pytest.fixture(autouse=True)
def _fast_hash(monkeypatch):
    """Băm mật khẩu cố ý chậm (~0,2 giây); test dùng tham số nhẹ. Tham số thật được thử trong test_auth."""
    from app import auth
    monkeypatch.setattr(auth, "_N", 2**8)
    monkeypatch.setattr(auth, "_P", 1)
    monkeypatch.setattr(auth, "_dummy_hash", "")
