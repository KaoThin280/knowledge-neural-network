# Deployment Guide (Private Single-Owner VPS & Public Multi-Tenant)

Knowledge Neural Network supports two server deployment tracks on a standard **2 vCPU / 4 GB RAM / 15 GB disk** Linux VPS (AWS EC2 `t3.medium` / `t4g.medium`, Lightsail, Hetzner, DigitalOcean, etc.):

- **Track 1 — Personal / Private Single-Owner VPS (Scenario A):** Only you (and your local AI coding agents via Key X) access the server. Public registration is blocked at the reverse proxy, network access can be restricted to Tailscale/VPN or your IP, and you can either self-host the Web UI on the same VPS with Caddy or deploy it to Vercel.
- **Track 2 — Public Multi-Tenant Deployment (Vercel + VPS):** Static frontend on Vercel (`frontend/app/`), backend API + MCP + PostgreSQL 16 + Redis 7 on your VPS with public registration, SMTP OTP / Google OAuth, and strict per-IP rate limiting.

> Looking to run 100% locally on your laptop with no login and unlimited quotas? See [Local Setup Guide (Scenario C)](LOCAL_SETUP.md).

---

## 1. VPS Resource Budget (2 vCPU / 4 GB RAM / 15 GB Disk)

`infra/compose.yaml` and `infra/compose.app.yaml` cap container resources so the stack stays within **2.00 vCPU** and **~2.44 GiB RAM**, leaving headroom for the host OS, Docker daemon, host reverse proxy (Caddy/Nginx), and scheduled `pg_dump` backups:

| Container | CPU Limit | RAM Limit | Runtime Role & Network Isolation |
| --- | ---: | ---: | --- |
| `db` (PostgreSQL 16) | 1.00 vCPU | 1280 MiB | Named volume `postgres_data`, `max_connections=40`, `shared_buffers=256MB` (tunable to `512MB`), `statement_timeout=30000`. **Internal Docker network only — never expose port 5432.** |
| `api` (FastAPI + MCP) | 0.75 vCPU | 1024 MiB | Serves `/api/v1/*` and `/mcp`. Bound to `127.0.0.1:8000` only. Default **1 Uvicorn worker** (`--limit-concurrency 64`). |
| `redis` (Redis 7) | 0.20 vCPU | 128 MiB | Cache, JWT revocation, rate limiting (`--maxmemory 96mb --maxmemory-policy allkeys-lru --save ""`). Internal network only. |
| `docker-proxy` | 0.05 vCPU | 64 MiB | Read-only `tecnativa/docker-socket-proxy:0.3.0` for container telemetry. Internal network only. |
| `frontend` *(optional)* | 0.25 vCPU | 128 MiB | Caddy serving `frontend/app/` on `127.0.0.1:3000`. Omit when hosting the Web UI on Vercel or directly from host Caddy. |

---

## 2. Database & Request Protection Limits (2 vCPU / 4 GB RAM)

On a 2 vCPU / 4 GB RAM host, the primary failure mode under bursty AI agent traffic (such as recursive `analyze_change_impact` queries or large `ingest_project_blueprint` payloads) is **PostgreSQL connection pool or CPU exhaustion**.

Use the following **App-Level** and **Reverse-Proxy** limits together:

### 2.1. Compute & PostgreSQL Connection Pool Limits

| Control | Layer | Codebase Default | Recommended (2 vCPU / 4 GB RAM) | Notes |
| --- | --- | --- | --- | --- |
| Uvicorn workers | App (`infra/api/Dockerfile`) | `1` (`--limit-concurrency 64`) | **`1`–`2` workers** (`--limit-concurrency 32–64`) | Do not exceed 2 workers on 2 vCPU; each worker owns its own DB pool. |
| App DB pool per worker | App (`pool.py`) | `min_size=1, max_size=10` | **`<= 10` per worker** | 1 worker = max 10 conns; 2 workers = max 20 conns. |
| PostgreSQL `max_connections` | DB (`infra/compose.yaml`) | `40` | **`40`** | Leaves 20–30 connections free for migrations, `pg_dump`, and superuser admin. |
| PostgreSQL `shared_buffers` | DB (`infra/compose.yaml`) | `256MB` | **`256MB`–`512MB`** | Raise to `512MB` only if `db` `mem_limit` is `1280m`–`1536m` and host has free RAM. |
| PostgreSQL `work_mem` / `statement_timeout` | DB (`infra/compose.yaml`) | `4MB` / `30000` ms | **`4MB` / `30000` ms** | Prevents runaway recursive CTEs or sorts from OOM-killing Postgres. |
| PostgreSQL `idle_in_transaction_session_timeout` | DB (`infra/compose.yaml`) | `60s` | **`60s`** | Reclaims abandoned transactions automatically. |

