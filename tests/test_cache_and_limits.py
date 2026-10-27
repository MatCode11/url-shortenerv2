import redis

from app.cache import redis_client
from tests.constants import WRONG_PASSWORD


def test_cache_miss_then_hit(client, make_user, make_link):
    code = make_link(make_user())
    assert client.get(f"/{code}", follow_redirects=False).headers["x-cache"] == "MISS"
    assert redis_client.exists(f"link:{code}")
    assert client.get(f"/{code}", follow_redirects=False).headers["x-cache"] == "HIT"


def test_redirect_works_when_redis_is_down(client, make_user, make_link, monkeypatch):
    code = make_link(make_user())

    def boom(*args, **kwargs):
        raise redis.ConnectionError("redis is down")

    monkeypatch.setattr(redis_client, "get", boom)
    monkeypatch.setattr(redis_client, "set", boom)
    r = client.get(f"/{code}", follow_redirects=False)
    assert r.status_code == 302


def test_login_rate_limit(client):
    statuses = [
        client.post("/auth/login", data={"username": "a@example.com", "password": WRONG_PASSWORD}).status_code
        for _ in range(7)
    ]
    assert statuses[:5] == [401] * 5
    assert statuses[5:] == [429, 429]
    blocked = client.post("/auth/login", data={"username": "a@example.com", "password": WRONG_PASSWORD})
    assert int(blocked.headers["retry-after"]) > 0


def test_create_link_rate_limit_is_per_user(client, make_user):
    a, b = make_user("a@example.com"), make_user("b@example.com")
    body = {"long_url": "https://example.com"}
    codes = [client.post("/links", json=body, headers=a).status_code for _ in range(61)]
    assert codes.count(201) == 60 and codes[-1] == 429
    assert client.post("/links", json=body, headers=b).status_code == 201


def test_rate_limit_fails_open_without_redis(client, monkeypatch):
    def boom(*args, **kwargs):
        raise redis.ConnectionError("redis is down")

    monkeypatch.setattr(redis_client, "pipeline", boom)
    r = client.post("/auth/login", data={"username": "a@example.com", "password": WRONG_PASSWORD})
    assert r.status_code == 401  # normal auth failure, not a 429 or a 500
