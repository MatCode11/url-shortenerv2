# Study guide: how the URL shortener was built, and why

This guide explains every stage of the project in the same three parts:

- **What**: what the stage adds, in plain words.
- **How**: the code that does it, and where to find it.
- **Why**: the real problem it solves, and what would go wrong without it.

Each stage also has an **analogy** (a real-world picture of the idea), a **try it** experiment, and the guide ends with a quiz and a glossary. Reading is the smaller half of learning, so please do the experiments.

---

## 0. The big picture

### What the app does

Someone gives you a long link. You give back a short one. When anyone opens the short link, they land on the long one, and you count the visit.

### The journey of one click

This is the most important thing to understand. Everything else in the project exists to make this journey correct, fast and safe.

```
 phone opens  https://sho.rt/aB3x9
        |
        v
 [1] FastAPI receives GET /aB3x9                      (app/main.py: redirect)
        |
        v
 [2] Ask Redis: "do you know aB3x9?"                  (app/cache.py)
        |-- yes (HIT)  -> we already know the long URL
        '-- no  (MISS) -> ask Postgres, then remember the answer in Redis
        |
        v
 [3] Put a "click happened" note on a Redis queue     (app/clicks.py)
        |
        v
 [4] Reply "302 Redirect -> long URL"                 (the user is on their way, ~13 ms)
        |
        ...  a moment later, in another program  ...
        v
 [5] The worker takes notes off the queue, saves them to Postgres in batches
                                                      (app/worker.py)
        |
        v
 [6] The owner asks GET /links/aB3x9/stats and sees the count   (app/main.py: link_stats)
```

### The files, and what each one is for

| File | Job |
|---|---|
| `app/main.py` | The routes (URLs) the outside world can call |
| `app/schemas.py` | The *shape* of JSON going in and out |
| `app/models.py` | The *shape* of the database tables |
| `app/database.py` | The connection to Postgres, and sessions |
| `app/config.py` | Reads settings and secrets from `.env` |
| `app/auth.py`, `app/deps.py`, `app/security.py` | Accounts, login, API keys, "who is calling?" |
| `app/cache.py`, `app/ratelimit.py` | Redis: the cache and the bouncer |
| `app/health.py` | `GET /health`: reports whether Postgres and Redis are reachable |
| `app/clicks.py`, `app/worker.py` | The click queue: the part that puts notes on it, and the part that empties it |
| `migrations/` | Version history of the database structure |
| `tests/` | Automatic checks that the above works |

### How to study this project

1. Read a stage below.
2. Open the files it names and find the code it describes. Use search.
3. Do the **try it** experiment.
4. Answer the **check yourself** questions out loud, as if explaining to a friend. If you cannot, reread the *why*.

---

## Stage 1: Create a link and redirect

### Analogy

A library card catalogue. Each book (long URL) gets a small card number (short code). The card is stored in a drawer. When someone brings you a card number, you look it up and point them to the right shelf. Two different books must never share a card number.

### What

Two endpoints:

- `POST /links` takes `{"long_url": "https://..."}`, makes a random 6-character code, saves the pair, and returns it with status **201 Created**.
- `GET /{short_code}` looks the code up and answers **302 Found** with a `Location` header. The browser follows it automatically. Unknown codes get **404**.

### How

**Later addition:** the owner can change a link's destination (`PATCH /links/{code}`) or delete it (`DELETE /links/{code}`). Both use the `get_own_link` dependency in `app/main.py`. A very long URL is rejected with 422 (`app/schemas.py`), because the column holds 2048 characters.

**1. The table** (`app/models.py`, class `Link`). One row per link:

```python
short_code: Mapped[str] = mapped_column(String(10), unique=True, index=True)
long_url:   Mapped[str] = mapped_column(String(2048))
```

- `unique=True`: the database itself refuses a second row with the same code.
- `index=True`: the database keeps a sorted lookup structure for this column, like a book's index.

**2. The input shape** (`app/schemas.py`):

```python
class LinkCreate(BaseModel):
    long_url: HttpUrl
```

Pydantic checks the incoming JSON against this. `"not a url"` or `ftp://...` never reaches your code; FastAPI replies **422** by itself.

