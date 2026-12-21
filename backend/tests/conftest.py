import os
import tempfile
from pathlib import Path

_db = Path(tempfile.gettempdir()) / "skystay_pytest.db"
_db.unlink(missing_ok=True)
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_db.as_posix()}"
os.environ["SEED_ON_STARTUP"] = "false"
os.environ["SCHEDULER_ENABLED"] = "false"
os.environ["AUTO_CREATE_TABLES"] = "true"
os.environ.pop("REDIS_URL", None)

import httpx  # noqa: E402
import pytest_asyncio  # noqa: E402

import seed  # noqa: E402
from app.main import app  # noqa: E402


@pytest_asyncio.fixture(scope="session", autouse=True)
async def seeded_db():
    await seed.main(reset=True)
    yield


@pytest_asyncio.fixture(scope="session")
async def client(seeded_db):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def login(client: httpx.AsyncClient, email: str, password: str) -> dict:
    r = await client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest_asyncio.fixture(scope="session")
async def admin_h(client):
    return await login(client, "admin@travel.com", "Admin@123")


@pytest_asyncio.fixture(scope="session")
async def demo_h(client):
    return await login(client, "user@travel.com", "User@123")
