# Backend Pods, Auto-Scaling, VM Specs & RPM Capacity

## 1. Is 1 Pod = 1 Backend Server?

**Yes conceptually.** In Kubernetes ([../k8s/roll-backend.yaml](../k8s/roll-backend.yaml)), 1 pod is 1 isolated container instance with its own cluster IP, CPU/memory limits, and port `8000`. Inside each pod:

- **`1` `roll-backend-api` Pod** = `1` container running **`4` Uvicorn worker processes** (`--workers 4`, `250m`–`2000m` CPU, `256Mi`–`1Gi` RAM) handling `/api/*` and `/health`.
- **`1` `roll-backend-ws` Pod** = `1` container running **`1` Uvicorn worker process** (`--workers 1`, `200m`–`1000m` CPU, `256Mi`–`1Gi` RAM, `terminationGracePeriodSeconds: 60`) handling `/ws/*` and `/api/notifications/stream`.

---

## 2. How Many Pods Run & What Auto-Scales?

### Kubernetes ([../k8s/](../k8s))

| Component | Baseline Pods | Max Pods (HPA) | Auto-Scale Trigger | PDB (`minAvailable`) | Auto-Scales? |
| --- | --- | --- | --- | --- | --- |
| `roll-backend-api` | **3** (`12` workers) | **40** (`160` workers) | `65%` average CPU | `2` | **Yes** (HPA) |
| `roll-backend-ws` | **2** (`2` workers) | **16** (`16` workers) | `65%` average CPU | `1` | **Yes** (HPA) |
| `main-frontend` | **2** | **20** | `70%` average CPU | `1` | **Yes** (HPA) |
| `postgres` (primary) | **1** | Fixed (`1`) | — | — | No |
| `postgres-replica` | **2** | Fixed (`2`) | — | — | No |
| `pgbouncer` | **2** | Fixed (`2`) | — | — | No |
| `redis` | **1** | Fixed (`1`) | — | — | No |

- **Total Backend Pods:** **5 pods** at baseline (`3` API + `2` WS) → up to **56 pods** at max HPA scale (`40` API + `16` WS).
- **Cluster prerequisites for auto-scaling to work:**
  1. **`metrics-server`** must be installed in Kubernetes so HPA can read CPU utilization.
  2. Adding new VMs when existing cluster nodes fill up requires a **Cluster Autoscaler** (or **Karpenter** on EKS) — HPA only creates pods, not VMs.
- **Caveat on `roll-backend-ws`:** HPA scales on **CPU (`65%`)**, not open socket count. Thousands of mostly-idle open WebSocket/SSE streams consume file descriptors and RAM more than CPU, so monitor connection counts if traffic is idle-connection heavy.

### Docker Compose ([../docker-compose.yml](../docker-compose.yml))
- Runs **1 fixed container** per service (`nginx`, `postgres`, `redis`, `roll-backend`, `main-frontend`) with **no automatic scaling**. Nginx protects the single node with per-IP rate limits (`10r/s` + `burst=20` on `/api/auth/`, `100r/s` + `burst=200` on `/api/`).

---

## 3. VM Specs & Requests Per Minute (RPM)

### Exact Kubernetes Pod Resource Sums
- **Baseline (`13` pods total):** `2.60 vCPU` & `3.5 GiB` RAM requested (`17.5 vCPU` & `20 GiB` RAM burst limits) + `30 GiB` PostgreSQL PVCs (`10 GiB` primary + `2 × 10 GiB` replicas).
- **Full HPA Max Scale (`82` pods max):** `~18.25 vCPU` & `~20.75 GiB` RAM requested (`~123.5 vCPU` & `~89 GiB` RAM burst limits).

### Sizing & Throughput Guide

| Tier | Recommended VM / Node Spec | Estimated Throughput (RPM) | Notes & Evidence |
| --- | --- | --- | --- |
| **Single VM (`docker compose`)** | **4 vCPU, 8 GiB RAM, 40 GiB SSD** *(min dev: 2 vCPU / 4 GiB)* | **~15,000 – 45,000 RPM** (`250 – 750 RPS`) | Observed a single 4-worker `uvicorn` backend sustain **~41,600 – 47,700 RPM** (`694 – 795 RPS`, `0` errors) in a local smoke benchmark. High ratios of `bcrypt` logins or uncached DB writes reduce RPM. |
| **Baseline Kubernetes** | **3 nodes × 4 vCPU, 8 GiB RAM** (`12 vCPU / 24 GiB` + 3 × `20+ GiB` SSDs) | **~90,000 – 250,000 RPM** *(estimated)* | Gives headroom for burst limits, system/Ingress pods, and `PodDisruptionBudget` availability across node reboots. |
| **Full HPA Scale (`1M+ RPM` Target)** | Autoscale up to **8–12 nodes × 8 vCPU, 16 GiB RAM** (`64–96 vCPU / 128–192 GiB`) + **Edge CDN** | **1,000,000+ RPM** target (`~16,667 RPS` avg, `25k RPS` peak in [../loadtest/k6_1m_rpm.js](../loadtest/k6_1m_rpm.js)) | **Engineering estimate (not yet load-tested on a live multi-node cluster).** Assumes Edge CDN absorbs static/ISR traffic, high Redis hit rates, low auth/write ratio, and raising [../k8s/redis.yaml](../k8s/redis.yaml) limits above `500m CPU / 512Mi RAM`. |

Validate real cluster capacity against your target workload with [../loadtest/README.md](../loadtest/README.md).
