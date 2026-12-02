# Project Structure & Deployment Classification

This document divides `knowledge-neural-network/` into **three clear layers** so local development tooling, public GitHub source code, and production deployment artifacts are never conflated.

---

## Quick Summary

| Layer | Purpose | Key Components | Pushed to GitHub? | Runs in Production? |
| :--- | :--- | :--- | :---: | :---: |
| **1. Local Dev & Verification** | UI prototypes, automated tests, doc/architecture linters, local-only AI harness | `docs/prototype/`, `backend/tests/`, `frontend/tests/`, `scripts/check_docs.py`, `scripts/check_architecture.py` (plus git-ignored `.agents/`, `.claude/`, `AGENTS.md`) | Tests & scripts only | **NO** |
| **2. Public GitHub Repository** | Open-source code, CI/CD, public benchmarks, architecture & operations docs | All of `knowledge-neural-network/` **except** secrets, private fixtures, and local harness files excluded by `.gitignore` | **YES** | Depends on component |
| **3. Production Deployment** | Live application serving end users | **VPS:** `backend/src/knn/` (API + MCP), `backend/migrations/`, `infra/compose.yaml` + `infra/compose.app.yaml` + HTTPS Reverse Proxy (Caddy)<br>**Frontend Host:** `frontend/app/` (Caddy `:3000` or Vercel via `frontend/app/vercel.json`) | **YES** | **YES** |

---

## 1. Local Dev & Verification Tooling (NEVER Runs in Production)

These files exist strictly for development, automated testing, and local verification:

- **Static Prototypes (`docs/prototype/`):** Early standalone HTML mockups illustrating orbital graph ideas; not connected to the live backend.
- **Local-Only Agent Harness (git-ignored):** `.agents/`, `.claude/`, `AGENTS.md`, `CLAUDE.md`, `GEMINI.md` — kept locally on maintainer machines and excluded from the public repository.
- **Tests & Quality Checks:**
  - `backend/tests/`, `frontend/tests/` — unit and integration test suites.
  - `scripts/check_docs.py`, `scripts/check_architecture.py`, `scripts/verify.sh` — documentation and architectural boundary verification scripts.

---

## 2. Public GitHub Repository (Source + CI/CD + Docs)

The public repository contains:

- Backend (`backend/`), frontend (`frontend/`), CLI (`cli/`), Docker infrastructure (`infra/`), scripts (`scripts/`), public benchmarks (`benchmarks/token_eval/` with `fixtures/sample_project/`), public docs (`docs/`), CI workflows (`.github/`), `Makefile`, `pyproject.toml`, `README.md`, `.env.example`, and `knn.local.toml.example`.
- **NEVER commit secrets or private runtime state** — blocked by `.gitignore` and CI:
  - `.env`, `.env.local`, `.env.*`
  - `infra/.db-password`, `infra/.workbench-password`, `infra/.app-db-password`
  - `.knn/`, `knn.local.toml`, `*.db`, `*.sqlite*`
  - `benchmarks/token_eval/results/`, `benchmarks/token_eval/fixtures/steam_demo/`
  - Build/cache directories: `__pycache__/`, `.venv/`, `.pytest_cache/`, `node_modules/`, `dist/`, `.next/`.

---

## 3. Production Deployment

Production separates the **Backend + Database on a VPS** from the **static Frontend** (hosted on Vercel, Cloudflare Pages, or Caddy on the same VPS).

### A. VPS (Docker — Backend API, MCP, PostgreSQL, Redis)

Deploy only the runtime services on the VPS:

- **Backend Application (`backend/src/knn/`):** Headless FastAPI serving REST API (`/api/v1/*`) and MCP (`/mcp`).
- **Database Migrations (`backend/migrations/`):** PostgreSQL initialization and migration SQL scripts.
- **Docker Compose:**
  - `infra/compose.yaml` — **PostgreSQL 16**.
  - `infra/compose.app.yaml` — **Redis 7** (cache/session/rate-limit) + **KNN API** (`infra/api/Dockerfile`, port `8000`) + **Frontend Caddy** (`infra/frontend/Caddyfile`, port `3000` locally).
  - Create `.env` (`KNN_ENV=production`, `KNN_DEV_OTP=false`) and database password files directly on the VPS.
- **HTTPS Reverse Proxy (Caddy):** Terminates TLS and proxies `/api/v1/*` and `/mcp` to the API container (see `infra/proxy/README.md`).

### B. Frontend Host (Vercel / Cloudflare Pages or Caddy on VPS)

- **Deploy directory:** `frontend/app/` (pure HTML/CSS/ES Modules using relative `./` paths, with `frontend/app/vercel.json` preconfigured for CSP and security headers — no bundler required).
- **Cross-origin API configuration (e.g., Vercel):**
  - Set the API domain in `frontend/app/index.html`:
    ```html
    <meta name="knn-api-base" content="https://api.your-domain.com" />
    ```
  - `frontend/app/api.js` reads `window.KNN_API_BASE` or `<meta name="knn-api-base">` and prefixes `/api/*` and `/mcp` requests automatically.
  - When serving frontend and API behind the same origin (Docker/VPS reverse proxy), leave `content=""`.
  - When hosting on separate origins, set `KNN_ALLOWED_ORIGINS` on the VPS to your frontend HTTPS origin.
