# URL Shortener API

A backend API that turns long URLs into short ones, redirects visitors, and tracks clicks.
Built as a learning project and portfolio piece: APIs, databases, caching, background jobs, auth, deployment.

## API (target)

| Method | Path | Purpose |
|---|---|---|
| POST | `/links` | Create a short link from a long URL |
| GET | `/{short_code}` | Redirect to the long URL (and record a click) |
| GET | `/links/{short_code}/stats` | Total clicks, clicks per day, top referrers |

## Roadmap

- [x] **Stage 1: MVP.** Create link, redirect, SQLite
- [x] **Stage 2: Postgres + migrations**
- [x] **Stage 3: Click tracking + stats endpoint**
- [ ] **Stage 4: Auth.** Users, API keys, "my links"
- [ ] **Stage 5: Redis cache + rate limiting**
- [ ] **Stage 6: Background worker for click logging**
- [ ] **Stage 7: Tests, Docker, CI, deploy**
- [ ] **Stage 8: Benchmarks + architecture diagram in this README**

## Stage 1 checklist

- [x] `Link` model: `id`, `short_code` (unique, indexed), `long_url`, `created_at`
- [x] `POST /links` validates the URL, generates a unique code, returns 201
- [x] `GET /{short_code}` returns a 302 redirect, or 404 if unknown
- [x] Bad input returns 400/422 with a clear message, never a 500

## Run locally

```bash
python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env            # then put your real Postgres URL in .env
.venv/bin/alembic upgrade head  # create / update the tables
.venv/bin/fastapi dev app/main.py
```

API docs: http://127.0.0.1:8000/docs

## Changing the database schema

Edit `app/models.py`, then:

```bash
.venv/bin/alembic revision --autogenerate -m "describe the change"
.venv/bin/alembic upgrade head
```
