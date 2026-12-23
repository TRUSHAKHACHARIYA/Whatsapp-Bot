import os
import uuid

# Before any app import: settings are read once, at import time.
os.environ.setdefault(
    "DATABASE_URL", "postgresql+asyncpg://postgres:postgres@localhost:5432/wapisend_test"
)
os.environ["SECRET_KEY"] = "test-secret-key"
os.environ["WHATSAPP_APP_SECRET"] = "test-app-secret"
os.environ["RAZORPAY_KEY_ID"] = "rzp_test_key"
os.environ["RAZORPAY_KEY_SECRET"] = "test-razorpay-secret"
os.environ["RAZORPAY_WEBHOOK_SECRET"] = "test-razorpay-webhook-secret"
os.environ["RAZORPAY_PLAN_GROWTH_ANNUAL"] = "plan_growth_annual"

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.engine import make_url

from app.core.config import settings

if "test" not in (make_url(settings.DATABASE_URL).database or ""):
    raise RuntimeError("Tests erase the database: DATABASE_URL must name one containing 'test'.")


async def reset_schema():
    from sqlalchemy.ext.asyncio import create_async_engine

    engine = create_async_engine(settings.DATABASE_URL)
    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
    await engine.dispose()


@pytest.fixture(scope="session", autouse=True)
def setup_db():
    """Build the schema from the migrations, exactly as production does."""
    import asyncio

    asyncio.run(reset_schema())
    command.upgrade(Config("alembic.ini"), "head")


@pytest.fixture
async def client():
    from app.main import app

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest.fixture
async def db():
    from app.database.session import AsyncSessionLocal

    async with AsyncSessionLocal() as session:
        yield session


@pytest.fixture
async def registered_tenant(client):
    """Register a fresh tenant and return auth tokens."""
    slug_suffix = str(uuid.uuid4())[:8]
    response = await client.post("/api/auth/signup", json={
        "company_name": f"Test Company {slug_suffix}",
        "owner_name": "Test Owner",
        "owner_email": f"owner_{slug_suffix}@example.com",
        "password": "testpass123",
    })
    assert response.status_code == 201
    return response.json()


@pytest.fixture
async def auth_headers(registered_tenant):
    return {"Authorization": f"Bearer {registered_tenant['access_token']}"}


class FakeWhatsApp:
    """Stands in for Meta. Records what would have been sent."""

    def __init__(self):
        self.sent = []
        self.error = None

    async def send(self, phone_number_id, access_token, to, message_type, content):
        if self.error:
            raise self.error
        self.sent.append({"to": to, "type": message_type, "content": content})
        return {"messages": [{"id": f"wamid.{uuid.uuid4()}"}]}

    @property
    def texts(self):
        return [m["content"] for m in self.sent if m["type"] == "text"]


@pytest.fixture
def whatsapp(monkeypatch):
    fake = FakeWhatsApp()
    for target in ("app.whatsapp.client", "app.bot.engine", "app.chat.router"):
        monkeypatch.setattr(f"{target}.send_whatsapp_message", fake.send)
    return fake
