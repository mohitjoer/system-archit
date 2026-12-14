# AGENTS.md

## Commands

### Frontend (`main-frontend/`, package manager: **Bun**)

`bun.lock` is the source of truth (CI uses `bun install --frozen-lockfile`).

```bash
cd main-frontend
bun run dev     # Next.js dev server (port 3000)
bun run build   # next build
bun run lint    # eslint .
```

### Backend (`roll-backend/`, package manager: **uv**)

```bash
cd roll-backend
uv sync                                           # install deps
uv run uvicorn app.main:app --reload --port 8000  # FastAPI dev server (port 8000)
uv run pytest -v                                  # run tests
```

Verification (both must pass): `cd roll-backend && uv run pytest -v` and `cd main-frontend && bun run build && bun run lint`. Also run `bun run scripts/check-budget.ts` in `main-frontend/` when touching budget logic.

## Environment

### Backend (`roll-backend/.env`)

- `DATABASE_URL` — SQLAlchemy async DB URL. Defaults to `postgresql+asyncpg://postgres:postgres@localhost:5432/freelancebase`.
- `READ_DATABASE_URL` — optional PostgreSQL read-replica async URL (falls back to `DATABASE_URL` when unset).
- `DB_PGBOUNCER` — set `true` when connecting through PgBouncer transaction pooling (disables `asyncpg` prepared statement caching).
- `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` / `DB_POOL_RECYCLE` — SQLAlchemy pool sizing (defaults: `20`, `20`, `1800`).
- `REDIS_URL` — optional Redis URL (falls back to in-memory cache & Pub/Sub when unset).
- `CACHE_MAX_TTL_SECONDS` — hard ceiling on cache entry lifetime/inactivity in seconds (default `60`).
- `JWT_SECRET` — secret for signing JWTs (set a real value outside local dev).
- `ACCESS_TOKEN_EXPIRE_MINUTES` — `fb_session` JWT & cookie TTL in minutes (default `10080` = 7 days, fixed window).
- `DATA_ENCRYPTION_KEY` — separate secret used via HKDF-SHA256 for AES-256-GCM field encryption and HMAC-SHA256 PII blind indexes.
- `AUTH_RATE_LIMIT_PER_MINUTE` — per-IP auth endpoint rate limit (default `60`).
- `FRONTEND_ORIGINS` — comma-separated CORS & CSRF `Origin` allowlist (default `http://localhost:3000,http://127.0.0.1:3000`).
- `COOKIE_SECURE` — set `true` when serving over HTTPS.

### Frontend (`main-frontend/.env.local`)

- `BACKEND_URL` — server-side backend base URL (defaults to `http://127.0.0.1:8000`).
- `NEXT_PUBLIC_API_URL` — client-side API base URL (e.g. `http://localhost:8000`; leave empty behind same-origin Nginx).
- `NEXT_PUBLIC_WS_URL` — client-side WebSocket base URL (e.g. `ws://localhost:8000`; leave empty behind same-origin Nginx).

## Architecture

- **Split repo:** `main-frontend/` (Next.js 16, App Router, React 19, TypeScript strict, Tailwind v4) + `roll-backend/` (FastAPI, Python 3.12+, SQLAlchemy 2.0 async, Pydantic v2), plus `nginx/` (`nginx.conf`), `k8s/` (Kubernetes manifests), `monitoring/` (Prometheus + Grafana dashboards & alerts), `loadtest/` (k6 & Locust), and `docker-compose.yml` (Nginx + PostgreSQL 16 + Redis 7 + backend + frontend, plus `--profile monitoring`).
- **Observability:** `roll-backend/app/core/metrics.py` exposes internal Prometheus `/metrics` (HTTP RPS/latency, `freelancebase_ws_active_connections`, `freelancebase_sse_active_subscribers`, `freelancebase_cache_{hits,misses,coalesced}_total`; multi-worker safe via `PROMETHEUS_MULTIPROC_DIR`). Public Nginx returns `403` on `/metrics`.
- **Frontend → backend:** server components/routes call the backend via `backendFetch()` (`main-frontend/src/lib/backend.ts`) which forwards cookies to `BACKEND_URL`. Browser `/api/*` requests go through `main-frontend/src/app/api/[...path]/route.ts` in local dev or directly to `roll-backend` behind Nginx. Client code uses `NEXT_PUBLIC_API_URL` / `NEXT_PUBLIC_WS_URL` (falling back to same-origin when unset).
- **Auth & Security:** JWT issued by the backend in an HTTP-only cookie (`fb_session`); async `bcrypt` passwords; AES-256-GCM field encryption & HMAC-SHA256 blind-indexed email (`roll-backend/app/core/encryption.py`); CSRF `Origin` middleware & security headers in `roll-backend/app/main.py`; GDPR export/delete in `roll-backend/app/routers/users.py`. Use `getUserId()` / `getSessionUser()` from `main-frontend/src/lib/session.ts` in server components/routes (`GET /api/auth/session`).
- **Database & Scaling:** SQLAlchemy async models in `roll-backend/app/models/tables.py`; primary + read-replica engines (`get_db` / `get_read_db`) in `roll-backend/app/core/db.py`. Defaults to PostgreSQL (`asyncpg`). `SELECT ... FOR UPDATE` row locking prevents double-accept/double-complete races in `roll-backend/app/routers/proposals.py` and `roll-backend/app/routers/jobs.py`. Open-jobs search uses PostgreSQL `pg_trgm` GIN indexes + keyset cursor pagination in `roll-backend/app/services/jobs_service.py`.
- **Caching & Real-time:** `roll-backend/app/core/cache.py` provides Redis cache-aside (with in-memory fallback), singleflight coalescing, `CACHE_MAX_TTL_SECONDS=60` reaper, and Pub/Sub. Native WebSocket `/ws/room/{room_id}` (`roll-backend/app/routers/rooms.py`, `roll-backend/app/services/room_service.py`, `main-frontend/src/app/room/[roomId]/ChatRoom.tsx`) and SSE notifications `/api/notifications/stream` (`roll-backend/app/routers/notifications.py`, `main-frontend/src/components/notification-bell.tsx`) fan out via Pub/Sub.
- **API surface (backend):** routers under `roll-backend/app/routers/` — `auth`, `users`, `jobs`, `proposals`, `notifications`, `rooms`.
- **UI:** shadcn/ui components live in `main-frontend/src/components/ui`; Tailwind v4.
- Path alias `@/*` → `./src/*` (within `main-frontend/`).

