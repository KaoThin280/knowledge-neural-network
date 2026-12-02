---
title: "Rule: Scale Cap <= 500 Nodes & AWS VPS Resource Budget"
category: "Decision & Rule"
aliases: ["500 Node Cap", "VPS Budget Rule"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Rule: Scale Cap <= 500 Nodes & AWS VPS Resource Budget

**Brief:** Repositories are capped at <= 500 nodes in Server Mode (KNN_NODE_QUOTA=500) so PostgreSQL + Redis run comfortably on 2 vCPU / 4 GB RAM / 15 GB disk without vector DBs.
**Files:** `backend/src/knn/core/config.py`, `infra/compose.yaml`, `infra/compose.app.yaml`, `infra/api/Dockerfile`
**Symbols:** `Settings`, `KNN_NODE_QUOTA`, `KNN_MAX_MCP_BODY_BYTES`

## Description
Architectural decision capping Server Mode repositories at 500 nodes (`KNN_NODE_QUOTA=500`, `KNN_USER_REPO_QUOTA=2`, `KNN_MAX_MCP_BODY_BYTES=2097152`, `KNN_MAX_IMPORT_BODY_BYTES=10485760`) while keeping Local Mode unlimited (`0`). Deliberately avoids heavy ML/embedding or vector-DB sidecars so the entire backend fits in 2 vCPU / 4 GB RAM.

## Implementation & Invariants
PostgreSQL weighted FTS + `pg_trgm` + directed BFS provides deterministic sub-50ms retrieval at <= 500 nodes.

## Links
- Incoming `enforces` <- [[Split_Deployment_Topology_Vercel_AWS_VPS|Split Deployment Topology (Vercel + AWS VPS)]]
- Index: [[INDEX]]
