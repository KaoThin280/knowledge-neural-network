# Configuration Reference

Knowledge Neural Network separates **Server Mode** (`KNN_MODE=server`, configured via `.env`) from **Local Personal Mode** (`KNN_MODE=local`, configured via `.knn/knn.local.toml`). Never commit live `.env` files, `.knn/`, or `infra/.*-password` secret files to Git.

## Reference Templates

- **Server / Production Mode:** [`.env.example`](../../.env.example)
- **Local Personal Mode:** [`knn.local.toml.example`](../../knn.local.toml.example)
- **Production Hardening Rules:** [Security Hardening](../architecture/SECURITY_HARDENING.md)
- **Local & VPS Guides:** [Local Setup (Scenario C)](LOCAL_SETUP.md) · [Deployment Guide (Scenario A & Public)](DEPLOYMENT.md)

---

## 1. Core Runtime, Mode & Security Environment Variables

All variables below are read by `backend/src/knn/core/config.py`:

| Variable | Default | Description |
| --- | --- | --- |
| `KNN_MODE` | `server` | `server` (multi-user JWT/OTP/Key X) or `local` (single-owner auto-bootstrap `local@knn.local`, reads `KNN_LOCAL_CONFIG_PATH`). |
| `KNN_ENV` | `development` | Set to `production` on VPS. Fail-fast startup rejects weak/default `KNN_JWT_SECRET` (<32 chars) or default `KNN_ADMIN_PASSWORD` (`Admin12345!`), forces `KNN_DEV_OTP=false`, and disables `/docs` unless explicitly overridden. |
| `KNN_ENABLE_DOCS` | `true` in dev, `false` in prod | Exposes `/docs`, `/redoc`, and `/openapi.json`. |
| `KNN_LOCAL_CONFIG_PATH` | `/app/config/knn.local.toml` | Container path to the live-reloaded TOML config when `KNN_MODE=local`. |
| `KNN_JWT_SECRET` | `dev-insecure-change-me` | HMAC signing secret for JWTs. **Required `>= 32` random chars in production.** |
| `KNN_JWT_ALGORITHM` | `HS256` | JWT signing algorithm. |
| `KNN_ACCESS_TOKEN_MINUTES` | `30` | Access token TTL in minutes. |
| `KNN_REFRESH_TOKEN_DAYS` | `14` | Refresh token TTL in days. |
| `KNN_ALLOWED_ORIGINS` | `http://127.0.0.1:3000,...` | Comma-separated CORS allowlist (set to your exact frontend origin in production). |
| `KNN_ADMIN_EMAIL` / `KNN_ADMIN_USERNAME` / `KNN_ADMIN_PASSWORD` | `""` / `admin` / `""` | Optional startup bootstrap for the owner/admin account. |
| `KNN_MCP_DEFAULT_PROFILE` | `compact` | Default `/mcp` tool profile: `compact` (6 core tools, omits `structuredContent`) or `full` (all 24 tools). |

---

## 2. Quotas, Auth Policies & External Integrations

