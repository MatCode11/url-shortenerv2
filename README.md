# URL Shortener API

A backend API that turns long URLs into short ones, redirects visitors, and tracks clicks.
Built with FastAPI, Postgres, Redis and a background worker.

## Architecture

```mermaid
flowchart TD
    Client["Client<br/>browser, curl, scripts"] --> API["API (FastAPI)<br/>auth, links, redirects, stats"]
    API -- "cache, rate limits, click queue" --> Redis[("Redis")]
    API -- "links, users, stats" --> PG[("Postgres")]
    Redis -- "click stream" --> Worker["Worker<br/>batches clicks"]
    Worker -- "batched inserts" --> PG
```

**Redirect path** (`GET /{short_code}`, the hot path):

1. Look the code up in Redis. On a miss, read Postgres and cache the result for an hour.
2. Push a click event onto a Redis stream and return the `302` immediately.
3. The worker reads the stream, inserts clicks into Postgres in batches, and acknowledges them only after they are saved. Clicks left unacknowledged by a crashed worker are reclaimed after about a minute.

If Redis is unavailable the API still works: lookups go to Postgres, clicks are written directly, and rate limiting is skipped.

## Endpoints

| Method | Path | Purpose |
|---|---|---|
| POST | `/auth/register` | Create an account |
| POST | `/auth/login` | Log in, get a JWT |
| GET | `/auth/me` | Current user |
| POST / GET / DELETE | `/api-keys` | Create, list, revoke API keys |
| POST | `/links` | Create a short link (auth required) |
| GET | `/links` | List your links (`limit`, `offset`) |
| PATCH / DELETE | `/links/{short_code}` | Change the destination, or delete the link and its clicks (owner only) |
| GET | `/links/{short_code}/stats` | Total clicks, clicks per day, top referrers (owner only) |
| GET | `/{short_code}` | Public redirect (302) |
| GET | `/health` | Checks Postgres and Redis. 503 if Postgres is down; 200 with `"degraded"` if only Redis is down |

Authenticate with `Authorization: Bearer <jwt>` (from `/auth/login`) or `X-API-Key: sk_...` (from `/api-keys`).

## Design decisions

- **Passwords** are hashed with Argon2. **API keys** are shown once and stored as SHA-256 hashes.
- **Other users' links return 404**, not 403, so link existence is not leaked.
- **Login failures** are identical for "wrong password" and "unknown email", including timing.
- **Short codes** use `secrets` (not `random`), 6 characters of `[a-zA-Z0-9]`, retrying on collision.
- **Rate limits** (fixed window in Redis): login 5/min per IP, register 10/hour per IP, create link 60/min per user.
- **Stats are eventually consistent**: a click appears once the worker has processed it, normally within a couple of seconds.
- **Schema changes** go through Alembic migrations only; the app never calls `create_all`.

## Benchmark

`ab -n 5000 -c 50` against one redirect, one `uvicorn` worker, API, Redis, Postgres and load generator all on the same laptop (Apple Silicon Mac, Postgres 16, Redis 8). Three runs each.

| Version | Requests/sec | p50 latency | p99 latency |
|---|---|---|---|
| Stage 3: DB lookup + DB click write per redirect | ~1,080 | 39 ms | ~127 ms |
| Stage 6: Redis cache + click queue (worker running) | ~3,200 to 3,700 | 13 to 16 ms | 22 to 30 ms |

That is roughly **3.3x the throughput** and **a quarter of the p99 latency**. Correctness check: after 31,000+ benchmark requests across both versions, Postgres held exactly one click row per request and the queue ended empty.

Caveats: single machine, single worker process, `localhost` network, no TLS, one hot key (an easy case for a cache). Treat it as a relative comparison, not a capacity claim.

## Run locally

```bash
python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env            # set DATABASE_URL and SECRET_KEY (openssl rand -hex 32)
.venv/bin/alembic upgrade head  # create / update the tables
.venv/bin/fastapi dev app/main.py
.venv/bin/python -m app.worker  # in a second terminal: processes queued clicks
```

Needs Postgres and Redis running locally. API docs: http://127.0.0.1:8000/docs

### With Docker Compose

```bash
export SECRET_KEY=$(openssl rand -hex 32) POSTGRES_PASSWORD=$(openssl rand -hex 16)
docker compose up --build
```

Starts Postgres, Redis, runs migrations, then the API (port 8000) and the worker.
Tested locally with Docker 29.9.2: the stack builds and starts, and redirects, the worker (including clicks queued while it was stopped), link edit and delete, and the login rate limit work. CI also builds the stack and runs `scripts/smoke_test.py` against it (health, sign-up, login, link creation, redirect and the worker). The script creates a throwaway account, so only point it at a test stack.

## Tests

```bash
.venv/bin/pip install -r requirements-dev.txt
createdb url_shortener_test          # a separate database; tests wipe it
.venv/bin/python -m pytest -q
```

Tests cover auth, ownership isolation, API keys, validation, link edits and deletes, redirects, caching, rate limits, the click queue and worker, and the Redis-down fallbacks. Tests build the schema with the real migrations, and refuse to run against a database not named `*_test` or Redis db 0. CI (`.github/workflows/ci.yml`) runs them against Postgres and Redis service containers, and smoke tests the Compose setup in a second job.

## Changing the database schema

Edit `app/models.py`, then:

```bash
.venv/bin/alembic revision --autogenerate -m "describe the change"
.venv/bin/alembic upgrade head
```

## Roadmap

- [x] Stage 1: Create link, redirect
- [x] Stage 2: Postgres + migrations
- [x] Stage 3: Click tracking + stats endpoint
- [x] Stage 4: Users, JWT login, API keys, per-user links
- [x] Stage 5: Redis cache + rate limiting
- [x] Stage 6: Background worker for click logging
- [x] Stage 7: Tests, Docker, CI
- [x] Stage 8: Benchmarks + architecture diagram
- [ ] Deploy to a hosting provider (needs an account; not done)

## Known limits / next steps

- Not deployed anywhere yet.
- Editing or deleting a link clears its Redis entry. If Redis is unreachable at that moment, or a redirect reads the old row just before the change and caches it just after, the old destination can be served for up to an hour (the cache TTL).
- No "top countries" analytics (needs an IP-geolocation lookup).
- Behind a reverse proxy, set `FORWARDED_ALLOW_IPS` to the proxy's address so uvicorn takes the client IP from `X-Forwarded-For`. Otherwise all users share the per-IP rate limits.
