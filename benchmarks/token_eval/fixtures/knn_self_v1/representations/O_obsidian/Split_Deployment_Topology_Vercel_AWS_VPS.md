---
title: "Split Deployment Topology (Vercel + AWS VPS)"
category: "Architecture"
aliases: ["Deployment", "VPS Docker Stack", "compose.yaml"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Split Deployment Topology (Vercel + AWS VPS)

**Brief:** Static ES Module frontend on Vercel paired with single-host Docker Compose backend (API, PostgreSQL 16, Redis, docker-proxy) tuned for 2 vCPU / 4 GB RAM / 15 GB disk.
**Files:** `infra/compose.yaml`, `infra/compose.app.yaml`, `infra/api/Dockerfile`
**Symbols:** `uvicorn`, `postgres`, `redis`, `docker-proxy`

## Description
Separates static frontend delivery (`frontend/app/` on Vercel with strict CSP) from the stateful Docker Compose backend on an AWS VPS (2 vCPU, 4 GB RAM, 15 GB disk). Container budgets allocate 1280m to PostgreSQL, 1024m to FastAPI (single uvicorn worker with `--limit-concurrency 64`), 128m to Redis, and 64m to pinned `tecnativa/docker-socket-proxy:0.3.2`.

## Implementation & Invariants
PostgreSQL 16 runs with `effective_cache_size=768MB`, `max_wal_size=512MB`, `random_page_cost=1.1`, `idle_in_transaction_session_timeout=60s`, and `statement_timeout=30000` to stay safely within VPS limits.

## Links
- Outgoing `orchestrates` -> [[HTTP_API_v1_Router_Body_Guardrails|HTTP API v1 Router & Body Guardrails]]
- Outgoing `depends_on` -> [[PostgreSQL_Connection_Pool|PostgreSQL Connection Pool]]
- Outgoing `depends_on` -> [[Redis_Cache_Repo_Invalidation|Redis Cache & Repo Invalidation]]
- Outgoing `enforces` -> [[Rule_Scale_Cap_500_Nodes_AWS_VPS_Resource_Budget|Rule: Scale Cap <= 500 Nodes & AWS VPS Resource Budget]]
- Incoming `orchestrates` <- [[KNN_System_Overview|KNN System Overview]]
- Index: [[INDEX]]
