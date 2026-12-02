# Security Architecture & Hardening

> This document standardizes security hardening decisions for **Knowledge Neural Network (KNN)** across the FastAPI backend, Reverse Proxy (Caddy / Vercel), and Vanilla JS frontend: request body size limits for up to 500-node repositories, JWT/Refresh Token storage architecture, Redis rate limiting, security headers, and `KNN_ENV=production` fail-fast rules.

---

## Part 1: Request Payload Size Limits (Up to 500-Node Repository & Edge Cases)

### 1.1. Backend Field Limits

Values below reflect the backend service layer (`backend/src/knn/modules/knowledge_graph/service.py`, `import_export/service.py`, `ai/service.py`) and the default Server Mode quota `KNN_NODE_QUOTA=500`:

| Component | Field | Node CRUD Limit (`knowledge_graph`) | JSON/CSV Import Limit (`import_export`) | UTF-8 Sizing Notes |
| --- | --- | ---: | ---: | --- |
| **Repository** | `KNN_NODE_QUOTA` | 500 nodes/repo | 500 nodes/repo | Hard quota in Server Mode (`BR-02`); configurable to `0` (unlimited) in Local Mode |
| **Node** | `name` | 160 chars | 120 chars | Multi-byte UTF-8 averages ~1.3–1.6 bytes/char |
| **Node** | `brief` | 600 chars | 500 chars | Up to ~900–1,000 bytes |
| **Node** | `description` | 30,000 chars | 50,000 chars | Long multi-byte descriptions can reach ~45–75 KB |
| **Alias** | `other_names[i]` / `aliases[i]` | 120 chars/item | 120 chars/item | Typically 2–8 aliases/node |
| **Section** | `title` + `content` | 160 + 20,000 chars/item | 160 + 20,000 chars/item | Dense sections up to ~30 KB UTF-8 |
| **Category** | `name` / `color` | 80 / 32 chars | 80 / 32 chars | Typically 5–20 categories/repo |
| **Edge** | `from`, `to`, `source` | UUID list (~40 B/edge) | `{"from":"node_1","to":"node_2","source":"import"}` (~55 B/edge) | 500 edges ≈ ~28 KB JSON |
| **AI Chat** | `message` (`ai/service.py`) | 4,000 chars | — | ~6–8 KB including JSON wrapper & `conversation_id` |

### 1.2. Estimated Payload Sizes by Scenario

*(Estimates assume ~1.4 bytes/char UTF-8 plus ~15% JSON structural/escaping overhead.)*

| Request Scenario | Typical Payload Shape | Estimated Size | Recommended Cap |
| --- | --- | ---: | ---: |
| **1. Single Node CRUD — typical** | `name` (~30 chars), `brief` (~150 chars), `description` (~1,500 chars), 3 aliases, 2 categories, 1–2 short sections (~500 chars), 5 neighbors | **~3 – 8 KB** | 512 KB |
| **2. Single Node CRUD — dense multi-section** | `name` (160 chars), `brief` (600 chars), full `description` (30,000 chars ≈ 45 KB), 5 long sections (~15,000 chars each ≈ 110 KB), 10 aliases, 30 neighbors | **~160 – 250 KB** | 512 KB |
| **3. AI Chat request** (`POST .../ai/chat`) | `conversation_id` (36 B) + `message` up to 4,000 UTF-8 chars + JSON wrapper | **~1 – 8 KB** | 512 KB |
| **4. JSON Import (100 nodes) — average** | 100 nodes × (`description` ~800 chars + 1–2 short sections + 2 aliases) ≈ 1.8–2.5 KB/node + 150 edges (~9 KB) + 10 categories | **~150 – 300 KB** | 5 MB |
| **5. JSON Import (100 nodes) — dense** | 100 nodes × (`description` ~5,000 chars + 3 sections ~2,000 chars each + 4 aliases) ≈ 12–18 KB/node + 300 edges (~17 KB) | **~1.0 – 2.0 MB** | 5 MB |
| **6. JSON Import (100 nodes) — practical max** | 100 nodes × (`description` ~15,000 chars + 4 sections ~4,000 chars each + 8 aliases) ≈ 32–44 KB/node + ~500 edges (~30 KB) + 20 categories | **~3.0 – 4.5 MB** | 5 MB |
| **7. CSV Import (100 nodes) — average** | 100 rows × (`name`, `other_names`, `categories`, `brief`, `description` ~500–1,000 chars); no `sections` or `edges` | **~50 – 150 KB** | 5 MB |
| **8. CSV Import (100 nodes) — dense** | 100 rows × (`description` ~4,000–10,000 chars + aliases/categories + CSV quoting) | **~500 KB – 1.5 MB** | 5 MB |

### 1.3. Tiered Body Caps & Memory Safety (1 GB Container Budget)

The middleware enforces three explicit tiers in Server Mode and returns **`413 Payload Too Large`** before parsing JSON/CSV:

