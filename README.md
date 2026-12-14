# FreelanceBase

> A modern freelance marketplace connecting clients with skilled freelancers — secure job postings, encrypted user data, real-time WebSocket chat, SSE notifications, and horizontal Kubernetes scaling on PostgreSQL + Redis.

[![Next.js](https://img.shields.io/badge/Next.js-16-black)](https://nextjs.org/) [![React](https://img.shields.io/badge/React-19-61dafb)](https://react.dev/) [![TypeScript](https://img.shields.io/badge/TypeScript-strict-blue)](https://www.typescriptlang.org/) [![FastAPI](https://img.shields.io/badge/FastAPI-Python-009688)](https://fastapi.tiangolo.com/) [![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-336791)](https://www.postgresql.org/) [![Redis](https://img.shields.io/badge/Redis-7-dc382d)](https://redis.io/) [![TailwindCSS](https://img.shields.io/badge/TailwindCSS-4-38bdf8)](https://tailwindcss.com/) [![Bun](https://img.shields.io/badge/Bun-1.0+-000000)](https://bun.sh/)

A full-stack platform for clients and freelancers to find, manage, and deliver projects with confidence.

## Table of Contents

- [About](#about)
- [Features](#-features)
- [Tech Stack](#%EF%B8%8F-technology-stack)
- [Project Structure](#-project-structure)
- [Quick Start](#-quick-start)
- [Docker Compose (PostgreSQL + Redis + Nginx)](#-docker-compose-postgresql--redis--nginx)
- [Kubernetes & Load Testing](#-kubernetes--load-testing)
- [Scripts](#scripts)
- [Architecture & Security Notes](#architecture--security-notes)
- [Scaling & VM Sizing](#scaling--vm-sizing)
- [Code Quality](#code-quality)
- [Contributing](#contributing)
- [Security](#security)
- [License](#license)

## About

FreelanceBase is a split-stack freelance marketplace composed of a Next.js 16 frontend (`main-frontend/`), a FastAPI backend (`roll-backend/`), an Nginx reverse proxy (`nginx/`), and Kubernetes deployment manifests (`k8s/`) backed by **PostgreSQL 16** and **Redis 7**.

Deep-dive architecture guides and operational Q&As live in [docs/README.md](docs/README.md).

## ✨ Features

- **Authentication & RBAC:** HTTP-only JWT cookie (`fb_session`), async `bcrypt` password hashing, Client/Freelancer roles, per-IP/route rate limiting, and CSRF `Origin` checks.
- **Encryption & Data Protection:** AES-256-GCM field-level encryption (`DATA_ENCRYPTION_KEY` via HKDF-SHA256), HMAC-SHA256 blind-indexed email lookup, and GDPR data portability/erasure endpoints (`GET /api/user/export`, `DELETE /api/user/me`).
- **Job Marketplace:** post jobs, search and filter open jobs with PostgreSQL `pg_trgm` GIN indexes + keyset cursor pagination, submit proposals, track progress with `SELECT ... FOR UPDATE` row-level locking on proposal acceptance and completion confirmation.
- **Real-time Chat & Notifications:** native WebSocket chat rooms (`/ws/room/{room_id}`) backed by Redis Pub/Sub for cross-worker/pod broadcasts, plus Server-Sent Events (`/api/notifications/stream`) for real-time notifications.
- **Caching & Read Scaling:** Redis cache-aside (with automatic fallback to in-memory cache), singleflight request coalescing, a `60s` max TTL/idle reaper (`CACHE_MAX_TTL_SECONDS=60`), and optional PostgreSQL read-replica routing (`READ_DATABASE_URL`) + PgBouncer transaction pooling (`DB_PGBOUNCER=true`).
- **Reporting & Profiles:** dispute/reporting workflow, freelancer portfolio & skills, and persistent light/dark theme support.

## 🛠️ Technology Stack

- **Frontend (`main-frontend/`):** Next.js 16 (App Router), React 19, TypeScript (strict), Tailwind CSS v4, shadcn/ui + Radix
- **Backend (`roll-backend/`):** FastAPI, Python 3.12+, SQLAlchemy 2.0 (async), Pydantic v2, PyJWT, `bcrypt`, `cryptography`
- **Database:** PostgreSQL 16 via `asyncpg` (primary + optional read replicas + PgBouncer in Kubernetes; offline tests use isolated temporary SQLite via `tests/conftest.py`)
- **Cache & Pub/Sub:** Redis 7 (`redis.asyncio`) with automatic in-memory fallback and `60s` max TTL reaper
- **Proxy & Orchestration:** Nginx (`nginx/nginx.conf`), Docker Compose (`docker-compose.yml`), Kubernetes + Kustomize (`k8s/`)
- **Package managers:** Bun (frontend), `uv` (backend)

## 📂 Project Structure

```
.
├── main-frontend/              # Next.js 16 frontend (Bun)
│   ├── src/
│   │   ├── app/                # App Router pages, API proxy (/api/[...path]), ISR sitemap
│   │   ├── components/         # Reusable UI components (NotificationBell SSE, shadcn/ui)
│   │   └── lib/                # Utilities (backend fetch, session, jobs, budget, format)
│   ├── public/                 # Static assets
│   ├── scripts/                # Check scripts (check-budget.ts)
│   ├── next.config.ts
│   └── package.json
├── roll-backend/               # FastAPI backend (uv)
│   ├── app/
│   │   ├── core/               # Config, async DB/read-replica, Redis cache, AES-GCM encryption, JWT/bcrypt
│   │   ├── models/             # SQLAlchemy 2.0 models + encrypted TypeDecorators
│   │   ├── routers/            # API routers (auth, users, jobs, proposals, notifications + SSE, rooms + WS)
│   │   ├── schemas/            # Pydantic v2 request/response schemas
│   │   ├── services/           # Domain services (jobs_service keyset/cache, room_service Redis Pub/Sub)
│   │   └── main.py             # FastAPI app, CSRF Origin middleware, security headers, lifespan
│   ├── tests/                  # pytest suite
│   ├── pyproject.toml
│   └── uv.lock
├── nginx/
│   └── nginx.conf              # Reverse proxy, gzip, rate limiting, WS + SSE pass-through
├── k8s/                        # Kubernetes manifests (PostgreSQL primary+replicas, PgBouncer, Redis, HPA, Ingress, monitoring)
├── monitoring/                 # Prometheus config, alert rules, and Grafana provisioning/dashboards
├── loadtest/                   # k6 and Locust load-testing scripts
├── docs/                       # Detailed architecture, Nginx, scaling/VM sizing & auth Q&A guides
├── docker-compose.yml          # Nginx + PostgreSQL 16 + Redis 7 + roll-backend + main-frontend
├── README.md
└── AGENTS.md
```

## 🚀 Quick Start

### Prerequisites

- [Bun](https://bun.sh/docs/installation) v1.0+
- [uv](https://docs.astral.sh/uv/) (Python package manager) & Python 3.12+
- PostgreSQL 16 (local instance or via Docker)
- Redis 7 (optional for local single-process dev; recommended for production/multi-worker)

### 1. Clone the repository

```bash
git clone https://github.com/mohitjoer/freelance-web.git
cd freelance-web
```

### 2. Start PostgreSQL (and optionally Redis)

If you don't have a local PostgreSQL server running yet, you can start PostgreSQL 16 and Redis 7 with Docker:

```bash
docker compose up -d postgres redis
```

Or create the database in an existing local PostgreSQL instance:

```bash
createdb freelancebase
```

### 3. Backend setup (`roll-backend/`)

```bash
cd roll-backend
cp .env.example .env   # defaults to PostgreSQL: postgresql+asyncpg://postgres:postgres@localhost:5432/freelancebase
uv sync
uv run uvicorn app.main:app --reload --port 8000
```

The API will be available at `http://localhost:8000` (health check: `GET /health`). Tables and PostgreSQL `pg_trgm` GIN indexes are initialized automatically on startup.

### 4. Frontend setup (`main-frontend/`)

```bash
cd main-frontend
cp .env.example .env.local
bun install
bun run dev
```

The frontend will be available at `http://localhost:3000`.

### Environment variables

**`roll-backend/.env`**

```env
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/freelancebase
# Optional read-replica and PgBouncer transaction pooling:
# READ_DATABASE_URL=postgresql+asyncpg://postgres:postgres@replica:5432/freelancebase
# DB_PGBOUNCER=false

REDIS_URL=redis://localhost:6379/0
CACHE_MAX_TTL_SECONDS=60

JWT_SECRET=replace-with-a-long-random-secret
DATA_ENCRYPTION_KEY=replace-with-a-separate-32-byte-secret
ACCESS_TOKEN_EXPIRE_MINUTES=10080
AUTH_RATE_LIMIT_PER_MINUTE=60
FRONTEND_ORIGINS=http://localhost,http://localhost:3000
COOKIE_SECURE=false
```

**`main-frontend/.env.local`**

```env
BACKEND_URL=http://127.0.0.1:8000
NEXT_PUBLIC_API_URL=http://localhost:8000
NEXT_PUBLIC_WS_URL=ws://localhost:8000
```

> **Note:** `BACKEND_URL` defaults to `http://127.0.0.1:8000` if unset. `DATABASE_URL` defaults to `postgresql+asyncpg://postgres:postgres@localhost:5432/freelancebase`. Always configure strong `JWT_SECRET` and `DATA_ENCRYPTION_KEY` values outside local development.

## 🐳 Docker Compose (PostgreSQL + Redis + Nginx)

Run the full production-like stack behind Nginx on port `80`:

```bash
docker compose up --build
```

Services started:
- `nginx` (`http://localhost`) — routes `/api/*`, `/ws/*`, `/health` to `roll-backend` and `/` to `main-frontend`
- `postgres` (`postgres:16-alpine`, port `5432`) — persisted via `postgres_data` volume
- `redis` (`redis:7-alpine`, port `6379`) — cache-aside store and Pub/Sub broker
- `roll-backend` (port `8000`)
- `main-frontend` (port `3000`)

To also launch Prometheus, Grafana, and PostgreSQL/Redis/Nginx exporters (`--profile monitoring`):

```bash
docker compose --profile monitoring up --build
```

- Prometheus: `http://localhost:9090` (scrapes `roll-backend:8000/metrics`, `postgres-exporter`, `redis-exporter`, and `nginx-exporter`; public `http://localhost/metrics` returns `403`).
- Grafana: `http://localhost:3001` (pre-provisioned **FreelanceBase Overview** dashboard + alert rules in `monitoring/`).

## ☸️ Kubernetes & Load Testing

- See [k8s/README.md](k8s/README.md) for deploying to Kubernetes with PostgreSQL primary + read replicas, PgBouncer (`DB_PGBOUNCER=true`), Redis, NGINX Ingress, pod/HPA counts, and VM sizing.
- See [loadtest/README.md](loadtest/README.md) for running `k6` (`loadtest/k6_1m_rpm.js`) or `Locust` (`loadtest/locustfile.py`).

## Scripts

### Frontend (`main-frontend/`)

| Command | Description |
| --- | --- |
| `bun run dev` | Start Next.js dev server (port 3000) |
| `bun run build` | Production build (`next build`) |
| `bun run start` | Serve the production build |
| `bun run lint` | Run ESLint (`eslint .`) |
| `bun run scripts/check-budget.ts` | Verify budget formatting & range helper invariants |

### Backend (`roll-backend/`)

| Command | Description |
| --- | --- |
| `uv run uvicorn app.main:app --reload --port 8000` | Start FastAPI dev server (port 8000) |
| `uv run pytest -v` | Run backend pytest suite (uses isolated per-test temp SQLite via `tests/conftest.py`) |

## Architecture & Security Notes

- **Split architecture:** `main-frontend/` calls `roll-backend/` on the server via `BACKEND_URL` (`backendFetch()`) and proxies browser `/api/*` requests through `main-frontend/src/app/api/[...path]/route.ts` in local dev (or Nginx directly in Docker/K8s).
- **Lifecycle (Startup & Shutdown):** FastAPI `lifespan()` runs `init_db()` (creates tables + PostgreSQL `pg_trgm` GIN indexes), `cache.init()` (connects Redis or falls back to in-memory + starts the 15s reaper loop), and `room_manager.start_pubsub()`; shutdown reverses those steps and disposes primary/replica DB pools.
- **Nginx Traffic Routing ([nginx/nginx.conf](nginx/nginx.conf) & [k8s/ingress.yaml](k8s/ingress.yaml)):**
  - `/nginx-health` is answered directly by Nginx (`200 ok`); `/health` proxies to the backend.
  - `/api/notifications/stream` (SSE) disables buffering/caching (`proxy_buffering off`, `proxy_cache off`, `3600s` read timeout) so events stream immediately.
  - `/api/auth/` is rate-limited at `10r/s` (`burst=20`), and `/api/` at `100r/s` (`burst=200`), returning `429` on excess per-IP bursts.
  - `/ws/` upgrades connections to WebSocket (`proxy_buffering off`, `3600s` read/send timeouts).
  - `/_next/static/` serves with `Cache-Control: public, max-age=31536000, immutable`; `/` proxies remaining SSR/public pages to `main-frontend`.
  - In Kubernetes, `freelancebase-http-ingress` routes `/api/*`, `/health`, and `/` while `freelancebase-ws-ingress` isolates `/ws/*` and `/api/notifications/stream` onto `roll-backend-ws`.
- **Auth, 7-Day Session Persistence & CSRF:** Sign-up/sign-in issues a stateless `HS256` JWT stored in the HTTP-only `fb_session` cookie (`SameSite=Lax`, `Secure` via `COOKIE_SECURE`). Sessions use a **fixed 7-day window** (`ACCESS_TOKEN_EXPIRE_MINUTES=10080`, `max_age=604800`, surviving browser restarts across all backend pods) until expiry, explicit sign-out (`POST /api/auth/sign-out`), account deletion (`DELETE /api/user/me`), or `JWT_SECRET` rotation. State-changing cookie-authenticated requests validate `Origin`/`Referer` against `FRONTEND_ORIGINS`.
- **Encryption & Data Protection ([roll-backend/app/core/encryption.py](roll-backend/app/core/encryption.py)):** HKDF-SHA256 keys derived from `DATA_ENCRYPTION_KEY` provide AES-256-GCM field encryption (user PII, chat messages, proposals, reviews, reports) and HMAC-SHA256 blind-indexed email lookup; `GET /api/user/export` and `DELETE /api/user/me` handle GDPR export/erasure.
- **Database, Read Replicas & Concurrency ([roll-backend/app/core/db.py](roll-backend/app/core/db.py)):** Primary (`get_db`) and optional read-replica (`get_read_db` via `READ_DATABASE_URL`), `DB_PGBOUNCER=true` disables `asyncpg` prepared statement caching, `SELECT ... FOR UPDATE` prevents proposal-accept/job-completion races, and `jobs_service.py` uses `pg_trgm` GIN indexes + keyset cursor pagination.
- **Cache Management ([roll-backend/app/core/cache.py](roll-backend/app/core/cache.py)):** Cache entries are strictly bounded to `CACHE_MAX_TTL_SECONDS` (`60s`), deduplicated via singleflight locks, and evicted by a background reaper when expired/unused.
- **Real-time Chat & SSE:** Native WebSockets at `/ws/room/{room_id}` use **2-hour** signed socket tokens (`room_token_ttl_seconds=7200` from `/api/room/{room_id}/socket-token`) and fan out across workers/pods via Redis Pub/Sub. Notification updates stream over SSE (`GET /api/notifications/stream`).
- **Remote images:** `main-frontend/next.config.ts` whitelists image hosts. Add new hosts there or `next/image` will reject them.

## Scaling & VM Sizing

### Pod & Worker Model
In Kubernetes (`k8s/roll-backend.yaml`), **1 pod = 1 backend container instance**:
- **`roll-backend-api`**: **3 → 40 pods** (HPA @ 65% CPU), **4 Uvicorn workers per pod** (`12` → `160` workers total). Handles `/api/*` and `/health`.
- **`roll-backend-ws`**: **2 → 16 pods** (HPA @ 65% CPU), **1 Uvicorn worker per pod** (`2` → `16` workers total). Dedicated to `/ws/*` and `/api/notifications/stream`.
- **`main-frontend`**: **2 → 20 pods** (HPA @ 70% CPU).

### What Auto-Scales vs Fixed Replicas
- **Auto-scales in Kubernetes (HPA):** `roll-backend-api`, `roll-backend-ws`, and `main-frontend` pods scale automatically when **`metrics-server`** is installed. Adding VMs when existing nodes fill up requires your cluster's **Cluster Autoscaler / Karpenter**. Note that `roll-backend-ws` scales on CPU (65%), not idle WebSocket connection count.
- **Fixed in Kubernetes (manual/managed scaling):** `postgres` primary (`1` pod), `postgres-replica` (`2` pods), `pgbouncer` (`2` pods), and `redis` (`1` pod).
- **Docker Compose:** Fixed `1` container per service (no auto-scaling).

### VM Sizing & Throughput Guide

| Deployment Tier | Recommended VM / Node Spec | K8s Resource Totals | Expected Throughput (RPM) | Notes |
| --- | --- | --- | --- | --- |
| **Single VM (Docker Compose)** | `4 vCPU, 8 GiB RAM, 40 GiB SSD` *(min dev: 2 vCPU / 4 GiB)* | N/A | **~15k – 45k RPM** *(single 4-worker backend observed at ~41.6k–47.7k RPM on local smoke test)* | `bcrypt` auth and uncached writes reduce RPM |
| **Baseline Kubernetes** | **3 nodes** × `4 vCPU / 8 GiB RAM` (`12 vCPU / 24 GiB`) + SSD PVCs | `2.60 vCPU / 3.5 GiB` req (`17.5 vCPU / 20 GiB` limit) | **~90k – 250k RPM** *(estimated)* | Honors PodDisruptionBudgets across node reboots |
| **Max HPA Scale Target** | Autoscaled **8–12 nodes** × `8 vCPU / 16 GiB RAM` (`64–96 vCPU / 128–192 GiB`) + Edge CDN | `18.25 vCPU / 20.75 GiB` req (`123.5 vCPU / 89 GiB` limit) | **1,000,000+ RPM** *(architecture target in `loadtest/k6_1m_rpm.js`, not yet cluster-tested)* | Requires Edge CDN on static/ISR routes and bumping Redis resources (`500m`/`512Mi` default) |

## Code Quality

- Frontend verification: `cd main-frontend && bun run scripts/check-budget.ts && bun run build && bun run lint`
- Backend verification: `cd roll-backend && uv run pytest -v`
- `main-frontend/doctor.config.json` configures react-doctor scan overrides.

## Contributing

Contributions are welcome!

1. Fork the repo and create your branch from `main`
2. Make your changes and verify:
   - `cd roll-backend && uv run pytest -v`
   - `cd main-frontend && bun install --frozen-lockfile && bun run build && bun run lint`
3. Open a Pull Request with a clear description

## Security

Found a vulnerability? Please open a private security advisory or contact the maintainer directly instead of filing a public issue.

## License

Distributed under the MIT License.
