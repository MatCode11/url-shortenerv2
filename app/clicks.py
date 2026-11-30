from datetime import datetime, timezone

import redis
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.cache import redis_client
from app.models import Click

CLICK_STREAM = "clicks"
CLICK_STREAM_MAXLEN = 100_000  # safety cap if the worker is down for a long time


def record_click(db: Session, link_id: int, referrer: str | None, user_agent: str | None) -> None:
    """Queue a click for the worker. Falls back to writing it directly if Redis is down."""
    clicked_at = datetime.now(timezone.utc)
    try:
        redis_client.xadd(
            CLICK_STREAM,
            {
                "link_id": link_id,
                "clicked_at": clicked_at.isoformat(),
                "referrer": referrer or "",
                "user_agent": user_agent or "",
            },
            maxlen=CLICK_STREAM_MAXLEN,
            approximate=True,
        )
    except redis.RedisError:
        db.add(Click(link_id=link_id, clicked_at=clicked_at, referrer=referrer, user_agent=user_agent))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()  # the link was deleted meanwhile; the redirect must still succeed
