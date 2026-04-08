# Avito Phone Scraper — Microservice

A microservice that scrapes phone numbers from Avito ATV listings using a
single-page, human-like interaction model to minimise bot detection.

---

## Architecture Overview

```
┌──────────────────────────────────────────────────────────┐
│                        Docker Network                     │
│                                                           │
│  ┌─────────────┐    ┌──────────────┐                     │
│  │  FastAPI    │    │    Worker    │                     │
│  │  (api:8000) │    │  (async)     │                     │
│  │             │    │              │                     │
│  │  /listings  │    │  Playwright  │                     │
│  │  /tasks     │    │  + stealth   │                     │
│  │  /debug     │    │  + OCR       │                     │
│  │  /ui        │    │  + retries   │                     │
│  └──────┬──────┘    └──────┬───────┘                     │
│         │                  │                              │
│         └────────┬──────────┘                             │
│                  │                                        │
│         ┌────────▼────────┐    ┌───────────────┐         │
│         │     Redis       │    │  PostgreSQL   │         │
│         │  (task queue)   │    │  (listings)   │         │
│         └─────────────────┘    └───────────────┘         │
└──────────────────────────────────────────────────────────┘
```

### Components

| Component | Role |
|-----------|------|
| **FastAPI (api)** | REST API + HTML dashboard + debug viewer |
| **Worker** | Consumes Redis queue. Runs full category-page sessions via Playwright. |
| **Scheduler** | APScheduler (inside API process). Re-enqueues stale listings at 00:10 UTC. |
| **Redis** | LPUSH/BRPOP task queue + daily-seen deduplication Set. |
| **PostgreSQL** | Persistent store for listings and phone numbers. |

---

## Scraping Model

### Single-page interaction (no listing navigation)

The scraper never navigates to individual listing pages. Everything happens
inside one category page session:

```
browser opens → avito.ru (warm-up) → category page
                                          │
                              wait for [data-marker="item"] cards
                                          │
                              for each card:
                                ├── find phone button
                                ├── random mouse move + hover
                                ├── count existing phone images
                                ├── click button
                                ├── wait for NEW phone image to appear
                                └── base64 decode → Tesseract OCR → phone string
```

This approach has a lower request footprint and looks much more like real
user behaviour than opening dozens of individual pages.

### Phone number extraction

Avito renders phone numbers as **base64-encoded PNG images**
(`img[data-marker="phone-image"]`), not as text. The pipeline:

1. Grab `src` attribute of the phone image element
2. Base64-decode to raw bytes
3. Open with Pillow, upscale 3× for better OCR accuracy
4. Run Tesseract with `--psm 7` (single line) + digit-only whitelist
5. Normalise result to `+7XXXXXXXXXX` format

### Rate limiting

`MAX_CLICKS_PER_IP = 2` — at most 2 phone-button clicks per browser session.
Avito correlates rapid phone reveals from the same IP as scraper behaviour.
The worker also sleeps `RATE_LIMIT_SECONDS` (default 43 s) between tasks.

### Anti-bot measures

| Layer | What it does |
|-------|-------------|
| `playwright-stealth` | Patches ~20 JS properties that headless Chrome exposes |
| `fake_useragent` | Real Chrome UA strings sampled from browser telemetry |
| Weighted viewports | 1920×1080 most likely, matching real-world distribution |
| Geolocation | Moscow coordinates, consistent with locale + timezone |
| Cookie persistence | Session cookies saved to disk, loaded on next run (returning visitor) |
| Homepage warm-up | Visits `avito.ru` root first, scrolls, then navigates to category |
| Human delays | Random mouse moves, hover before click, randomised sleep between actions |

### Block / captcha policy

On detection of hCaptcha, reCAPTCHA, or a block page title:

1. Screenshot + HTML dump saved to `/app/debug_captures/`
2. `AvitoBlockedError` raised immediately
3. Worker logs the reason and **drops the task without retrying**

No retries on block — continued requests after a 429/captcha deepen the IP ban.

---

## Quick Start

### Prerequisites
- Docker ≥ 24 and Docker Compose v2

### 1. Clone & configure

```bash
git clone <repo> avito-scraper
cd avito-scraper
cp .env.example .env
```

### 2. Build and start

```bash
docker compose up --build
```

First build takes ~3–5 minutes (downloads Playwright Chromium image).

### 3. Verify

```
Dashboard:     http://localhost:8000/
API docs:      http://localhost:8000/docs
Debug viewer:  http://localhost:8000/debug/captures
Health:        http://localhost:8000/health
```

---

## Local Development

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# Postgres + Redis via Docker:
docker compose up postgres redis -d

# API
uvicorn app.main:app --reload --port 8000

# Worker (separate terminal)
python -m app.worker_main
```

---

## API Reference

### Trigger a category scrape

```bash
# Enqueue the default category URL
POST /tasks/refresh-category

# Custom URL
POST /tasks/refresh-category?category_url=https://www.avito.ru/moskva/...

