"""Test chạy trên PostgreSQL thật (không mock DB) vì logic hàng đợi dựa vào
SKIP LOCKED, partial unique index và ON CONFLICT — SQLite không có.

    NG_TEST_DATABASE_URL=postgresql+asyncpg://.../netguard_test pytest
"""

import os

os.environ["NG_DATABASE_URL"] = os.environ.get(
    "NG_TEST_DATABASE_URL", "postgresql+asyncpg://netguard:netguard@localhost:5432/netguard_test"
)
os.environ["NG_ALLOW_PRIVATE_TARGETS"] = "true"
os.environ["NG_ENV"] = "test"

from pathlib import Path  # noqa: E402

import httpx  # noqa: E402
import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.db.session import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402

BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(scope="session", autouse=True)
def _migrate() -> None:
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")


@pytest.fixture(autouse=True)
async def _clean_db():
    yield
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE organizations CASCADE"))
    await engine.dispose()  # mỗi test một event loop -> không giữ kết nối cũ


@pytest.fixture
def sessions():
    return SessionLocal


@pytest.fixture
async def client():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def register(client: httpx.AsyncClient, email: str, org: str = "Org") -> dict:
    r = await client.post("/api/v1/auth/register",
                          json={"org_name": org, "email": email, "password": "correct-horse-battery"})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}
