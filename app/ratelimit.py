import redis
from fastapi import Depends, HTTPException, Request

from app.cache import redis_client
from app.deps import get_current_user
from app.models import User


def _hit(key: str, limit: int, window: int) -> None:
    """Fixed-window counter: count requests per key, reject past `limit` within `window` seconds."""
    try:
        pipe = redis_client.pipeline()
        pipe.incr(key)
        pipe.expire(key, window, nx=True)  # start the window on the first hit only
        pipe.ttl(key)
        count, _, ttl = pipe.execute()
    except redis.RedisError:
        return  # fail open: no Redis means no limiting, not an outage
    if count > limit:
        raise HTTPException(
            status_code=429,
            detail="Too many requests, slow down",
            headers={"Retry-After": str(max(ttl, 1))},
        )


def rate_limit_ip(scope: str, limit: int, window: int):
    def dependency(request: Request) -> None:
        # Behind a reverse proxy, set FORWARDED_ALLOW_IPS to the proxy's address so uvicorn
        # fills request.client from X-Forwarded-For. Never trust that header from just anyone.
        ip = request.client.host if request.client else "unknown"
        _hit(f"rl:{scope}:ip:{ip}", limit, window)

    return dependency


def rate_limit_user(scope: str, limit: int, window: int):
    def dependency(user: User = Depends(get_current_user)) -> None:
        _hit(f"rl:{scope}:user:{user.id}", limit, window)

    return dependency
