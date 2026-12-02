# System Architecture Overview

Knowledge Neural Network is a **Modular Monolith** knowledge graph platform designed to run cleanly in two deployment topologies from the same codebase:

1. **Cloud / Multi-User Production (Vercel + AWS VPS):**
   - **Frontend (`frontend/app/`):** Deployed on **Vercel** as a zero-build static ES Module application (Knowledge Orbit 2D & 3D, strict Zero-`innerHTML` XSS-safe DOM rendering) communicating over HTTPS with the backend API.
   - **Backend (`backend/src/knn/`):** Deployed on an **AWS VPS** (EC2 / Lightsail, 2 vCPU / 4 GB RAM) inside Docker Compose behind an HTTPS reverse proxy, serving both REST (`/api/v1/*`) and MCP JSON-RPC (`/mcp`) from shared domain services backed by **PostgreSQL 16** and **Redis 7**.
2. **Local Personal Mode (Docker + `knn` CLI):**
   - Runs the full Docker stack locally (`KNN_MODE=local`, `infra/compose.local.yaml`) bound to `127.0.0.1`, auto-authenticating a personal workspace with zero login friction, dynamically configurable quotas/LLM models (including host **Ollama** via `host.docker.internal`), and local HTTP/stdio MCP.

## Domain Modules

Each backend module under `backend/src/knn/modules/` owns its business rules and persistence logic:

- **`identity`**: User accounts, Argon2id password hashing, JWT access/refresh rotation, Email OTP verification, Google OAuth2, and admin bootstrap.
- **`repositories`**: Knowledge repository CRUD, visibility (`private`/`public`), sample repos, cloning, and configurable quotas.
- **`knowledge_graph`**: Nodes, aliases, ordered sections, N–N categories, **Hybrid Directed & Labeled Edges** (`is_directed`, `relation_type`), code anchors (`metadata` JSONB), `pg_trgm`/`unaccent`/FTS search, `WITH RECURSIVE` impact traversal (`upstream`/`downstream`/`both`), and `node_revisions` revert history.
- **`community`**: Upvote-only endorsements, app reviews, violation reports, and per-user view preferences.
- **`import_export`**: Clean JSON v1.0 export, JSON/CSV/XLSX import, and 4-strategy bulk graph merge (`merge_append`, `skip`, `overwrite`, `fail`).
- **`ai`**: Graph-grounded AI Agent loop (OpenRouter, OpenAI, Ollama, or `grounded_local` fallback), session CRUD, daily model quotas, and `change_proposals`.
- **`mcp_access` & `interfaces/mcp`**: Scoped MCP tokens (Key X), 3-tier L0/L1/L2 Markdown wire format, Dual-Mode Mutation Router (`review` vs `auto`), and project workflow prompts.
- **`administration`**: Live telemetry, capacity alerts, user moderation, report resolution, and audit logs.

See [Production Deployment (Vercel + AWS VPS)](../operations/DEPLOYMENT.md), [Data Model](DATA_MODEL.md), and the [PostgreSQL Migration Runbook](../../backend/migrations/README.md).