1. **Standard JSON requests (`KNN_MAX_JSON_BODY_BYTES=524288` — 512 KB):**
   - Covers ~2× the largest single-node CRUD payload (~250 KB) and >60× the maximum AI chat payload (~8 KB).
   - Blocks oversized payload floods against `/auth/*`, `/repositories`, `/nodes`, and `/ai/chat`.
2. **MCP JSON-RPC endpoint (`KNN_MAX_MCP_BODY_BYTES=2097152` — 2 MiB) for `POST /mcp`:**
   - Accommodates `ingest_project_blueprint` payloads for up to 500-node scanned codebases including directed structural edges and 16-char `file_hashes` (~600 KB–1.2 MB), while keeping CPython decoding overhead around ~12 MB peak RAM.
3. **Bulk Import endpoints (`KNN_MAX_IMPORT_BODY_BYTES=10485760` — 10 MB) for `/api/v1/repositories/{id}/import*`, `/merge`, and `/ingest-blueprint`:**
   - Accommodates full 500-node JSON/CSV/XLSX repository imports with safety headroom.
4. **RAM Safety on a 1 GB API Container:**
   - Decoding a **10 MB** JSON/CSV payload in CPython expands to ~**4×–6×** in memory (~40–60 MB), plus Starlette/Uvicorn buffers (~5–10 MB) → ~**50–70 MB peak per concurrent import**.
   - Paired with `uvicorn --limit-concurrency 64` and `KNN_RL_IMPORT_PER_MIN=15`, this keeps the 1024 MiB API container well clear of the Linux OOM-killer on a 2 vCPU / 4 GB RAM AWS VPS.

---

## Part 2: `localStorage` vs `HttpOnly Cookie` for JWT / Refresh Tokens

### 2.1. Storage Architecture Comparison

| Criterion | `localStorage` (Bearer Header) | `HttpOnly; Secure; SameSite` Cookie |
| --- | --- | --- |
| **XSS Resistance (token theft)** | **Weaker:** If an XSS flaw exists, malicious JS can read `localStorage.getItem(...)` and exfiltrate tokens. | **Stronger:** JavaScript cannot read `HttpOnly` cookies, preventing direct token extraction (though XSS can still issue authenticated requests while open). |
| **CSRF Resistance** | **Immune by default:** Browsers never attach `Authorization: Bearer` headers automatically on cross-site requests. | **Requires explicit defense:** Must use `SameSite=Lax`/`Strict`, `Origin`/`Referer` verification, or CSRF tokens for mutations. |
| **Cross-Domain Deployment (Vercel + VPS)** | **Simple:** Configure CORS `KNN_ALLOWED_ORIGINS` without Safari/Firefox third-party cookie restrictions (ITP). | **More complex cross-site:** Requires a **same-origin reverse proxy** (Vercel rewrites or Caddy `/api/*`) to avoid ITP blocking. |
| **SPA / Mobile / CLI / MCP UX** | **Uniform:** One `Authorization: Bearer` contract across Web SPA, CLI, MCP, and integration tests. | **Great for same-origin Web SPA**, while CLI/MCP/Mobile still use Bearer auth. |
| **Session Revocation** | **Consistent via Redis:** JWTs carry a `jti` revoked in Redis on logout, password change, or account lock; client clears `localStorage`. | **Same backend Redis `jti`**, plus server can immediately clear the cookie via `Set-Cookie: ...; Max-Age=0`. |

### 2.2. Two-Stage Architecture Plan

- **Stage 1 — Current (MVP & Initial Production):**
  - Uses **`localStorage` + `Authorization: Bearer`** with **three mandatory XSS mitigations**:
    1. **Strict Zero-`innerHTML`** across `frontend/app/` (`textContent`, `createElement`, `replaceChildren` only).
    2. **Strict Content-Security-Policy (CSP)** in Caddy and Vercel (`default-src 'self'`, `object-src 'none'`, `frame-ancestors 'none'`).
    3. **Same-origin proxying (`/api/*` → Backend)** via Caddy or Vercel Rewrites to lock down CORS and pave the way for Stage 2.

- **Stage 2 — Scaled Production (Dedicated HTTPS Domain):**
  - Move the **Refresh Token** into an `HttpOnly; Secure; SameSite=Lax; Path=/api/v1/auth` cookie.
  - Keep short-lived **Access Tokens (5–15 min)** strictly in **JavaScript memory** (never persisted to `localStorage` or `sessionStorage`), silently refreshing via `POST /api/v1/auth/refresh` on page reload.
  - Enforce `Origin` validation against `KNN_ALLOWED_ORIGINS` on refresh/logout endpoints.

---

## Part 3: Rate Limiting, Security Headers & Swagger `/docs` Hardening

### 3.1. Rate Limit Thresholds by Endpoint Group

