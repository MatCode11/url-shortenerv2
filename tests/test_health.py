import redis
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.cache import redis_client


def test_health_ok(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "database": "up", "redis": "up"}


def test_health_degraded_without_redis(client, monkeypatch):
    def boom(*args, **kwargs):
        raise redis.ConnectionError("redis is down")

    monkeypatch.setattr(redis_client, "ping", boom)
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "degraded", "database": "up", "redis": "down"}


def test_health_unavailable_without_database(client, monkeypatch):
    def boom(*args, **kwargs):
        raise OperationalError("SELECT 1", {}, Exception("database is down"))

    monkeypatch.setattr(Session, "execute", boom)
    r = client.get("/health")
    assert r.status_code == 503
    assert r.json() == {"status": "unavailable", "database": "down", "redis": "up"}
