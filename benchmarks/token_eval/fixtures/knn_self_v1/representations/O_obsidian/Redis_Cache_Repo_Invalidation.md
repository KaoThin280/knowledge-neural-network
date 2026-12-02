---
title: "Redis Cache & Repo Invalidation"
category: "Module"
aliases: ["redis_cache.py", "RedisCache", "invalidate_repo"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Redis Cache & Repo Invalidation

**Brief:** Redis-backed snapshot/search cache with repository-scoped invalidation (cache.invalidate_repo), rate-limiting helpers, and latency percentiles.
**Files:** `backend/src/knn/infrastructure/cache/redis_cache.py`
**Symbols:** `RedisCache`, `cache`, `invalidate_repo`, `_percentile`

## Description
Implements `RedisCache` singleton `cache` in `backend/src/knn/infrastructure/cache/redis_cache.py`. Exposes `invalidate_repo(repo_id)` to evict cached graph snapshots and digests after any node, edge, repo, import, or admin mutation.

## Implementation & Invariants
Directly invoked by 6 modules: `knowledge_graph/service.py`, `repositories/service.py`, `import_export/service.py`, `ai/service.py`, `administration/service.py`, and `interfaces/mcp/server.py`.

## Links
- Outgoing `depends_on` -> [[Core_Settings_Secret_Loader|Core Settings & Secret Loader]]
- Incoming `depends_on` <- [[Split_Deployment_Topology_Vercel_AWS_VPS|Split Deployment Topology (Vercel + AWS VPS)]]
- Incoming `calls` <- [[Identity_Auth_Service|Identity & Auth Service]]
- Incoming `calls` <- [[Repository_Lifecycle_Quota_Service|Repository Lifecycle & Quota Service]]
- Incoming `calls` <- [[Knowledge_Graph_Node_CRUD|Knowledge Graph Node CRUD]]
- Incoming `calls` <- [[Knowledge_Graph_Hybrid_Directed_Edges|Knowledge Graph Hybrid Directed Edges]]
- Incoming `calls` <- [[Knowledge_Graph_Project_Digest_Delta_Sync|Knowledge Graph Project Digest & Delta Sync]]
- Incoming `calls` <- [[Graph_Import_Blueprint_Merge_Service|Graph Import & Blueprint Merge Service]]
- Incoming `calls` <- [[AI_Assistant_Proposal_Workflow_Service|AI Assistant & Proposal Workflow Service]]
- Incoming `calls` <- [[Community_Voting_Reviews_Preferences|Community Voting, Reviews & Preferences]]
- Incoming `calls` <- [[Admin_Governance_Analytics_Service|Admin Governance & Analytics Service]]
- Incoming `calls` <- [[Infrastructure_Container_Monitoring|Infrastructure & Container Monitoring]]
- Incoming `calls` <- [[MCP_Mutation_Project_Sync_Tools|MCP Mutation & Project Sync Tools]]
- Index: [[INDEX]]
