---
title: "PostgreSQL Connection Pool"
category: "Module"
aliases: ["pool.py", "db_transaction", "init_pool"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# PostgreSQL Connection Pool

**Brief:** psycopg3 connection pool lifecycle, transactional context manager db_transaction, health checks, and pool utilization metrics.
**Files:** `backend/src/knn/infrastructure/database/pool.py`
**Symbols:** `init_pool`, `close_pool`, `db_transaction`, `check_db_health`, `get_pool_metrics`

## Description
Manages PostgreSQL 16 connections via `init_pool`, `close_pool`, `db_transaction`, `check_db_health`, and `get_pool_metrics` in `backend/src/knn/infrastructure/database/pool.py`.

## Implementation & Invariants
All HTTP endpoints and MCP tool calls execute inside `db_transaction()` for atomic commit/rollback.

## Links
- Outgoing `depends_on` -> [[Core_Settings_Secret_Loader|Core Settings & Secret Loader]]
- Incoming `depends_on` <- [[Split_Deployment_Topology_Vercel_AWS_VPS|Split Deployment Topology (Vercel + AWS VPS)]]
- Incoming `calls` <- [[Infrastructure_Container_Monitoring|Infrastructure & Container Monitoring]]
- Incoming `calls` <- [[HTTP_API_v1_Router_Body_Guardrails|HTTP API v1 Router & Body Guardrails]]
- Index: [[INDEX]]