## Gotchas

- **Tailwind v4 ignores `tailwind.config.ts` unless `globals.css` has `@config "../../tailwind.config.ts"`.**
  That directive is load-bearing: without it the whole token set (`--ink`, `--canvas`, `--hairline`,
  `--primary`, `--surface-soft`, `--cat-*`) never generates a utility, so `text-ink` / `bg-canvas` /
  `border-hairline` silently no-op and the entire UI renders flat and unstyled. If colours ever
  "stop working" repo-wide, check that line first.
- Colour tokens defined as `hsl(var(--x))` (no `<alpha-value>`) still support `/opacity` modifiers —
  Tailwind emits a `color-mix(in oklab, ...)` fallback. Opacity works, but it is not the fast path.
- `@apply` inside `@layer utilities` cannot reference config-only utilities (e.g.
  `@apply border-hairline` throws `Cannot apply unknown utility class`). Use raw CSS in that case.
- `next.config.ts` whitelists remote image hosts (cloudinary, picsum). Add new image hosts there or `next/image` fails.
- Landing-page imagery is deliberately product-led (no stock photos). Do not reintroduce stock-photo covers.
- Category tiles link via `/jobs/open?category=<Term>` (substring match, so "design" also matches
  "Web Design"), not `?search=`. The full filter set is `?search= &category= &min= &max=
  &budgetType= &sort= &page=`.
- **Never duplicate the open-jobs query.** `main-frontend/src/lib/jobs.ts#queryOpenJobs` is the single
  implementation; both the `/jobs/open` server component and `GET /api/jobs/open` call it.
  `OpenJobsContent` is a thin URL-driven view.
- `main-frontend/src/app/sitemap.ts` uses ISR (`export const revalidate = 60`) and must NOT read `cookies()`, so CDN/Nginx can cache `/sitemap.xml`.
- `budget` is split across three fields: `budget` (number), `budgetType` (`'fixed' | 'hourly'`,
  defaults to `'fixed'` so pre-existing rows need no migration) and optional `budgetMax`. Always
  render with `formatBudget()` from `main-frontend/src/lib/budget.ts`, never `$${job.budget}`.
- Budget filters compare against `budgetCeiling` (the top of an hourly range), so a `$25-40/hr`
  job matches a "up to $40" filter.
- Run `bun run scripts/check-budget.ts` (in `main-frontend/`) after touching `src/lib/budget.ts` — it is the only self-check in the repo.
- The frontend has no direct DB access; all persistent data flows through the FastAPI backend.
- Backend DB tables and PostgreSQL `pg_trgm` GIN indexes are created on startup (`init_db()` in lifespan); `roll-backend/tests/conftest.py` overrides DB engines with an isolated per-test temp SQLite database so `pytest` runs offline without a live PostgreSQL server.
- When `DB_PGBOUNCER=true`, `roll-backend/app/core/db.py` sets `statement_cache_size=0` and `prepared_statement_cache_size=0` on `asyncpg`; keep that enabled for PgBouncer transaction pooling.

## Known tech debt

- `no-nested-card-surface` (11) — cards inside cards on dashboard/job/room pages. Needs real
  hierarchy decisions per screen, not a mechanical pass.
- `duplicate-jsx-subtree` (12) + `no-high-complexity-react-function` (3) — de-duplicate
  `jobfinshed.tsx` / `completedjob.tsx` and split `ClientDashboard`, `viewproposal` `ProposalCard`.
- `no-uniform-feature-card-grid` (3), `no-excessive-card-surfaces` (2), `no-flat-page-type-scale`,
  `no-cramped-container-padding` (3) — subjective layout preferences.
