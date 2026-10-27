import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _test_database_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL")
    if url:
        return url
    # Local default: the server from .env, with "_test" appended to the database name.
    from dotenv import dotenv_values

    base = dotenv_values(ROOT / ".env")["DATABASE_URL"]
    return base.rsplit("/", 1)[0] + "/url_shortener_test"


# Must happen before `app` is imported: environment variables beat .env in Settings.
os.environ["DATABASE_URL"] = _test_database_url()
os.environ["REDIS_URL"] = os.environ.get("TEST_REDIS_URL", "redis://localhost:6379/15")
os.environ.setdefault("SECRET_KEY", "test-secret-key-not-used-anywhere-else")

# Safety: the fixtures below wipe data, so refuse to run against anything that isn't a test target.
assert os.environ["DATABASE_URL"].endswith("_test"), "refusing to run tests on a non-test database"
assert not os.environ["REDIS_URL"].endswith("/0"), "refusing to flush Redis db 0"

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.cache import redis_client  # noqa: E402
from app.database import engine  # noqa: E402
from app.main import app  # noqa: E402
from tests.constants import PASSWORD  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def migrated():
    """Build the schema with the real migrations, so migrations are tested too."""
    command.upgrade(Config(str(ROOT / "alembic.ini")), "head")


@pytest.fixture(autouse=True)
def clean():
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE users, api_keys, links, clicks RESTART IDENTITY CASCADE"))
    redis_client.flushdb()


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def make_user(client):
    """Register a user and return their auth headers."""

    def _make(email: str = "user@example.com", password: str = PASSWORD) -> dict:
        assert client.post("/auth/register", json={"email": email, "password": password}).status_code == 201
        resp = client.post("/auth/login", data={"username": email, "password": password})
        return {"Authorization": f"Bearer {resp.json()['access_token']}"}

    return _make


@pytest.fixture
def make_link(client):
    def _make(headers: dict, url: str = "https://example.com/page") -> str:
        resp = client.post("/links", json={"long_url": url}, headers=headers)
        assert resp.status_code == 201
        return resp.json()["short_code"]

    return _make
