# Monitoring, Alerting & GitHub Actions CI

## 1. Prometheus Metrics & Exporters

### FastAPI `/metrics` ([../roll-backend/app/core/metrics.py](../roll-backend/app/core/metrics.py))
`roll-backend` exposes an internal Prometheus endpoint at `GET /metrics` (excluded from the public OpenAPI schema and blocked at public Nginx):

| Metric | Type | Labels | Description |
| --- | --- | --- | --- |
| `freelancebase_http_requests_total` | Counter | `method`, `path`, `status` | Total HTTP requests (matched route templates; unmatched paths grouped as `unmatched`) |
| `freelancebase_http_request_duration_seconds` | Histogram | `method`, `path` | Request latency distribution (`5ms` to `5s` buckets) |
| `freelancebase_ws_active_connections` | Gauge (`livesum`) | — | Currently open WebSocket room connections |
| `freelancebase_sse_active_subscribers` | Gauge (`livesum`) | — | Currently open `/api/notifications/stream` SSE clients |
| `freelancebase_cache_hits_total` | Counter | `namespace` | Cache-aside hits (`open_jobs`, `job`, `profile`, `dashboard`, `notif`, `sitemap`, `user`, `other`) |
| `freelancebase_cache_misses_total` | Counter | `namespace` | Cache-aside misses triggering DB loads |
| `freelancebase_cache_coalesced_total` | Counter | `namespace` | Duplicate concurrent misses coalesced via singleflight |

- **Multi-worker support:** Setting `PROMETHEUS_MULTIPROC_DIR` (configured automatically on `roll-backend-api` in [../k8s/roll-backend.yaml](../k8s/roll-backend.yaml)) aggregates metrics across all `--workers N` Uvicorn worker processes on a pod.
- **Public edge protection ([../nginx/nginx.conf](../nginx/nginx.conf)):** `location = /metrics` returns **`403`** publicly, and `location = /nginx_status` is restricted to `127.0.0.1` and private RFC1918 container/cluster subnets for `nginx-exporter`.

---

## 2. Running Monitoring Locally (`docker compose --profile monitoring`)

Default `docker compose up --build` keeps monitoring off so local stacks stay lightweight. To launch Prometheus, Grafana, and exporters:

```bash
docker compose --profile monitoring up --build
```

- **Prometheus (`http://localhost:9090`):** scrapes `roll-backend:8000/metrics`, `postgres-exporter:9187`, `redis-exporter:9121`, and `nginx-exporter:9113` ([../monitoring/prometheus.yml](../monitoring/prometheus.yml)), and evaluates alert rules in [../monitoring/alerts.yml](../monitoring/alerts.yml) (`BackendTargetDown`, `BackendHighErrorRate`, `BackendHighLatencyP95`, `CacheLowHitRatio`, `PostgresHighConnections`, `RedisHighMemoryUsage`).
- **Grafana (`http://localhost:3001`, default `admin` / `admin`):** pre-provisions the Prometheus datasource and loads the **FreelanceBase Overview** dashboard ([../monitoring/grafana/dashboards/freelancebase-overview.json](../monitoring/grafana/dashboards/freelancebase-overview.json)).

---

## 3. Kubernetes Monitoring ([../k8s/monitoring.yaml](../k8s/monitoring.yaml))

- `roll-backend-api` and `roll-backend-ws` Services/Pods include `prometheus.io/scrape: "true"`, `prometheus.io/path: "/metrics"`, and `prometheus.io/port: "8000"` annotations.
- [../k8s/monitoring.yaml](../k8s/monitoring.yaml) deploys `postgres-exporter`, `redis-exporter`, `prometheus` (Kubernetes pod annotation autodiscovery + alert rules), and `grafana` inside the `freelancebase` namespace.
- If your cluster runs Prometheus Operator, apply [../k8s/servicemonitor.example.yaml](../k8s/servicemonitor.example.yaml) separately.

---

## 4. GitHub Actions CI Workflows

1. **[../.github/workflows/build_check.yml](../.github/workflows/build_check.yml):**
   - **`backend`**: installs with `uv sync --frozen`, verifies PostgreSQL default config (`Settings(_env_file=None)`), compiles `scripts/ci_e2e.py`, and runs `uv run pytest -v`.
   - **`frontend`**: runs `bun install --frozen-lockfile`, `bun run scripts/check-budget.ts`, `bunx tsc --noEmit`, `bun run build`, and `bun run lint`.
   - **`infra-and-docs`**: validates `docker compose config --quiet` (default & `--profile monitoring`), parses all Kubernetes + monitoring YAML and Grafana dashboard JSON files, checks `kustomization.yaml` resource paths, and verifies all Markdown links in `README.md`, `k8s/README.md`, `loadtest/README.md`, and `docs/*.md`.
2. **[../.github/workflows/fullstack_e2e.yml](../.github/workflows/fullstack_e2e.yml):**
   - **`postgres-redis-e2e`**: starts real `postgres:16-alpine` and `redis:7-alpine` service containers, boots multi-worker FastAPI (`--workers 2` with `PROMETHEUS_MULTIPROC_DIR`) + Next.js (`bun run start`), and runs [../roll-backend/scripts/ci_e2e.py](../roll-backend/scripts/ci_e2e.py) (PostgreSQL `pg_trgm` GIN indexes, `/metrics`, `/sitemap.xml`, auth/onboarding, CSRF `403` defense, job search, proposal accept locking, SSE notifications, WebSocket chat, completion confirmation, and GDPR export/erasure).
   - **`docker-compose-nginx-smoke`**: boots the full Compose stack (`docker compose up -d --build`), validates `nginx -t`, asserts public `/metrics` returns `403` while internal `:8000/metrics` returns `200`, checks `/nginx-health`, `/health`, `/`, `/api/jobs/open`, and `/sitemap.xml`, and tears down cleanly.
