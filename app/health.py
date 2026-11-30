import redis
from fastapi import APIRouter, Depends, Response
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.cache import redis_client
from app.database import get_db

router = APIRouter()


@router.get("/health")
def health(response: Response, db: Session = Depends(get_db)):
    """503 only if Postgres is down. Without Redis the app still works, so that is "degraded"."""
    try:
        db.execute(text("SELECT 1"))
        database_ok = True
    except SQLAlchemyError:
        database_ok = False

    try:
        redis_ok = bool(redis_client.ping())
    except redis.RedisError:
        redis_ok = False

    if not database_ok:
        status, response.status_code = "unavailable", 503
    else:
        status = "ok" if redis_ok else "degraded"
    return {
        "status": status,
        "database": "up" if database_ok else "down",
        "redis": "up" if redis_ok else "down",
    }
