# URL Shortener API

A backend API that turns long URLs into short ones, redirects visitors, and tracks clicks.
Built as a learning project and portfolio piece: APIs, databases, caching, background jobs, auth, deployment.

## API (target)

| Method | Path | Purpose |
|---|---|---|
| POST | `/links` | Create a short link from a long URL |
| GET | `/{short_code}` | Redirect to the long URL (and record a click) |
| GET | `/links/{short_code}/stats` | Click analytics for a link |

## Roadmap

- [x] **Stage 1: MVP.** Create link, redirect, SQLite
- [ ] **Stage 2: Postgres + migrations**
- [ ] **Stage 3: Click tracking + stats endpoint**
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