| Variable | Default | Description |
| --- | --- | --- |
| `KNN_USER_REPO_QUOTA` | `2` (`0` in local overlay) | Max repositories per user (`0` = unlimited). |
| `KNN_NODE_QUOTA` | `500` (`0` in local overlay) | Max nodes per repository (`0` = unlimited). |
| `KNN_OTP_TTL_MINUTES` / `KNN_OTP_MAX_ATTEMPTS` | `10` / `5` | Email OTP expiration and retry limit. |
| `KNN_DEV_OTP` | `true` in dev, forced `false` in prod | Logs/returns OTP codes locally when SMTP is not configured. |
| `PGHOST` / `PGPORT` / `PGDATABASE` / `PGUSER` | `db` / `5432` / `knn` / `knn_app` | PostgreSQL connection parameters. Password is read from `KNN_DB_PASSWORD_FILE` (default `/run/secrets/app_db_password`) or `PGPASSWORD`. |
| `REDIS_URL` / `KNN_CACHE_TTL_SECONDS` | `redis://redis:6379/0` / `60` | Redis connection URL and graph cache TTL. |
| `GOOGLE_OAUTH_CLIENT_ID` / `GOOGLE_OAUTH_CLIENT_SECRET` / `GOOGLE_OAUTH_REDIRECT_URI` | `""` | Optional Google OAuth 2.0 login. |
| `KNN_SMTP_HOST` / `KNN_SMTP_PORT` / `KNN_SMTP_USER` / `KNN_SMTP_PASSWORD` / `KNN_SMTP_FROM` / `KNN_SMTP_USE_TLS` | `""` / `587` / ... / `true` | Optional STARTTLS SMTP email delivery for OTP and alerts. |
| `OPENROUTER_API_KEY` / `OPENROUTER_API_BASE` / `OPENROUTER_DEEPSEEK` / `OPENROUTER_GPT6_LUNA` / `OPENROUTER_ANTHROPIC_HAIKU_5_5` / `LLM_TIMEOUT` | `""` / `https://openrouter.ai/api/v1` / ... / `60` | Optional LLM provider for the in-app AI Agent (falls back to `KNN_LLM_API_KEY` / `KNN_LLM_API_BASE`, or grounded local mode if unset). |

---

## 3. Rate Limiting, Payload Caps & 2 vCPU / 4 GB RAM DB Protection