### 2.2. HTTP & MCP Request Rate & Concurrency Limits

> **Important distinction:** The FastAPI middleware (`backend/src/knn/interfaces/http/api_v1.py`) enforces per-IP 60-second sliding-window buckets in Redis via `KNN_RL_*` environment variables, where HTTP graph reads/writes and `POST /mcp` share the `general` bucket (`KNN_RL_GENERAL_PER_MIN`). Route-specific write caps and **in-flight concurrency caps** for `POST /mcp` are enforced at the **reverse proxy** layer (Nginx / Caddy).

| Traffic Class | Control Layer | Recommended Limit (2 vCPU / 4 GB RAM) | Env Var / Mechanism |
| --- | --- | --- | --- |
| **Auth (`/api/v1/auth/*`)** | App + Proxy | **10–15 req/min** per IP *(or blocked on Track 1)* | App: `KNN_RL_AUTH_PER_MIN=15` (code default `45`) + Proxy `limit_req` |
| **AI Agent (`/api/v1/.../ai/*`)** | App | **10–20 req/min** per IP | App: `KNN_RL_AI_PER_MIN=15` (code default `30`) |
| **HTTP Import / Merge / Ingest** (`*/import*`, `*/merge`, `*/ingest-blueprint`) | App + Proxy | **6–10 req/min** per IP | App: `KNN_RL_IMPORT_PER_MIN=10` (code default `15`) |
| **HTTP Read / Search** (`GET /api/v1/repositories/*`) | App + Proxy | **60–120 req/min** per IP (burst 20) | App: `KNN_RL_GENERAL_PER_MIN=150` (code default `300`) + Proxy `limit_req` |
| **HTTP Write / Sync** (`POST`/`PUT`/`PATCH`/`DELETE /api/v1/repositories/*`) | Proxy | **15–30 req/min** per IP (burst 5) | Reverse proxy `limit_req` on non-GET methods |
| **MCP `tools/call` (`POST /mcp`)** | Proxy + App | **30–60 req/min** per Key X / IP **and max `2–4` concurrent requests** | Proxy `limit_req` + `limit_conn` (keyed by `$http_authorization` or `$binary_remote_addr`); App: `KNN_MAX_MCP_BODY_BYTES=2097152` |
| **JSON / Import Body Caps** | App | **512 KiB** JSON / **2 MiB** MCP / **10 MiB** Import | `KNN_MAX_JSON_BODY_BYTES=524288`, `KNN_MAX_MCP_BODY_BYTES=2097152`, `KNN_MAX_IMPORT_BODY_BYTES=10485760` |

See [Configuration Guide](CONFIGURATION.md) for the complete table of environment variables and VPS monitoring alert thresholds (`KNN_VPS_CPU_CORES`, `KNN_VPS_RAM_GB`, `KNN_DB_MAX_DISK_GB`, `KNN_ALERT_*`).

---

## 3. Shared VPS Bootstrap (Applies to Both Tracks)

### 3.1. Firewall / AWS Security Group