**3. The route** (`app/main.py`, `create_link`):

- `Depends(get_db)` gives the function a database session and closes it afterward.
- `generate_code()` builds the code with `secrets.choice` over letters and digits.
- It saves the link. If the database says "that code already exists" (`IntegrityError`), it calls `db.rollback()` and tries a new code, up to 5 times.

**4. The redirect** returns `RedirectResponse(url, status_code=302)`.

### Why

| Decision | The problem it solves |
|---|---|
| Pydantic schema | Bad input would otherwise crash your code with a 500. Now it gets a clear 422. |
| `unique=True` on the database | Two requests can generate the same code at the same instant. Checking in Python is not safe (both could check, both see "free", both insert). Only the database can enforce uniqueness reliably. |
| Retry on collision | Collisions are rare but not impossible. Catching the error and retrying makes it a non-event. |
| `secrets`, not `random` | `random` is predictable. Someone could guess the next code and open other people's links. `secrets` is built for security. |
| `index=True` | Every redirect looks up by `short_code`. Without an index the database reads every row. With 10 million links that is painfully slow. |
| 302, not 301 | A 301 means "moved permanently", so browsers cache it and never ask you again, which would break click counting. 302 means "ask me every time". |
| 6 characters over 62 symbols | 62^6 is about 56 billion combinations, plenty of room, and still short. |

### Try it

Open http://127.0.0.1:8000/docs, use **Try it out** on `POST /links`, then open the returned short URL in the browser. Then send `"long_url": "banana"` and read the 422.

### Check yourself

1. Why does the database enforce `unique`, instead of Python checking first?
2. What is the difference between 301 and 302, and why does it matter here?
3. What does `Depends(get_db)` do for you?

---

## Stage 2: Postgres and migrations

### Analogy

The first version stored everything in a notebook (SQLite: one file). Fine for you, alone. Now we move to a proper office filing room with a clerk (Postgres: a server). Many people can use it at once, and it has real safeguards. **Migrations** are the change log taped inside the filing room door: "on this date we added a drawer called clicks". Anyone building a new filing room just follows the log.

### What

- The app talks to **Postgres** instead of a local SQLite file.
- Table creation is handled by **Alembic migrations**.
- Settings and secrets (database URL, password) live in **`.env`**, not in code.

### How

**Settings** (`app/config.py`):

```python
class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env")
    database_url: str
    secret_key: str
```

`pydantic-settings` reads `.env` (and real environment variables) and gives you typed values. `.env` is in `.gitignore`, so the password never reaches GitHub. `.env.example` shows the format with no real values.

**Connection** (`app/database.py`): `create_engine(settings.database_url, ...)` is the connection; `SessionLocal` creates sessions; `get_db` hands one to each request.

**Migrations** (`migrations/`). The loop for any schema change:

1. Edit `app/models.py`.
2. `alembic revision --autogenerate -m "what changed"`: Alembic compares your models with the real database and writes a migration file.
3. Read the file. It is code that will change your database.
4. `alembic upgrade head`: apply every migration not yet applied.

Alembic remembers where it is in a one-row table called `alembic_version`.

### Why

| Decision | The problem it solves |
|---|---|
| Postgres instead of SQLite | SQLite allows effectively one writer at a time and is a file on one disk. A real service needs many simultaneous connections, and the app, the worker and the tests all touch the database. |
| Migrations instead of `create_all` | `create_all` only creates *missing tables*; it never changes existing ones. Real databases hold real data, so you need careful, repeatable, reversible changes. A new machine can also rebuild everything with one command. |
| `.env` for secrets | A password in code ends up in git history forever, even if you delete it later. |
| `.env.example` | Teammates (and future you) see which settings exist without seeing secrets. |

### Try it

Run `alembic history` and `alembic current`. Then in `psql` run `select * from alembic_version;` and match the ID to a file in `migrations/versions/`.

### Check yourself

1. Why can't we just edit the database by hand on the server?
2. What does `alembic upgrade head` do if you run it twice?
3. Where would a leaked database password end up if it were written in `main.py`?

---

## Stage 3: Click tracking and stats

### Analogy