To protect PostgreSQL and FastAPI on a **2 vCPU / 4 GB RAM / 15 GB disk** VPS, combine the **App-Level** controls below with **Reverse-Proxy** limits (see [Deployment Guide Section 2](DEPLOYMENT.md#2-database--request-protection-limits-2-vcpu--4-gb-ram) for copy-paste Nginx & Caddy configs).

### 3.1. App-Level Rate Limits & Body Caps (`config.py` / `api_v1.py`)

When `KNN_RATE_LIMIT_ENABLED=true`, FastAPI enforces per-IP 60-second sliding-window counters in Redis:

| Variable | Code Default | Recommended (2 vCPU / 4 GB VPS) | Scope |
| --- | ---: | ---: | --- |
| `KNN_RATE_LIMIT_ENABLED` | `true` (`false` in `compose.local.yaml`) | `true` | Master toggle for Redis rate-limit middleware. |
| `KNN_RL_AUTH_PER_MIN` | `45` | `15` *(or block `/register` at proxy on private VPS)* | `/api/v1/auth/*` per IP / min. |
| `KNN_RL_AI_PER_MIN` | `30` | `15` | `*/ai/*` endpoints per IP / min. |
| `KNN_RL_IMPORT_PER_MIN` | `15` | `10` | `*/import*`, `*/merge`, `*/ingest-blueprint` per IP / min. |
| `KNN_RL_GENERAL_PER_MIN` | `300` | `150` | All other routes (HTTP graph reads/writes + `POST /mcp`) per IP / min. |
| `KNN_MAX_JSON_BODY_BYTES` | `524288` (512 KiB) | `524288` | Max body size for standard JSON API requests. |
| `KNN_MAX_MCP_BODY_BYTES` | `2097152` (2 MiB) | `2097152` | Max body size for `POST /mcp` (fits 500-node blueprints). |
| `KNN_MAX_IMPORT_BODY_BYTES` | `10485760` (10 MiB) | `10485760` | Max body size for `/import`, `/merge`, `/ingest-blueprint`. |

### 3.2. Worker, Connection Pool & PostgreSQL Memory Settings

These are configured in `infra/api/Dockerfile`, `backend/src/knn/infrastructure/database/pool.py`, and `infra/compose.yaml` (not `.env`):

| Parameter | Layer | Default | Recommended (2 vCPU / 4 GB VPS) |
| --- | --- | --- | --- |
| Uvicorn workers | `infra/api/Dockerfile` | `1` (`--limit-concurrency 64 --timeout-keep-alive 15`) | `1`–`2` workers max (`--limit-concurrency 32–64`) |
| `psycopg_pool` size per worker | `pool.py` | `min_size=1, max_size=10` | `<= 10` per worker (max `10–20` active app connections) |
| PostgreSQL `max_connections` | `infra/compose.yaml` | `40` | `40` (leaves headroom for migrations & `pg_dump`) |
| PostgreSQL `shared_buffers` | `infra/compose.yaml` | `256MB` | `256MB`–`512MB` (within `mem_limit: 1280m`) |
| PostgreSQL `effective_cache_size` / `work_mem` | `infra/compose.yaml` | `768MB` / `4MB` | `768MB` / `4MB` |
| PostgreSQL timeouts | `infra/compose.yaml` | `statement_timeout=30000`, `idle_in_transaction_session_timeout=60s` | Keep at `30s` / `60s` to abort runaway queries |

### 3.3. Recommended Reverse-Proxy Limits (Proxy-Level Only)

Because `KNN_RL_GENERAL_PER_MIN` aggregates HTTP reads, HTTP writes, and `POST /mcp` by IP, enforce finer-grained DB protection in Nginx or Caddy:
- **HTTP read/search (`GET /api/v1/repositories/*`):** `60–120 req/min` per IP (`burst=20`)
- **HTTP write/sync (`POST`/`PUT`/`PATCH`/`DELETE /api/v1/repositories/*`):** `15–30 req/min` per IP (`burst=5`)
- **MCP `tools/call` (`POST /mcp`):** `30–60 req/min` per Bearer Key X / IP **and max `2–4` concurrent in-flight requests** (`limit_conn`)
- **Auth (`/api/v1/auth/*`):** `10–15 req/min` per IP (`burst=5`), or `403` on `/api/v1/auth/register` and `/api/v1/auth/oauth/*` for a single-owner private VPS.

### 3.4. VPS Capacity Telemetry & Alerting (`config.py`)

| Variable | Default | Description |
| --- | ---: | --- |
| `KNN_VPS_CPU_CORES` / `KNN_VPS_RAM_GB` / `KNN_DB_MAX_DISK_GB` | `2` / `4.0` / `15.0` | Capacity budget displayed in Admin monitoring. |
| `KNN_ALERT_CPU_PCT` / `KNN_ALERT_RAM_PCT` / `KNN_ALERT_DISK_PCT` | `85.0` / `90.0` / `85.0` | Thresholds for firing capacity alerts. |
| `KNN_ALERT_COOLDOWN_SECONDS` | `900` | Minimum interval between repeated alerts. |
| `KNN_ALERT_WEBHOOK_URL` / `KNN_ALERT_EMAIL_TO` | `""` | Optional webhook (Discord/Slack/custom) or email alert sink. |
| `KNN_SHOW_PUBLIC_ONLINE` | `false` | Whether to expose online user presence count publicly. |

---

## 4. Local Personal Mode (`knn.local.toml`)

When `KNN_MODE=local`, quotas, MCP auth/profile defaults, and LLM model definitions are loaded dynamically from `.knn/knn.local.toml` (see [`knn.local.toml.example`](../../knn.local.toml.example)):
- `[limits]`: `max_repositories`, `max_nodes_per_repo`, `max_json_body_mb`, `max_import_body_mb`, `auto_overwrite_max_nodes`
- `[mcp]`: `auth_mode` (`"none"` or `"token"`), `token`, `default_approval_mode` (`"auto"` or `"review"`), `default_profile` (`"compact"` or `"full"`), `include_structured_content`
- `[llm]` and `[[llm.models]]`: `default_model`, `timeout_seconds`, `daily_quota`, and model entries (`ollama-local` via `http://host.docker.internal:11434/v1`, OpenRouter, or any OpenAI-compatible endpoint).
