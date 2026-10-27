import json

import redis

from app.config import settings

# Short timeouts: if Redis is down we want to fall back to Postgres quickly, not hang.
redis_client = redis.Redis.from_url(
    settings.redis_url,
    decode_responses=True,
    socket_timeout=0.2,
    socket_connect_timeout=0.2,
)


def _link_key(short_code: str) -> str:
    return f"link:{short_code}"


def get_cached_link(short_code: str) -> dict | None:
    try:
        raw = redis_client.get(_link_key(short_code))
    except redis.RedisError:
        return None
    return json.loads(raw) if raw else None


def cache_link(short_code: str, link_id: int, url: str) -> None:
    try:
        payload = json.dumps({"id": link_id, "url": url})
        redis_client.set(_link_key(short_code), payload, ex=settings.cache_ttl_seconds)
    except redis.RedisError:
        pass