A turnstile with a counter at a museum door. Every time someone walks through, it clicks and writes down the time and which door they came from. At the end of the day the manager asks "how many people, per day, from where?" and gets a summary without having to re-read every single entry.

### What

- Every redirect records a **click**: time, referrer (the page they came from), browser.
- `GET /links/{code}/stats` returns total clicks, clicks per day, and the top referrers.

### How

**A second table** (`app/models.py`, class `Click`):

```python
link_id: Mapped[int] = mapped_column(ForeignKey("links.id", ondelete="CASCADE"), index=True)
```

A **foreign key** is a promise: "this number must match an `id` that exists in `links`". `ondelete="CASCADE"` means that if a link is deleted, its clicks go with it. One link has many clicks: a **one-to-many** relationship.

**The stats queries** (`link_stats` in `app/main.py`) use **aggregation**. In plain SQL:

```sql
-- total
SELECT count(id) FROM clicks WHERE link_id = 5;

-- per day
SELECT date(clicked_at), count(id)
FROM clicks WHERE link_id = 5
GROUP BY date(clicked_at) ORDER BY 1;

-- top referrers
SELECT referrer, count(id) AS n
FROM clicks WHERE link_id = 5 AND referrer IS NOT NULL
GROUP BY referrer ORDER BY n DESC LIMIT 5;
```

`GROUP BY` collapses many rows into one per group; `count` tallies each group. The SQLAlchemy code in `link_stats` is the same three queries written in Python.

### Why

| Decision | The problem it solves |
|---|---|
| Separate `clicks` table | You can't store "all clicks" inside one link row. Each click has its own time and referrer, so it must be its own row. |
| Foreign key | Stops "orphan" clicks pointing at links that don't exist, and keeps the data trustworthy. |
| Indexes on `link_id` and `clicked_at` | Stats always filter by `link_id` and group by time. Without indexes this gets slower as clicks grow into the millions. |
| Aggregate in SQL, not Python | The database is built for this. Pulling a million rows into Python just to count them is slow and wasteful. |

### Try it

Open a short link five times, then call its `/stats`. In `psql` run `select * from clicks;` and see your five rows. Run the `GROUP BY` query by hand and compare.

### Check yourself

1. What does `GROUP BY` do, in your own words?
2. Why are clicks a separate table and not a column on `links`?
3. What would happen to the clicks if a link were deleted, and what setting decides that?

---

## Stage 4: Accounts, login and API keys

### Analogy

A hotel. **Registering** is checking in at the desk. **Logging in** gets you a keycard (the **JWT**) that works for an hour, then expires. An **API key** is a permanent key you hand to a robot (a script), which you can take back at any time. **Ownership** is that your keycard opens only *your* room, never the one next door.

Two words people mix up:

- **Authentication**: *who are you?* (proving identity)
- **Authorization**: *what are you allowed to do?* (permissions)

### What

- `POST /auth/register`, `POST /auth/login` (returns a JWT), `GET /auth/me`.
- `POST/GET/DELETE /api-keys` to create, list and revoke keys.
- Each link now has an **owner**. Creating, listing and viewing stats need you to be logged in, and you only ever see your own. Redirects stay public.

### How

**Passwords** (`app/security.py`): hashed with **Argon2**. The database stores `$argon2id$...`, never the password.

**JWT** (`create_access_token`, `decode_access_token`): a token with three parts, `header.payload.signature`. The payload says "user 7, expires at 14:30". The signature is made with `SECRET_KEY`, so nobody can change the payload without invalidating it. The server stores nothing about your login: it just checks the signature and the expiry. That is called **stateless**.

**API keys** (`new_api_key`): `sk_` plus 32 random bytes. We show it **once**, and store only its SHA-256 **hash**. To check a key, hash what the caller sent and look for a match.

**Who is calling?** (`app/deps.py`, `get_current_user`): a *dependency* that every protected route asks for. It looks for `X-API-Key` first, then `Authorization: Bearer ...`, and raises 401 if neither works.

**Ownership** (`app/main.py`): queries filter on `Link.owner_id == user.id`. Another user's link simply isn't found.

### Why

