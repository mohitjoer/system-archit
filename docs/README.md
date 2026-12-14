# FreelanceBase Documentation & Architecture Q&A

Welcome to `docs/`. This directory collects detailed architecture explanations and answers to every operational and scaling question about running **FreelanceBase**.

## Guides

| Guide | Topics Covered |
| --- | --- |
| [how-it-works.md](how-it-works.md) | Startup order, HTTP/SSR request flow, Redis `60s` cache & singleflight, PostgreSQL read replicas, `SELECT ... FOR UPDATE`, WebSockets + SSE, shutdown |
| [nginx-and-load-balancing.md](nginx-and-load-balancing.md) | Nginx route matching, SSE & WS proxy settings, rate limiting, K8s Ingress split, round-robin pod balancing, why sticky sessions aren't needed |
| [scaling-and-vm-sizing.md](scaling-and-vm-sizing.md) | Pod vs server vs Uvicorn workers, exact K8s pod counts, what auto-scales vs fixed replicas, VM specs & RPM capacity per tier, `1M RPM` design notes |
| [auth-and-sessions.md](auth-and-sessions.md) | How long users stay logged in (7 days), `fb_session` JWT cookie attributes, fixed vs sliding expiration, 2h WS room tokens, CSRF & AES-256-GCM encryption |
| [monitoring-and-ci.md](monitoring-and-ci.md) | Prometheus `/metrics`, Grafana dashboards & alerts (`--profile monitoring`), K8s monitoring manifests, and GitHub Actions CI + E2E workflows |

---

## Quick Q&A Index

- **"If I run this, how will it work?"** → See [how-it-works.md](how-it-works.md).
- **"How many backend pods will run? Is 1 pod = 1 backend server?"** → Startup runs **`5` backend pods** (`3` `roll-backend-api` with `4` Uvicorn workers each + `2` `roll-backend-ws` with `1` worker each), scaling up to **`56` backend pods** (`40` API + `16` WS). See [scaling-and-vm-sizing.md](scaling-and-vm-sizing.md).
- **"What VM specs do we need and how many requests/min can it handle?"** → Single VM (`4 vCPU / 8 GiB`): ~15k–45k RPM; Baseline K8s (`3 × 4 vCPU / 8 GiB`): ~90k–250k RPM (est.); Max HPA K8s (`8–12 × 8 vCPU / 16 GiB` + Edge CDN): designed toward `1,000,000+ RPM` (not yet cluster-tested). See [scaling-and-vm-sizing.md](scaling-and-vm-sizing.md).
- **"Will it auto-scale when more requests come?"** → App/WS/frontend pods auto-scale via Kubernetes HPA (requires `metrics-server` + Cluster Autoscaler/Karpenter for VMs). `postgres`, `postgres-replica`, `pgbouncer`, `redis`, and Docker Compose containers do not auto-scale. See [scaling-and-vm-sizing.md](scaling-and-vm-sizing.md).
- **"How does Nginx pass, serve, and divide load across backend pods?"** → Path-splits REST (`roll-backend-api`) vs WS/SSE (`roll-backend-ws`), watches Ready pod endpoints, and uses default **per-request round-robin** with no sticky sessions needed. See [nginx-and-load-balancing.md](nginx-and-load-balancing.md).
- **"How long does a logged-in user stay logged in?"** → **7 days** (`ACCESS_TOKEN_EXPIRE_MINUTES=10080`, `max_age=604800` HTTP-only `fb_session` JWT cookie, fixed window). See [auth-and-sessions.md](auth-and-sessions.md).
- **"Are we using SQLite or PostgreSQL?"** → **PostgreSQL 16** (`asyncpg`) across local `.env.example`, `config.py`, `docker-compose.yml`, and `k8s/`. Isolated per-test SQLite is only used automatically inside `roll-backend/tests/conftest.py` so `pytest` runs offline.
- **"What about monitoring & CI tests?"** → FastAPI exposes internal `/metrics` (HTTP, WS, SSE, cache hits/misses/singleflight; blocked `403` on public Nginx), with Prometheus + Grafana + Postgres/Redis/Nginx exporters via `docker compose --profile monitoring up` and `k8s/monitoring.yaml`, plus GitHub Actions workflows in `.github/workflows/`. See [monitoring-and-ci.md](monitoring-and-ci.md).
- **"Why native WebSockets + SSE instead of HTTP polling?"** → Chat rooms use native FastAPI WebSockets (`/ws/room/{room_id}`) backed by Redis Pub/Sub for instant multi-pod delivery; notification updates use Server-Sent Events (`/api/notifications/stream`) instead of 60-second client polling.
