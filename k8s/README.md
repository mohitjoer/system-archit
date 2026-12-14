# Kubernetes Deployment (NGINX Ingress + PostgreSQL + PgBouncer + Redis + HPA)

## 1. Build images
```bash
docker build -t freelancebase/roll-backend:latest ./roll-backend
docker build -t freelancebase/main-frontend:latest ./main-frontend
```
*(If using kind/minikube, load the images into your cluster or push to your container registry and update image refs in `roll-backend.yaml` / `main-frontend.yaml`.)*

## 2. Create secrets
Copy `secret.example.yaml` or create the secret directly:
```bash
kubectl create namespace freelancebase --dry-run=client -o yaml | kubectl apply -f -
kubectl -n freelancebase create secret generic freelancebase-secrets \
  --from-literal=DATABASE_URL='postgresql+asyncpg://postgres:CHANGE_ME@pgbouncer.freelancebase.svc.cluster.local:5432/freelancebase' \
  --from-literal=READ_DATABASE_URL='postgresql+asyncpg://postgres:CHANGE_ME@postgres-replica.freelancebase.svc.cluster.local:5432/freelancebase' \
  --from-literal=POSTGRES_PASSWORD='CHANGE_ME' \
  --from-literal=JWT_SECRET="$(openssl rand -hex 32)" \
  --from-literal=DATA_ENCRYPTION_KEY="$(openssl rand -hex 32)"
```

## 3. Apply manifests (with NGINX Ingress Controller installed)
```bash
kubectl apply -k k8s/
```

## Architecture & Scaling
- `freelancebase-http-ingress` (NGINX Ingress): routes `/api/*` and `/health` to `roll-backend-api`, and `/` to `main-frontend` (`limit-rps: 100`, `limit-burst-multiplier: 3`).
- `freelancebase-ws-ingress` (NGINX Ingress): routes `/ws/*` and `/api/notifications/stream` (SSE) with `proxy-buffering: "off"` and `3600s` timeouts to `roll-backend-ws`.
- **PostgreSQL 16 + PgBouncer (`postgres.yaml`, `pgbouncer.yaml`):** `1` primary StatefulSet (`postgres`) with WAL replication, `2` read-replica StatefulSets (`postgres-replica` targeted by `READ_DATABASE_URL`), and `2` PgBouncer replicas (`POOL_MODE=transaction`, `DB_PGBOUNCER=true`, `MAX_CLIENT_CONN=1000`).
- **Redis 7 (`redis.yaml`):** `1` pod (`100m`/`500m` CPU, `128Mi`/`512Mi` RAM) serving as the cache-aside store (`CACHE_MAX_TTL_SECONDS=60` idle/TTL ceiling) and Pub/Sub broker for cross-pod WebSocket chat (`roll-backend-ws`) and SSE notifications. Scale Redis up before pushing toward 1M RPM.
- **Monitoring (`monitoring.yaml`, `servicemonitor.example.yaml`):** `roll-backend` exposes internal Prometheus metrics at `/metrics` (HTTP RPS/latency, active WS connections, active SSE subscribers, cache hit/miss/coalesced counters; multi-worker `PROMETHEUS_MULTIPROC_DIR` enabled on `roll-backend-api`). `monitoring.yaml` deploys `postgres-exporter`, `redis-exporter`, `prometheus` (pod annotation discovery + alerts), and `grafana`. If using Prometheus Operator, also apply `kubectl apply -f k8s/servicemonitor.example.yaml`.
- **Schema Init (`roll-backend.yaml`):** `roll-backend-api` runs an `init-db` `initContainer` on startup to ensure tables and PostgreSQL `pg_trgm` GIN indexes exist.

### Pods, Workers & Auto-Scaling (HPA)

| Component | Baseline Pods | Max Pods (HPA) | Uvicorn Workers / Pod | PDB (`minAvailable`) | Auto-Scales? |
| --- | --- | --- | --- | --- | --- |
| `roll-backend-api` | `3` | `40` (@ 65% CPU) | `4` (`12` → `160` total) | `2` | Yes (HPA) |
| `roll-backend-ws` | `2` | `16` (@ 65% CPU) | `1` (`2` → `16` total) | `1` | Yes (HPA, CPU-based) |
| `main-frontend` | `2` | `20` (@ 70% CPU) | Next.js server | `1` | Yes (HPA) |
| `postgres` / `postgres-replica` / `pgbouncer` / `redis` | `1` / `2` / `2` / `1` | Fixed | — | — | No (fixed replicas) |

- **Cluster prerequisites:** HPA requires `metrics-server`, and adding VMs under load requires Cluster Autoscaler or Karpenter.
- **Node VM sizing:**
  - **Baseline (`2.60 vCPU / 3.5 GiB` req, `17.5 vCPU / 20 GiB` limits):** `3` nodes × `4 vCPU / 8 GiB RAM` + SSD PVCs.
  - **Full HPA scale (`18.25 vCPU / 20.75 GiB` req, `123.5 vCPU / 89 GiB` limits):** autoscale up to `8–12` nodes × `8 vCPU / 16 GiB RAM` + Edge CDN for public/ISR traffic.
