# Market Events Service

FastAPI service that aggregates financial market events (earnings, dividends, splits) from multiple providers and exposes a unified API.


## What's being built

A service that:
- Fetches events from two external providers (simulated in `providers/`)
- Normalizes their different formats into a unified schema
- Stores in PostgreSQL with deduplication
- Caches with Redis
- Exposes a REST API

## API Spec

### `GET /api/v1/events`

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `symbols` | string | No | Comma-separated (e.g., `AAPL,MSFT`) |
| `event_type` | string | No | `earnings`, `dividend`, `economic`, `split` |
| `from_date` | string | No | YYYY-MM-DD |
| `to_date` | string | No | YYYY-MM-DD |
| `limit` | int | No | Default 50, max 500 |
| `offset` | int | No | Pagination offset |

Response:
```json
{
  "data": [
    {
      "id": "uuid",
      "symbol": "AAPL",
      "event_type": "earnings",
      "event_date": "2026-02-20",
      "title": "Q1 2026 Earnings Release",
      "details": {},
      "created_at": "2026-02-15T10:30:00Z"
    }
  ],
  "total": 150,
  "limit": 50,
  "offset": 0,
  "has_more": true
}
```

Include `X-Cache: HIT` or `X-Cache: MISS` header.

### `GET /api/v1/events/{event_id}`

Single event by ID.

### `POST /api/v1/events/sync`

```json
{
  "symbols": ["AAPL", "MSFT"],
  "force": false
}
```

Response:
```json
{
  "status": "completed",
  "symbols_synced": ["AAPL", "MSFT"],
  "symbols_skipped": [],
  "events_created": 12,
  "events_updated": 3,
  "errors": []
}
```

- `force: false` skips symbols synced in the last hour
- `force: true` always fetches fresh

### `GET /api/v1/health`

Service health with Redis/DB status.

## Providers

The `providers/` folder contains two simulated external APIs. They have different interfaces and return different data formats.

---

## Setup Instructions

### Prerequisites

- Docker + Docker Compose
- Python 3.12
- Poetry (`pip install pipx && pipx install poetry`)

### 1. Start infrastructure

```bash
docker-compose up -d
```

This starts PostgreSQL on port 5433 and Redis on port 6380.

### 2. Configure environment

```bash
cp .env.example .env
```

### 3. Install dependencies

```bash
poetry install
```

### 4. Run the service

```bash
poetry run uvicorn app.main:app --reload --port 8000
```

Database tables are created automatically on first startup.

### 5. Run tests

```bash
poetry run pytest tests/ -v
```

Tests use an in-memory SQLite database and mocked cache - no infrastructure required.

---

## Architecture Notes

### Directory Structure

```
app/
  config.py          Settings via pydantic-settings (reads .env)
  database.py        SQLAlchemy async engine and session factory
  models.py          ORM models: MarketEvent, SyncLog
  schemas.py         Pydantic request/response models
  cache.py           Redis async client with graceful error handling
  main.py            FastAPI app with lifespan (DB table creation, cleanup)
  routers/
    events.py        GET /events, GET /events/{id}, POST /events/sync
    health.py        GET /health
  services/
    normalizer.py    Provider A + B -> unified event schema
    sync.py          Fetch from providers, deduplicate, upsert to DB
    events.py        Query events from DB with filters
providers/           Simulated external APIs (not modified)
tests/
  conftest.py        Shared fixtures (in-memory DB, mocked cache)
  test_normalizer.py Unit tests for normalization logic
  test_sync.py       Tests for deduplication, upsert, cooldown
  test_api.py        Integration tests for all endpoints
```

### Key Design Decisions

**Deduplication strategy**

The unique key for an event is `(symbol, event_type, event_date)`. Both providers can return the same real-world event with different IDs. When duplicates are found:
- All `provider_event_ids` are merged so we can trace which providers contributed
- The richer `details` (more keys) is kept
- The longer `title` is preferred

Provider A returns `type: earnings` while Provider B returns `category: earnings_release`. The normalizer maps both to the canonical type `earnings`.

**Provider event type mapping**

| Provider A | Provider B | Canonical |
|---|---|---|
| earnings | earnings_release | earnings |
| dividend | dividend_payment | dividend |
| split | stock_split | split |
| - | economic_indicator | economic |

**Sync cooldown**

A `SyncLog` table records the last sync time per symbol. When `force=false`, symbols synced within the last hour are skipped. Provider fetches for all active symbols are made concurrently with `asyncio.gather`.

**Error resilience**

- Provider A (5% 5xx rate): retried up to 3 times with linear backoff
- Provider B (3% timeout): retried up to 3 times with linear backoff
- Provider B pagination: capped at 20 pages to guard against infinite loops
- Cache failures are logged as warnings but never propagate (service continues without cache)

**Caching**

- `GET /events` cache key is an MD5 of the query parameters (sorted for stability)
- `GET /events/{id}` cached by UUID
- All cache entries invalidated when a sync writes new data
- TTL: 5 minutes (configurable via `CACHE_TTL` env var)

**Assumptions**

- Events from the same symbol + type + date are considered the same real-world event regardless of provider
- The `economic` event type (Provider B only) uses the symbol from `instrument.symbol` even though economic events are macro indicators (e.g. "CPI" as the symbol)
- `SyncLog` tracks per-symbol sync time; one sync request touching multiple symbols writes a log entry per symbol