| Decision | The problem it solves |
|---|---|
| Hash passwords (Argon2) | If the database leaks, attackers get hashes, not passwords. **Hashing is one-way** (you can't reverse it), unlike encryption. Argon2 is deliberately slow and memory-hungry so guessing millions of passwords is expensive. |
| JWT with an expiry | A stolen token stops working after an hour. No server-side session storage needed. |
| JWT is *signed*, not *secret* | Anyone can read the payload (never put secrets in it). They just can't forge or alter it. |
| API keys hashed with SHA-256 | A key is long and random, so it can't be guessed the way a password can, which makes a fast hash safe. Slow Argon2 would add pointless delay to every API call. |
| Show a key once | If we never store the real key, even we can't leak it. |
| Other users' links return **404**, not 403 | 403 would say "this exists but isn't yours", which leaks that the code is valid. |
| Same error for wrong password and unknown email | Different messages let an attacker discover which emails have accounts. The code even runs a dummy hash check for unknown emails so the *timing* doesn't give it away either. |
| Emails lowercased, `UNIQUE` in database | `A@x.com` and `a@x.com` are the same person. Duplicates give a clean **409**. |

### Try it

1. In `/docs` click **Authorize** (top right), log in, and call `POST /links`.
2. Create an API key, copy it, and run: `curl -X POST localhost:8000/links -H "X-API-Key: sk_..." -H "content-type: application/json" -d '{"long_url":"https://example.com"}'`
3. In `psql`: `select email, left(password_hash, 20) from users;`. See Argon2, not your password.
4. Paste a JWT into https://jwt.io and read its payload.

### Check yourself

1. What is the difference between authentication and authorization?
2. Why can we hash API keys with a fast hash, but must use a slow one for passwords?
3. Why does viewing someone else's stats return 404 instead of 403?
4. Can someone read the data inside a JWT? Can they change it?

---

## Stage 5: Redis cache and rate limiting

### Analogy

**Cache:** instead of walking to the filing room every time someone asks for a card, you keep the most-asked-for cards on a sticky note on your desk. Looking at the note takes a second; the filing room takes a minute.

**Rate limiting:** a bouncer with a clicker. "Five tries per minute, then wait outside."

### What

- Redirects read the link from **Redis** (fast memory) and only ask Postgres on the first visit. The response carries `X-Cache: HIT` or `MISS` so you can watch it work.
- Login, register and link creation are **rate limited**: login 5/min per IP, register 10/hour per IP, create link 60/min per user. Over the limit you get **429 Too Many Requests** and a `Retry-After` header.

### How

**Cache-aside** (`redirect` in `app/main.py`, helpers in `app/cache.py`):

```
look in Redis
  found     -> use it                     (HIT)
  not found -> read Postgres, then store it in Redis for 1 hour   (MISS)
```

The Redis key is `link:aB3x9` and the value is the link id and URL as JSON. `ex=3600` is the **TTL**: after an hour Redis forgets it automatically.

**Rate limit** (`app/ratelimit.py`), a **fixed window counter**:

```python
pipe.incr(key)                 # add 1 to this caller's counter
pipe.expire(key, window, nx=True)   # first hit starts the countdown
pipe.ttl(key)                  # how long until the counter resets
```

If the counter passes the limit, raise 429. Keys look like `rl:login:ip:127.0.0.1`.

**Fail open**: both the cache and the limiter catch `redis.RedisError`. If Redis is down, the cache is skipped and the limiter lets requests through. Redis connections also have a 0.2 second timeout, so a dead Redis can't make every request hang.

### Why

| Decision | The problem it solves |
|---|---|
| Cache redirects | Redirects are by far the most frequent request, and the answer rarely changes. Asking Postgres each time wastes its time. This is why the benchmark improved. |
| TTL | A cached entry can't live forever. If the data ever changes, stale answers eventually disappear on their own. |
| Rate-limit login | Without it, a script can try thousands of passwords per minute (**brute force**). |
| Limit per user vs per IP | Logging in has no user yet, so we use the IP. Creating links has a user, so each person gets their own allowance. |
| `expire(..., nx=True)` | Sets the countdown only on the first hit. This avoids a bug where a crash between "add 1" and "set timer" would leave a counter that never resets, blocking someone forever. |
| Fail open | Redis is a helper, not the source of truth. A helper failing shouldn't take the whole product down. |

**Honest trade-offs** (good to know for interviews):

- **Stale cache:** `PATCH` and `DELETE /links/{code}` delete the Redis key right after saving the change (`forget_link` in `app/cache.py`). Two rare cases can still serve the old URL for up to an hour: Redis is unreachable at that moment, or a redirect read the old row just before the change and cached it just after.
- **Fixed window burst:** someone can send 5 requests at 0:59 and 5 more at 1:00. A sliding window fixes this, at more complexity.
- **Behind a proxy**, every request looks like it comes from the proxy's IP. Setting `FORWARDED_ALLOW_IPS` to the proxy's address makes uvicorn use the `X-Forwarded-For` header. Trusting that header from anyone would let callers fake their IP.

### Try it

1. Open a short link twice with `curl -i localhost:8000/CODE` and compare `x-cache`.
2. Run `redis-cli get link:CODE` and `redis-cli ttl link:CODE`.
3. Send 6 wrong logins in a row and read the 429 and its `Retry-After`.
4. Stop Redis (`brew services stop redis`), open a short link. It still works. Start it again.

### Check yourself

1. What does TTL do and why do we need it?
2. Why does the app keep working when Redis is down, and is that always the right choice?
3. Why is the login limit per IP but link creation limit per user?

---

## Stage 6: The background worker

### Analogy

A restaurant. The waiter takes your order and hands the ticket to the kitchen rail, then goes straight back to serve you. He doesn't cook. The cook takes tickets off the rail and cooks several at once. If the cook is on a break, tickets pile up but none are lost, and when the cook returns they get cooked.

### What

Before, every redirect wrote a click to Postgres *before* answering. Now the redirect drops a "click happened" note onto a **queue** in Redis and answers immediately. A separate program, the **worker**, empties the queue into Postgres in batches.

### How

**Producer** (`app/clicks.py`, `record_click`): `XADD` adds the note to a Redis **stream** called `clicks`. If Redis is down, it falls back to saving the click directly to Postgres.

**Consumer** (`app/worker.py`), a loop that runs forever (`python -m app.worker`):

1. `XREADGROUP`: take up to 200 notes (waiting up to 2 seconds if none).
2. Insert them all into Postgres in one go.
3. Only then `XACK` (acknowledge) and delete them from the queue.

Key details:

- **Consumer group** (`click-writers`): Redis tracks which notes each worker has taken but not acknowledged, so you could run several workers safely.
- **Acknowledge after saving**: if the worker crashes mid-way, its notes stay unacknowledged. A restarted worker has a new name, so rereading its own list is not enough: `reclaim` uses `XAUTOCLAIM` to take over any note left unacknowledged for 60 seconds (checked every 30).
- **Reconnect loop**: if Redis restarts, the worker logs "unavailable, retrying" and carries on instead of crashing.
- **Bad notes**: a click for a deleted link would fail the whole batch forever. So on error the worker retries one-by-one, drops only the bad one, and moves on. This covers both a missing link and a value too long for its column. The redirect also cuts long referrers to fit.

### Why

| Decision | The problem it solves |
|---|---|
| Queue + worker | A database write on every redirect makes users wait and caps your speed at Postgres's write speed. Moving it off the fast path makes redirects quick and smooths out traffic spikes. |
| Batching | One insert of 200 rows is far cheaper than 200 separate inserts. |
| Acknowledge *after* saving | The guarantee is "never lose a click". The cost is that a crash between saving and acknowledging could save a click twice (**at-least-once** delivery). Counting a click twice in a rare crash is a better failure than losing it. |
| Fallback when Redis is down | Click tracking is nice to have; redirecting is the product. |
| Separate process | The worker can be restarted, scaled or paused independently of the web server. |

**Trade-off to know:** stats are now **eventually consistent**. A click shows up a second or two after it happens, not instantly. That is a deliberate exchange: slightly stale stats for much faster redirects.

### Try it

1. Stop the worker. Open a short link 5 times. `redis-cli xlen clicks` shows `5`, and `/stats` shows `0`.
2. Start the worker (`.venv/bin/python -m app.worker`). Within seconds `xlen` drops to `0` and `/stats` shows `5`. Nothing was lost.

### Check yourself

1. Why do we acknowledge *after* saving to Postgres, not before?
2. What does "eventually consistent" mean for the stats page?
3. What happens to a click if the worker is down for an hour?

---

## Stage 7: Tests, Docker and CI

### Analogy

**Tests** are a pre-flight checklist. A pilot who "feels fine" still checks every item, every flight. **Docker** is a shipping container: the app and everything it needs, sealed, so it runs the same anywhere. **CI** is a robot inspector who runs the checklist on every change you push.

### What

- **35 automatic tests** covering signup, login, ownership, link edits and deletes, worker crash recovery, the health check, API keys, validation, redirects, cache, rate limits, the click queue and worker, and the "Redis is down" cases.
- A **Dockerfile** and **docker-compose.yml** to run the whole stack with one command.
- A **GitHub Actions** workflow that runs the tests on every push. It passes.

### How

**Tests** (`tests/`, run with `pytest`):

- A test calls the real API in-process with `TestClient` and checks the response.
- **Fixtures** (`tests/conftest.py`) set up the world: a clean test database, a clean Redis, helper functions like `make_user`. Before every test the tables are emptied.
- **Safety rail:** the test setup refuses to run unless the database name ends in `_test` and Redis isn't db 0, so tests can never wipe your real data.
- The test database is built with the **real migrations**, so migrations get tested too.
- **Simulating failure** uses `monkeypatch`: replace a Redis function with one that raises an error, then check the app still works.
- Passwords in tests are generated fresh each run (`tests/constants.py`), so no password literal sits in the repo.

**Docker:** the `Dockerfile` describes one image (Python, install requirements, copy code). `docker-compose.yml` starts five pieces together: Postgres, Redis, a one-time migration job, the API, and the worker.

**CI** (`.github/workflows/ci.yml`): GitHub starts Postgres and Redis containers, installs dependencies, runs `pytest`.

### Why

| Decision | The problem it solves |
|---|---|
| Automated tests | Without them, every change risks silently breaking something, and you find out from users. With them you can refactor with confidence. |
| Test the *failures*, not just success | Real systems fail in the awkward ways (Redis down, duplicate email, expired token). Those are the bugs that hurt. |
| Separate test database | Tests delete data. Never point them at data you care about. |
| "Make the test fail on purpose" check | A test that can't fail proves nothing. I broke the ownership check deliberately and confirmed the right test went red. Try this yourself on anything you write. |
| Docker | "It works on my machine" stops mattering. The environment is part of the code. |
| CI | The checklist runs even when you forget. Broken code is caught before it merges. |

**Note:** the Compose setup has been tested locally: all services start, and redirects and the worker work. CI runs the tests, and a second job starts the Compose stack and runs `scripts/smoke_test.py` against it.

### Try it

1. `.venv/bin/python -m pytest -v` and read the test names. They document the behaviour.
2. In `app/main.py`, delete `Link.owner_id == user.id` from the stats query. Run the tests and see which one fails. Put it back.
3. Look at the green check on your GitHub repo's latest commit.

### Check yourself

1. Why do tests use a different database from the one you develop with?
2. What is the point of making a test fail on purpose?
3. What does CI give you that running tests yourself doesn't?

---

## Stage 8: Benchmarks and the diagram

### Analogy

Measuring before and after a diet. If you don't measure, "it feels faster" is just a feeling, and on a resume it is worth nothing. A number is a fact.

### What

- Measured how fast one redirect runs in Stage 3 versus now.
- Drew the architecture diagram and put it, with the results and caveats, in the README.

### How

The tool is **ApacheBench** (`ab`): `ab -n 5000 -c 50 URL` sends 5,000 requests, 50 at a time. I ran the old code (Stage 3) and the new code with the same setup, three runs each:

| | Requests per second | p50 | p99 |
|---|---|---|---|
| Stage 3 | about 1,080 | 39 ms | about 127 ms |
| Now | about 3,200 to 3,700 | 13 to 16 ms | 22 to 30 ms |

**Reading the numbers:**

- **Requests per second (throughput):** how many the server can finish each second. Higher is better.
- **p50 (median):** half of requests were faster than this.
- **p99:** 99% were faster. It is the experience of your *unluckiest* 1 in 100 users. Averages hide those; percentiles show them.

**A correctness check** is just as important as speed: after 31,000+ requests the database had exactly one click per request and the queue was empty. Fast but wrong would be a failure.

### Why

| Decision | The problem it solves |
|---|---|
| Measure before and after | "I optimised it" is a claim; "3.3x throughput, p99 down by about 4x" is evidence. |
| Show percentiles, not just averages | Users feel the slow requests, not the average. |
| Write the caveats | One laptop, one worker, one hot link. An honest "this is a relative comparison" is more credible than an inflated claim, and interviewers probe exactly this. |
| Verify the clicks | A speed-up that loses data is a bug, not an optimisation. |

### Try it

Start the API and worker, create a link, then run `ab -n 2000 -c 20 http://127.0.0.1:8000/CODE`. Compare against the table. Your numbers will differ; that is normal.

### Check yourself

1. Why is p99 more honest than the average?
2. Name two reasons the benchmark can't be treated as a capacity claim.
3. Why did we also count the clicks after the benchmark?

---

## Quiz

Try without scrolling down. Answers follow.

1. A user opens a short link. List the steps from request to redirect, in order.
2. Name one thing a database `unique` constraint guarantees that Python code alone cannot.
3. What is the difference between hashing and encrypting?
4. Is a JWT secret? What stops people editing it?
5. Why 302 and not 301?
6. What does fail-open mean, and where does this project use it?
7. Why are clicks written by a worker and not by the redirect?
8. What could cause a click to be counted twice? Why do we accept that?
9. What is a migration, in one sentence?
10. Why should a test be able to fail?

### Answers

1. Request arrives, check Redis (hit or miss, on a miss read Postgres and cache it), queue a click note, answer 302 with the long URL. The worker saves the click later.
2. That two requests happening at the same instant cannot both insert the same value. Python checks can race; the database serialises them.
3. Hashing is one-way (can't be reversed), used for passwords. Encrypting is two-way (can be decrypted with a key).
4. No: the payload is readable by anyone. It is *signed*, so altering it breaks the signature and the server rejects it.
5. 301 is cached by browsers as permanent, so they'd skip us and we'd miss clicks. 302 means ask every time.
6. If a helper (Redis) fails, keep working instead of erroring. Cache lookups, rate limiting and click queueing all do this.
7. To keep the redirect fast and independent of database write speed.
8. A worker crash after saving but before acknowledging, so the note is delivered again. We accept it because losing a click is worse than occasionally double-counting one.
9. A small versioned file describing one change to the database structure, applied in order.
10. A test that cannot fail proves nothing. If it passes whether or not the code is right, it protects you from nothing.

---

## Glossary

| Term | Plain meaning |
|---|---|
| API | A set of URLs a program can call to get things done |
| Endpoint / route | One URL + method, like `POST /links` |
| HTTP status code | A number saying how it went: 2xx ok, 3xx redirect, 4xx you made a mistake, 5xx we did |
| Schema (Pydantic) | A description of the shape of data, used to check it |
| ORM | Lets you use Python classes instead of writing SQL by hand; it writes the SQL underneath |
| Session | A workspace with the database; changes are saved on `commit` |
| Transaction | A group of changes that all succeed or all get undone |
| Index | A sorted lookup structure that makes searching fast |
| Foreign key | A column that must match an existing row in another table |
| Migration | A versioned change to the database structure |
| Dependency (`Depends`) | A helper FastAPI runs for you and passes into your function |
| Hash | A one-way fingerprint of data |
| JWT | A signed token proving who you are, with an expiry |
| Cache | A fast copy of data you recently needed |
| TTL | How long before a cached item expires |
| Rate limit | A cap on how often someone may do something |
| Queue | A line of jobs waiting to be done by a worker |
| Eventual consistency | Data is correct *soon*, not instantly |
| Fail open | When a helper breaks, carry on instead of failing |
| CI | A robot that runs your checks on every push |
| p50 / p99 | The typical (median) and the near-worst-case response time |
