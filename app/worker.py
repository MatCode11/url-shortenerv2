"""Background worker: moves queued clicks from the Redis stream into Postgres.

Run with:  .venv/bin/python -m app.worker
"""
import logging
import os
import signal
import time
from datetime import datetime

import redis
from sqlalchemy import insert
from sqlalchemy.exc import DataError, IntegrityError

from app.clicks import CLICK_STREAM
from app.config import settings
from app.database import SessionLocal
from app.models import Click

GROUP = "click-writers"
CONSUMER = f"worker-{os.getpid()}"
BATCH_SIZE = 200
BLOCK_MS = 2000
# A batch takes well under a second, so a click unacknowledged this long was abandoned.
CLAIM_IDLE_MS = 60_000
CLAIM_EVERY_S = 30

log = logging.getLogger("worker")
running = True


def _row(fields: dict) -> dict:
    return {
        "link_id": int(fields["link_id"]),
        "clicked_at": datetime.fromisoformat(fields["clicked_at"]),
        "referrer": fields["referrer"] or None,
        "user_agent": fields["user_agent"] or None,
    }


def write_batch(rows: list[dict]) -> int:
    """Insert rows; if the batch fails (e.g. a deleted link), insert one by one and skip bad rows."""
    with SessionLocal() as db:
        try:
            db.execute(insert(Click), rows)
            db.commit()
            return len(rows)
        except (IntegrityError, DataError):
            db.rollback()

    saved = 0
    for row in rows:
        with SessionLocal() as db:
            try:
                db.execute(insert(Click), [row])
                db.commit()
                saved += 1
            except (IntegrityError, DataError) as e:
                db.rollback()
                # e.g. the link no longer exists, or a value doesn't fit its column
                log.warning("dropping bad click for link_id=%s: %s", row["link_id"], type(e).__name__)
    return saved


def process(r: redis.Redis, entries: list) -> None:
    ids = [entry_id for entry_id, _ in entries]
    write_batch([_row(fields) for _, fields in entries])
    r.xack(CLICK_STREAM, GROUP, *ids)  # only acknowledge after Postgres has the data
    r.xdel(CLICK_STREAM, *ids)
    log.info("processed %d clicks", len(ids))


def reclaim(r: redis.Redis, min_idle_ms: int = CLAIM_IDLE_MS) -> int:
    """Take over and save clicks that another worker read but never acknowledged.

    Every restart gets a new consumer name, so reading our own pending list is not enough.
    """
    cursor, claimed = "0-0", 0
    while True:
        cursor, entries = r.xautoclaim(
            CLICK_STREAM, GROUP, CONSUMER, min_idle_ms, start_id=cursor, count=BATCH_SIZE
        )[:2]
        if entries:
            process(r, entries)
            claimed += len(entries)
        if cursor == "0-0":
            return claimed


def ensure_group(r: redis.Redis) -> None:
    try:
        r.xgroup_create(CLICK_STREAM, GROUP, id="0", mkstream=True)
    except redis.ResponseError as e:
        if "BUSYGROUP" not in str(e):
            raise


def run() -> None:
    # No socket timeout here: XREADGROUP blocks on purpose.
    r = redis.Redis.from_url(settings.redis_url, decode_responses=True)

    def stop(*_):
        global running
        running = False

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)

    # Our own unacknowledged clicks are re-delivered first ("0"), e.g. after a lost connection,
    # then we switch to new messages (">"). Clicks left by a crashed worker come via reclaim().
    next_id = "0"
    next_claim = 0.0
    log.info("worker %s started", CONSUMER)
    while running:
        try:
            ensure_group(r)
            if time.monotonic() >= next_claim:
                reclaim(r)
                next_claim = time.monotonic() + CLAIM_EVERY_S
            response = r.xreadgroup(GROUP, CONSUMER, {CLICK_STREAM: next_id}, count=BATCH_SIZE, block=BLOCK_MS)
            entries = response[0][1] if response else []
            if next_id == "0" and not entries:
                next_id = ">"
                continue
            if entries:
                process(r, entries)
        except (redis.ConnectionError, redis.TimeoutError):
            log.warning("redis unavailable, retrying in 2s")
            next_id = "0"  # re-check for unacknowledged clicks after reconnecting
            time.sleep(2)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    run()