# Force re-scrape (clears daily deduplication first)
POST /tasks/refresh-all
```

### Enqueue manually

```bash
curl -X POST http://localhost:8000/tasks/enqueue \
  -H "Content-Type: application/json" \
  -d '{"category_url": "https://www.avito.ru/moskva/mototsikly_i_mototehnika/kvadrotsikly"}'
```

### Queue depth

```bash
curl http://localhost:8000/tasks/status
# {"queue_length": 1}
```

### Listings

```bash
# All listings (paginated)
curl "http://localhost:8000/listings/?limit=20&offset=0"

# Only listings with phone numbers
curl http://localhost:8000/listings/phones

# Single listing
curl http://localhost:8000/listings/7
```

### Health

```bash
curl http://localhost:8000/health
# {"status": "ok", "queue_length": 0}
```

---

## Debug UI

Every Playwright page visit saves a screenshot (PNG) and full HTML source.

| URL | Description |
|-----|-------------|
| `/debug/captures` | Card gallery of all captures, filterable by name |
| `/debug/captures/{stem}` | Side-by-side screenshot + HTML source viewer |
| `/debug/screenshot/{stem}` | Raw PNG |
| `/debug/html/{stem}` | Raw HTML the browser received |

Captures are named with a timestamp + label, e.g.:
- `100816_category_loaded_55d2172f` — page on first load
- `100831_BLOCKED_55d2172f` — captcha/block detected
- `101200_item3_after_click_...` — state after clicking phone button on card 3

---

## Database Schema

```sql
CREATE TABLE listings (
    id              SERIAL PRIMARY KEY,
    url             VARCHAR(2048) UNIQUE NOT NULL,
    title           TEXT,
    phone_number    VARCHAR(64),
    last_fetched_at TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    fail_count      INTEGER NOT NULL DEFAULT 0
);
```

---

## Configuration

| Variable | Default | Description |
|----------|---------|-------------|
| `DATABASE_URL` | `postgresql+asyncpg://avito:avito@postgres:5432/avito` | Postgres DSN |
| `REDIS_URL` | `redis://redis:6379/0` | Redis DSN |
| `CATEGORY_URL` | Avito ATV Moscow URL | Target category page |
| `RATE_LIMIT_SECONDS` | `43` | Sleep between worker tasks |
| `MAX_RETRIES` | `3` | Retries on non-block failures |
| `HEADLESS` | `true` | Run Chromium headless |
| `PROXY_URL` | _(unset)_ | Optional proxy, e.g. `http://user:pass@host:port` |
| `LOG_LEVEL` | `INFO` | `DEBUG` / `INFO` / `WARNING` / `ERROR` |
| `APP_ENV` | `development` | `development` → pretty logs; `production` → JSON |

---

## Scheduler (daily refresh)

| Time (UTC) | Job |
|------------|-----|
| 00:05 | Clear the `avito:daily_seen` Redis set |
| 00:10 | Re-enqueue all listings not fetched today |

---

## Project Structure

```
app/
├── api/
│   ├── deps.py                  # FastAPI dependency injection
│   └── routes/
│       ├── listings.py          # GET /listings
│       ├── tasks.py             # POST /tasks/...
│       ├── ui.py                # HTML dashboard
│       └── debug.py             # Debug capture gallery
├── core/
│   ├── config.py                # Pydantic settings
│   ├── logging.py               # Structlog setup
│   └── redis.py                 # Redis connection pool
├── db/
│   ├── models.py                # SQLAlchemy ORM
│   ├── repository.py            # All DB queries
│   └── session.py               # Engine + session factory
├── scraper/
│   ├── browser.py               # Playwright context factory (stealth, cookies, warm-up)
│   ├── category.py              # Single-page scraper + OCR pipeline
│   ├── listing.py               # Deprecated
│   └── debug.py                 # Screenshot + HTML capture helpers
├── worker/
│   ├── queue.py                 # Redis task queue
│   └── worker.py                # Main worker loop
├── scheduler/
│   └── scheduler.py             # APScheduler daily jobs
├── main.py                      # FastAPI app factory
└── worker_main.py               # Worker entry point
alembic/                         # DB migrations
Dockerfile                       # Multi-stage: api + worker targets
docker-compose.yml
requirements.txt
.env.example
```

---

## Scaling & Improvements

**Proxy rotation** — `PROXY_URL` is wired into `browser_context()`. To add
rotation, replace the single URL with a pool and pick randomly per session.
Residential proxies (Bright Data, Oxylabs) have the best Avito pass rate.

**Multiple workers** — the Redis queue supports N consumers. Each worker
must respect `MAX_CLICKS_PER_IP` independently. Scale horizontally only
with different IPs (proxy pool), not from the same IP.

**OCR accuracy** — if Tesseract misreads digits, consider EasyOCR as a drop-in
replacement or add image preprocessing (greyscale, threshold, denoise) before
the OCR step in `_ocr_phone_image()`.

**Observability** — replace structlog with OpenTelemetry to ship traces to
Jaeger/Grafana Tempo. Add a `/metrics` Prometheus endpoint for queue depth
and phone extraction success rate.