Enforced in FastAPI (`security_and_rate_limit_middleware` in `api_v1.py`, enabled via `KNN_RATE_LIMIT_ENABLED=true`) backed by **Redis** counters keyed by client IP and route group, with fail-open safety if Redis is temporarily unreachable:

| Endpoint Group | Paths | Default Limit | `.env` Variable | Exceeded Response |
| --- | --- | ---: | --- | --- |
| **Sensitive Auth / OTP** | `/api/v1/auth/*` (`register`, `login`, `token`, `verify-email`, `forgot-password`, `reset-password`, `change-password/*`) | **45 req / min / IP** | `KNN_RL_AUTH_PER_MIN` | `429 Too Many Requests` (`code="rate_limited"`) + `Retry-After` |
| **AI Chat** | `/api/v1/repositories/*/ai/*` | **30 req / min / IP** | `KNN_RL_AI_PER_MIN` | `429 Too Many Requests` (`code="rate_limited"`) + `Retry-After` |
| **Bulk Import** | `/api/v1/repositories/*/import/*` | **15 req / min / IP** | `KNN_RL_IMPORT_PER_MIN` | `429 Too Many Requests` (`code="rate_limited"`) + `Retry-After` |
| **Standard API & MCP** | Remaining `/api/v1/*` routes and `/mcp` | **300 req / min / IP** | `KNN_RL_GENERAL_PER_MIN` | `429 Too Many Requests` (`code="rate_limited"`) + `Retry-After` |
| **Healthcheck & CORS Preflight** | `/api/v1/health`, `OPTIONS` requests | Exempt | — | Never blocks probes or preflight |

Rate-limited responses include `X-RateLimit-Limit`, `X-RateLimit-Remaining`, and `Retry-After` (on `429`).

### 3.2. Security Headers by Layer

| Header | FastAPI (`api_v1.py`) | Caddy (`infra/frontend/Caddyfile`) | Vercel (`frontend/app/vercel.json`) | Purpose |
| --- | --- | --- | --- | --- |
| `X-Content-Type-Options: nosniff` | Yes | Yes | Yes | Prevents MIME-type sniffing |
| `X-Frame-Options: DENY` | Yes | Yes | Yes | Prevents clickjacking via iframes |
| `Referrer-Policy: strict-origin-when-cross-origin` | Yes | Yes | Yes | Prevents leaking sensitive paths/queries in `Referer` |
| `Permissions-Policy: camera=(), microphone=(), geolocation=()` | Yes | Yes | Yes | Disables unused browser hardware APIs |
| `Content-Security-Policy` | N/A (JSON API) | Yes (`default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: https:; connect-src 'self' https: http:; font-src 'self' data:; object-src 'none'; base-uri 'self'; frame-ancestors 'none'`) | Yes (same policy as Caddy) | Restricts script and resource origins |
| `Strict-Transport-Security` (HSTS) | Via TLS proxy | Auto-enabled on HTTPS domains | Auto-enabled on Vercel HTTPS | Enforces HTTPS transport |
| `Cache-Control: no-store` | Enabled on `/api/v1/auth/`, `/api/v1/mcp/`, and `/mcp` | — | — | Prevents caching responses with tokens/credentials |

### 3.3. `KNN_ENV=production` Fail-Fast & Swagger `/docs` Hardening

The `KNN_ENV` variable (`development` | `production`, default `development`) controls production safety (`backend/src/knn/core/config.py` and `interfaces/http/api_v1.py`):

| Setting | `KNN_ENV=development` (Local) | `KNN_ENV=production` (VPS / Live) | Security Rationale |
| --- | --- | --- | --- |
| **Swagger UI (`/docs`, `/redoc`, `/openapi.json`)** | Enabled (`enable_docs=True`, unless `KNN_ENABLE_DOCS=false`) | **Disabled by default (`enable_docs=False`)** *(unless explicitly set `KNN_ENABLE_DOCS=true`)* | Avoids exposing internal route/schema maps to automated scanners |
| **Test OTP echo (`dev_otp`)** | Controlled by `KNN_DEV_OTP` (default `true`) | **Forced `dev_otp=False`** (ignores `KNN_DEV_OTP` and hides from `/api/v1/health`) | Prevents OTP leakage in HTTP responses in production |
| **JWT Signing Key (`KNN_JWT_SECRET`)** | Allows local dev string | Requires random secret ≥ 32 bytes (rejects default placeholder) | Prevents JWT forgery |
| **CORS (`KNN_ALLOWED_ORIGINS`)** | Allows `127.0.0.1` / `localhost` | Must list exact production HTTPS origins only | Prevents unauthorized cross-origin API calls |

---

## Related Documentation

- [Project Structure & Dev / GitHub / Production Separation](./PROJECT_STRUCTURE.md)
- [Pragmatic Security Model](./SECURITY_MODEL.md)
- [Operational Commands](../development/COMMANDS.md)
