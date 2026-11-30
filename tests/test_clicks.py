import redis

from app.cache import redis_client
from app.clicks import CLICK_STREAM
from app.config import settings
from app.worker import GROUP, ensure_group, process, reclaim


def run_worker_once() -> None:
    """Do one worker cycle without starting the infinite loop."""
    r = redis.Redis.from_url(settings.redis_url, decode_responses=True)
    ensure_group(r)
    response = r.xreadgroup(GROUP, "test-worker", {CLICK_STREAM: ">"}, count=100)
    if response:
        process(r, response[0][1])


def stats(client, headers, code) -> dict:
    return client.get(f"/links/{code}/stats", headers=headers).json()


def test_clicks_are_queued_then_saved_by_worker(client, make_user, make_link):
    headers = make_user()
    code = make_link(headers)
    for _ in range(3):
        client.get(f"/{code}", follow_redirects=False, headers={"referer": "https://twitter.com/x"})
    client.get(f"/{code}", follow_redirects=False)

    assert redis_client.xlen(CLICK_STREAM) == 4
    assert stats(client, headers, code)["total_clicks"] == 0  # not saved until the worker runs

    run_worker_once()

    assert redis_client.xlen(CLICK_STREAM) == 0
    s = stats(client, headers, code)
    assert s["total_clicks"] == 4
    assert s["top_referrers"] == [{"referrer": "https://twitter.com/x", "clicks": 3}]
    assert sum(d["clicks"] for d in s["clicks_per_day"]) == 4


def test_click_saved_directly_when_queue_unavailable(client, make_user, make_link, monkeypatch):
    headers = make_user()
    code = make_link(headers)

    def boom(*args, **kwargs):
        raise redis.ConnectionError("redis is down")

    monkeypatch.setattr(redis_client, "xadd", boom)
    assert client.get(f"/{code}", follow_redirects=False).status_code == 302
    assert stats(client, headers, code)["total_clicks"] == 1


def test_worker_drops_click_for_deleted_link_without_blocking(client, make_user, make_link):
    headers = make_user()
    code = make_link(headers)
    redis_client.xadd(
        CLICK_STREAM,
        {"link_id": 999999, "clicked_at": "2026-01-01T00:00:00+00:00", "referrer": "", "user_agent": ""},
    )
    client.get(f"/{code}", follow_redirects=False)

    run_worker_once()

    assert redis_client.xlen(CLICK_STREAM) == 0
    assert stats(client, headers, code)["total_clicks"] == 1


def test_stats_for_link_without_clicks(client, make_user, make_link):
    headers = make_user()
    code = make_link(headers)
    s = stats(client, headers, code)
    assert s["total_clicks"] == 0 and s["clicks_per_day"] == [] and s["top_referrers"] == []


def test_overlong_referrer_is_truncated(client, make_user, make_link):
    headers = make_user()
    code = make_link(headers)
    client.get(f"/{code}", follow_redirects=False, headers={"referer": "https://x.com/" + "a" * 3000})
    run_worker_once()
    assert len(stats(client, headers, code)["top_referrers"][0]["referrer"]) == 2048


def test_worker_drops_oversized_value_without_blocking(client, make_user, make_link):
    headers = make_user()
    code = make_link(headers)
    client.get(f"/{code}", follow_redirects=False)
    redis_client.xadd(
        CLICK_STREAM,
        {"link_id": 1, "clicked_at": "2026-01-01T00:00:00+00:00", "referrer": "a" * 3000, "user_agent": ""},
    )
    run_worker_once()
    assert redis_client.xlen(CLICK_STREAM) == 0
    assert stats(client, headers, code)["total_clicks"] == 1


def test_clicks_abandoned_by_crashed_worker_are_reclaimed(client, make_user, make_link):
    headers = make_user()
    code = make_link(headers)
    client.get(f"/{code}", follow_redirects=False)
    ensure_group(redis_client)
    redis_client.xreadgroup(GROUP, "crashed-worker", {CLICK_STREAM: ">"})  # read, never acknowledged

    assert reclaim(redis_client) == 0  # too recent: its owner may still be working on it
    assert reclaim(redis_client, min_idle_ms=0) == 1
    assert redis_client.xlen(CLICK_STREAM) == 0
    assert stats(client, headers, code)["total_clicks"] == 1
