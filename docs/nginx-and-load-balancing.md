# Nginx Traffic Routing & Pod Load Balancing

## 1. How Nginx Routes & Serves Traffic ([../nginx/nginx.conf](../nginx/nginx.conf))

In Docker Compose, Nginx listens on port `80` with `worker_processes auto`, `worker_connections 4096`, `worker_rlimit_nofile 65535`, `gzip` compression (level `5` for JSON/JS/CSS/text/XML/SVG), `client_max_body_size 10m`, and security headers (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy`).

It maintains keepalive HTTP/1.1 connection pools to both containers (`roll_backend` `keepalive 64`, `main_frontend` `keepalive 32`) and routes requests by URL path:

| Location Rule | Target Upstream | Proxy & Cache / Rate-Limit Behavior |
| --- | --- | --- |
| `= /nginx-health` | Nginx directly | Returns `200 ok\n` immediately (`access_log off`) without hitting backend/frontend |
| `= /health` | `roll_backend:8000` | Backend health check pass-through |
| `= /api/notifications/stream` | `roll_backend:8000` | **SSE streaming:** `proxy_buffering off`, `proxy_cache off`, `proxy_read_timeout 3600s` |
| `/api/auth/` | `roll_backend:8000` | Per-IP rate limit: **`10 req/s`**, `burst=20 nodelay`, returns **`429`** when exceeded (`30s` timeout) |
| `/api/` | `roll_backend:8000` | Per-IP rate limit: **`100 req/s`**, `burst=200 nodelay`, returns **`429`** when exceeded (`30s` timeout) |
| `/ws/` | `roll_backend:8000` | **WebSocket upgrade:** sets `Upgrade` + `Connection: upgrade`, `proxy_buffering off`, `3600s` read/send timeouts |
| `/_next/static/` | `main_frontend:3000` | Adds `Cache-Control: public, max-age=31536000, immutable` for hashed Next.js static assets |
| `/` | `main_frontend:3000` | Proxies SSR pages, public pages, and `/sitemap.xml` |

Proxied requests forward `Host`, `X-Real-IP`, `X-Forwarded-For`, and `X-Forwarded-Proto`.

---

## 2. How Kubernetes Ingress Splits Traffic ([../k8s/ingress.yaml](../k8s/ingress.yaml))

In Kubernetes, two NGINX Ingress resources separate short REST API calls from long-lived WebSocket/SSE connections so open streams never starve REST workers:

1. **`freelancebase-http-ingress`** (`limit-rps: "100"`, `limit-burst-multiplier: "3"`, `proxy-body-size: "10m"`, `enable-cors: "false"` so FastAPI enforces CORS/CSRF):
   - `/api` & `/health` → Service **`roll-backend-api:8000`** (`3–40` pods)
   - `/` → Service **`main-frontend:3000`** (`2–20` pods)
2. **`freelancebase-ws-ingress`** (`proxy-buffering: "off"`, `proxy-read-timeout: "3600"`, `proxy-send-timeout: "3600"`, `websocket-services: "roll-backend-ws"`):
   - `/api/notifications/stream` & `/ws` → Service **`roll-backend-ws:8000`** (`2–16` pods)

---

## 3. How Nginx Divides Load Across Backend Pods

1. **Ready Pod Discovery (`Endpoints`):** NGINX Ingress watches the Kubernetes `Endpoints` (actual pod IPs) behind `roll-backend-api` and `roll-backend-ws` rather than routing through a single `ClusterIP`. Only pods passing their `/health` `readinessProbe` stay in the upstream rotation.
2. **Per-Request Round-Robin:** Because [../k8s/ingress.yaml](../k8s/ingress.yaml) sets no sticky-session (`affinity`) or custom `load-balance` annotation, NGINX Ingress distributes traffic across ready pod IPs using its default **round-robin** algorithm (Pod 1 → Pod 2 → Pod 3 → …) on a per-request basis.
3. **Multi-Worker Fan-Out Inside Each API Pod:** Once a request hits a `roll-backend-api` pod on port `8000`, `uvicorn --workers 4` distributes incoming connections across the **4 Uvicorn worker processes** inside that container.
4. **Why Sticky Sessions Are Not Required:**
   - **REST API (`/api/*`):** Any pod can serve any user request because auth (`fb_session`) is a stateless JWT, hot reads live in **Redis**, and persistent state lives in **PostgreSQL**.
   - **WebSockets (`/ws/*`):** Once round-robin assigns the WebSocket handshake to a `roll-backend-ws` pod, that TCP connection stays open on that pod. When another user connected to a different pod posts a message, **Redis Pub/Sub** relays it across all WS pods immediately.