- **Allow inbound:**
  - `22/tcp` (SSH — restrict to your static IP or VPN/Tailscale)
  - `80/tcp` and `443/tcp` (HTTPS reverse proxy + Let's Encrypt ACME; on Track 1 you may restrict `443/tcp` to your IP or Tailscale subnet)
- **Block inbound:** `5432/tcp` (PostgreSQL), `6379/tcp` (Redis), `8000/tcp` (FastAPI), `3000/tcp` (internal frontend).

### 3.2. Clone, Secrets & `.env`

```bash
git clone https://github.com/KaoThin280/knowledge-neural-network.git
cd knowledge-neural-network
cp .env.example .env

# Create git-ignored PostgreSQL secret files
openssl rand -base64 32 > infra/.db-password
openssl rand -base64 32 > infra/.app-db-password
chmod 600 infra/.db-password infra/.app-db-password .env
```

Set these required production values in `.env`:

```dotenv
KNN_ENV=production
KNN_MODE=server
KNN_ENABLE_DOCS=false
KNN_DEV_OTP=false

# Fail-fast in production: must be >= 32 random chars and non-default admin password
KNN_JWT_SECRET=<generate-with-openssl-rand-hex-32>
KNN_ADMIN_EMAIL=you@yourdomain.com
KNN_ADMIN_USERNAME=owner
KNN_ADMIN_PASSWORD=<strong-unique-password>

# Rate limits & payload caps tuned for 2 vCPU / 4 GB RAM
KNN_RATE_LIMIT_ENABLED=true
KNN_RL_AUTH_PER_MIN=15
KNN_RL_AI_PER_MIN=15
KNN_RL_IMPORT_PER_MIN=10
KNN_RL_GENERAL_PER_MIN=150
KNN_MAX_JSON_BODY_BYTES=524288
KNN_MAX_MCP_BODY_BYTES=2097152
KNN_MAX_IMPORT_BODY_BYTES=10485760
KNN_MCP_DEFAULT_PROFILE=compact

# Capacity telemetry budget (2 vCPU / 4 GB RAM / 15 GB disk)
KNN_VPS_CPU_CORES=2
KNN_VPS_RAM_GB=4
KNN_DB_MAX_DISK_GB=15
```

### 3.3. Start Backend Services & Apply Migrations (`001–006`)

```bash
# Start PostgreSQL, Redis, Docker stats proxy, and FastAPI + MCP
docker compose -f infra/compose.yaml -f infra/compose.app.yaml up -d --build db redis docker-proxy api

# Verify health
curl -fsS http://127.0.0.1:8000/api/v1/health
```

Apply SQL migrations `001`–`006` using the instructions in [backend/migrations/README.md](../../backend/migrations/README.md).

---

## 4. Track 1: Personal / Private Single-Owner VPS (Scenario A)

Use this track when you want your own private cloud knowledge graph for your repositories and local AI agents, without opening registration to the public internet.

### 4.1. Single-Owner Quotas & Access Lockdown

1. **Quotas:** In `.env`, raise your personal quotas as desired (within your 15 GB disk budget), e.g. `KNN_USER_REPO_QUOTA=20` and `KNN_NODE_QUOTA=2000`.
2. **Account bootstrap:** The backend automatically creates your owner account on startup from `KNN_ADMIN_EMAIL`, `KNN_ADMIN_USERNAME`, and `KNN_ADMIN_PASSWORD`. Keep all repositories set to `visibility: "private"`.
3. **Disable public registration (Proxy-Level):** Because Server Mode exposes `/api/v1/auth/register`, block registration and public OAuth endpoints at your reverse proxy so nobody else can create an account.
4. **Network lockdown (choose one):**
   - **Option A — Tailscale / WireGuard (Strongest):** Bind Caddy/Nginx only to your Tailscale IP (e.g. `100.x.y.z`), keep ports 80/443 closed on the public internet, and connect your browser and local IDE agents over Tailscale.
   - **Option B — Public HTTPS + IP Allowlist / Key X:** Expose `443/tcp` over HTTPS with TLS, block `/api/v1/auth/register`, and optionally restrict `/api/v1/*` to your IP while allowing `/mcp` with strong repo-scoped **Key X** Bearer tokens.

### 4.2. Option 1A — Self-Host Both API and Web UI on the VPS (Caddy)

Start the optional `frontend` container (or serve `frontend/app/` directly from host Caddy):

```bash
docker compose -f infra/compose.yaml -f infra/compose.app.yaml up -d --build
```

Configure `KNN_ALLOWED_ORIGINS=https://knn.yourdomain.com` in `.env`, then place a host Caddyfile in front of `127.0.0.1:8000` and `127.0.0.1:3000`:

```caddyfile
knn.yourdomain.com {
    encode zstd gzip

    # Lock down public registration & OAuth on a private single-owner VPS
    @blocked_public {
        path /api/v1/auth/register /api/v1/auth/oauth/*
    }
    respond @blocked_public "Registration disabled on private instance" 403

    # Proxy API and MCP to FastAPI
    handle /api/* {
        reverse_proxy 127.0.0.1:8000
    }
    handle /mcp {
        reverse_proxy 127.0.0.1:8000
    }

    # Serve Knowledge Orbit 2D/3D frontend
    handle {
        reverse_proxy 127.0.0.1:3000
    }
}
```

### 4.3. Option 1B — Nginx Reverse Proxy with Per-Route Rate & MCP Concurrency Caps

For explicit DB protection on a **2 vCPU / 4 GB RAM** host (including max `3` concurrent MCP requests per Key X), use Nginx in front of `127.0.0.1:8000`:

```nginx
# Rate-limit & concurrency zones (place in http {} block)
limit_req_zone  $binary_remote_addr zone=knn_auth:10m  rate=12r/m;
limit_req_zone  $binary_remote_addr zone=knn_read:10m  rate=90r/m;
limit_req_zone  $binary_remote_addr zone=knn_write:10m rate=20r/m;
limit_req_zone  $http_authorization zone=knn_mcp_rl:10m rate=45r/m;
limit_conn_zone $http_authorization zone=knn_mcp_conn:10m;

server {
    listen 443 ssl http2;
    server_name api.yourdomain.com;

    # Track 1 (Private VPS): block public self-registration
    location ~ ^/api/v1/auth/(register|oauth/) {
        return 403;
    }

    # Auth endpoints
    location /api/v1/auth/ {
        limit_req zone=knn_auth burst=5 nodelay;
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    # MCP endpoint: rate-limited + max 3 concurrent requests per Bearer key
    location = /mcp {
        limit_req  zone=knn_mcp_rl burst=10 nodelay;
        limit_conn knn_mcp_conn 3;
        limit_conn_status 429;
        client_max_body_size 2m;
        proxy_read_timeout 60s;
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    # REST API: separate read vs write limits
    location /api/ {
        limit_except GET HEAD OPTIONS {
            limit_req zone=knn_write burst=5 nodelay;
        }
        limit_req zone=knn_read burst=20 nodelay;
        client_max_body_size 10m;
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

### 4.4. Connect Your Local AI Agents to Your Private VPS

Once your VPS is up, issue a **repo-scoped Key X** from **Account -> MCP Token** and follow [Connecting a Coding Agent to a Project Knowledge Graph (Scenario B)](../api/MCP_PROJECT_WORKFLOW.md).

---

## 5. Track 2: Public Multi-Tenant Deployment (Vercel + VPS)

Use this track when serving multiple users with a globally cached frontend on Vercel and your backend on an AWS VPS.

```text
Browser (Knowledge Orbit 2D/3D)
   │  HTTPS
   ▼
Vercel Edge (https://your-app.vercel.app)
   │  Serves static frontend/app/ (ES Modules, Zero-innerHTML)
   │  API origin selected by KNN_API_BASE at deployment
   │
   ▼  HTTPS (CORS restricted to Vercel origin)
VPS (https://api.yourdomain.com)
   ├── Reverse Proxy (Caddy / Nginx with Let's Encrypt TLS + rate/concurrency limits)
   ├── api          (FastAPI: /api/v1/* + /mcp, 0.75 vCPU / 1024 MiB, 1 uvicorn worker)
   ├── db           (PostgreSQL 16 + Migrations 001–006, 1.00 vCPU / 1280 MiB)
   ├── redis        (Redis 7 cache/presence/rate-limit, 0.20 vCPU / 128 MiB)
   └── docker-proxy (Read-only Docker stats proxy, 0.05 vCPU / 64 MiB)
```

### 5.1. Configure Public Multi-Tenant `.env` on the VPS

In addition to Section 3.2:
- Set `KNN_ALLOWED_ORIGINS=https://your-app.vercel.app` (comma-separated if you also attach a custom domain).
- Keep strict per-user quotas for 2 vCPU / 4 GB / 15 GB disk: `KNN_USER_REPO_QUOTA=2`, `KNN_NODE_QUOTA=500`.
- Configure `KNN_SMTP_*` (for email OTP verification), optional `GOOGLE_OAUTH_*`, and optional `OPENROUTER_API_KEY`.
- Configure `KNN_ALERT_WEBHOOK_URL` / `KNN_ALERT_EMAIL_TO` so you receive alerts if CPU/RAM/disk exceeds `85%` / `90%` / `85%`.
- In your Nginx/Caddy config, **omit** the `location ~ ^/api/v1/auth/(register|oauth/) { return 403; }` block so public users can register, while keeping the `knn_auth`, `knn_read`, `knn_write`, `knn_mcp_rl`, and `knn_mcp_conn` limits active.

### 5.2. Deploy Frontend on Vercel

1. In Vercel, import the repository and set **Root Directory** to `frontend/app`.
2. Select **Other** and use the repository build settings. Vercel runs `node configure-vercel.mjs` and publishes `dist`.
3. Set the Vercel environment variable `KNN_API_BASE` to the HTTPS origin of your VPS. Select Production or Preview as needed and redeploy after changing it. If omitted, the build uses `https://knn-orbit.duckdns.org`. Docker serves the source HTML directly with an empty API base and proxies requests to its local API.
4. [`frontend/app/vercel.json`](../../frontend/app/vercel.json) automatically applies `cleanUrls`, `Cache-Control: no-cache`, strict `Content-Security-Policy`, `X-Frame-Options: DENY`, and `X-Content-Type-Options: nosniff`.
5. Confirm `KNN_ALLOWED_ORIGINS` on your VPS matches your exact Vercel origin and recreate `api`:
   ```bash
   docker compose -f infra/compose.yaml -f infra/compose.app.yaml up -d --force-recreate api
   ```

---

## 6. Off-VPS Backups & Restore

Schedule daily logical backups with `pg_dump` and upload the compressed dump to a private object bucket (e.g., AWS S3 with lifecycle retention). Always test restores on a staging database before applying schema upgrades.

```bash
# Create a compressed logical backup from the running db container
docker compose -f infra/compose.yaml exec -T db \
  pg_dump -U postgres -d knn --format=custom --no-owner > knn_$(date +%F).dump

# Restore into a fresh database
docker compose -f infra/compose.yaml exec -T db \
  pg_restore -U postgres -d knn --clean --if-exists --no-owner < knn_2026-12-02.dump
```
