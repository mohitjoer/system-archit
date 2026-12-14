# How FreelanceBase Works End-to-End

## 1. Startup Sequence

### Docker Compose (`docker compose up --build`)
Defined in [../docker-compose.yml](../docker-compose.yml):

1. **`postgres` (`postgres:16-alpine`, port `5432`) & `redis` (`redis:7-alpine`, port `6379`) start first.**
   - Postgres runs with `max_connections=200` and persists to the `postgres_data` volume (`pg_isready` healthcheck).
   - Redis runs with `--appendonly yes` (`redis-cli ping` healthcheck).
2. **`roll-backend` (FastAPI, port `8000`) starts after Postgres and Redis pass healthchecks.**
   - Connects with `DATABASE_URL=postgresql+asyncpg://postgres:postgres@postgres:5432/freelancebase` and `REDIS_URL=redis://redis:6379/0`.
   - Runs `lifespan()` in [../roll-backend/app/main.py](../roll-backend/app/main.py):
     1. `init_db()` ([../roll-backend/app/core/db.py](../roll-backend/app/core/db.py)) creates missing SQLAlchemy tables, enables the `pg_trgm` PostgreSQL extension, and creates GIN trigram indexes (`ix_jobs_title_trgm`, `ix_jobs_desc_trgm`, `ix_jobs_cat_trgm`) on `jobs`.
     2. `cache.init()` ([../roll-backend/app/core/cache.py](../roll-backend/app/core/cache.py)) connects to Redis (or falls back to an in-memory store if Redis is unreachable) and starts a background `_reaper_loop()` every `15s` to purge expired memory entries.
     3. `room_manager.start_pubsub()` ([../roll-backend/app/services/room_service.py](../roll-backend/app/services/room_service.py)) starts listening for cross-worker/cross-pod WebSocket chat broadcasts.
3. **`main-frontend` (Next.js 16, port `3000`) starts after `roll-backend` passes `GET /health`.**
   - Uses `BACKEND_URL=http://roll-backend:8000` for Server Components and empty `NEXT_PUBLIC_API_URL` / `NEXT_PUBLIC_WS_URL` so browser requests go to the same origin (`http://localhost`).
4. **`nginx` (`nginx:1.27-alpine`, port `80`) starts last** once both `roll-backend` and `main-frontend` are healthy.

### Local Development (`uv` + `bun`)
1. Run PostgreSQL 16 (and optionally Redis 7): `docker compose up -d postgres redis`.
2. Start backend: `cd roll-backend && cp .env.example .env && uv sync && uv run uvicorn app.main:app --reload --port 8000`.
3. Start frontend: `cd main-frontend && cp .env.example .env.local && bun install && bun run dev`.

---

## 2. HTTP & SSR Request Routing

- **Behind Nginx (Docker Compose on `:80` or Kubernetes Ingress):** Nginx terminates incoming traffic and routes `/api/*`, `/ws/*`, and `/health` directly to `roll-backend`, while `/` and `/_next/static/*` go to `main-frontend`.
- **Direct local dev (`http://localhost:3000` without Nginx):**
  - Browser `/api/*` requests hit Next.js catch-all route [../main-frontend/src/app/api/[...path]/route.ts](../main-frontend/src/app/api/[...path]/route.ts), which forwards method, headers, body, and `Set-Cookie` headers to `BACKEND_URL` (`http://127.0.0.1:8000`).
  - Next.js Server Components call FastAPI via `backendFetch()` ([../main-frontend/src/lib/backend.ts](../main-frontend/src/lib/backend.ts)), forwarding the user's `cookie` header so SSR renders authenticated pages.
  - Browser WebSockets connect directly to `NEXT_PUBLIC_WS_URL` (`ws://localhost:8000/ws/room/{roomId}`).

---

## 3. Database, Caching (`60s` Ceiling) & Write Safety

- **Primary vs Read Replica ([../roll-backend/app/core/db.py](../roll-backend/app/core/db.py)):**
  - `get_db()` uses `DATABASE_URL` (primary read/write pool).
  - `get_read_db()` uses `READ_DATABASE_URL` when configured (for read replicas like `postgres-replica` in Kubernetes), or falls back to `DATABASE_URL`.
  - When `DB_PGBOUNCER=true`, `asyncpg` disables prepared statement caching (`statement_cache_size=0`) so PgBouncer transaction pooling works cleanly.
- **Cache-Aside + Singleflight + `60s` Reaper ([../roll-backend/app/core/cache.py](../roll-backend/app/core/cache.py)):**
  - Read endpoints (open jobs list, job details, profiles, dashboard, notifications, sitemap data) check Redis/in-memory cache first.
  - `_clamp_ttl()` caps every cache entry lifetime at `CACHE_MAX_TTL_SECONDS` (`60` seconds by default) so stale/unused cache frees up automatically within 60s.
  - `_inflight` singleflight coalescing ensures concurrent cache misses for the same key run only **1** database query instead of stamping the DB.
  - Mutations bump version counters / invalidate keys immediately.
- **Search & Concurrency:**
  - Open jobs search (`jobs_service.py`) uses `pg_trgm` GIN indexes + keyset cursor pagination.
  - Proposal acceptance (`proposals.py`) and job completion confirmation (`jobs.py`) acquire `SELECT ... FOR UPDATE` row locks so concurrent clicks cannot double-accept or double-complete a job.

---

## 4. Real-Time Chat & Notifications

- **WebSocket Chat (`/ws/room/{room_id}`):**
  1. Client verifies room access and obtains a signed 2-hour token from `/api/room/{room_id}/socket-token`.
  2. Browser connects to `/ws/room/{room_id}` (`ChatRoom.tsx`).
  3. Sent messages are encrypted with AES-256-GCM, saved to PostgreSQL, and published over Redis Pub/Sub (`room_manager`) so every worker/pod delivers them to active participants.
- **SSE Notifications (`GET /api/notifications/stream`):**
  - `NotificationBell` holds an open Server-Sent Events stream instead of polling every 60s; proposal/job actions push live notification events through Redis Pub/Sub.

---

## 5. Graceful Shutdown

When FastAPI receives `SIGTERM` / `SIGINT`, `lifespan()` cleans up in reverse order:
1. `room_manager.stop_pubsub()` closes Pub/Sub subscriptions.
2. `cache.close()` cancels the reaper task and closes the Redis connection.
3. `close_db()` disposes both the read-replica and primary SQLAlchemy connection pools.
