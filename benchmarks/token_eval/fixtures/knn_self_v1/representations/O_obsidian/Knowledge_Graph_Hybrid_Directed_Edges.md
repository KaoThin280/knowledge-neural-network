---
title: "Knowledge Graph Hybrid Directed Edges"
category: "Module"
aliases: ["upsert_edge", "create_edge", "update_edge", "normalize_relation_type"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Knowledge Graph Hybrid Directed Edges

**Brief:** Creates, updates, flips, and deletes undirected or directed labeled edges honoring Migration 006 partial unique indexes.
**Files:** `backend/src/knn/modules/knowledge_graph/service.py`
**Symbols:** `upsert_edge`, `create_edge`, `update_edge`, `delete_edge`, `unlink_edges`, `normalize_relation_type`

## Description
Implements `upsert_edge`, `create_edge`, `update_edge`, `delete_edge`, `unlink_edges`, and `normalize_relation_type` in `backend/src/knn/modules/knowledge_graph/service.py`. Canonicalizes undirected pairs (`least`/`greatest`) and preserves direction (`node_a_id -> node_b_id`) for directed edges with 1..64 char `relation_type`.

## Implementation & Invariants
Directly called by `modules/import_export/service.py` and `interfaces/mcp/server.py` (`_tool_manage_edges`, `_tool_sync_project_delta`).

## Links
- Outgoing `calls` -> [[Repository_Lifecycle_Quota_Service|Repository Lifecycle & Quota Service]]
- Outgoing `calls` -> [[Knowledge_Graph_Node_Resolution_Auto_Link|Knowledge Graph Node Resolution & Auto-Link]]
- Outgoing `calls` -> [[Redis_Cache_Repo_Invalidation|Redis Cache & Repo Invalidation]]
- Outgoing `writes_to` -> [[Table_edges_Hybrid_Directed_Labeled|Table: edges (Hybrid Directed & Labeled)]]
- Outgoing `enforces` -> [[Rule_Migration_006_Directed_vs_Undirected_Edge_Uniqueness|Rule: Migration 006 Directed vs Undirected Edge Uniqueness]]
- Incoming `calls` <- [[Knowledge_Graph_Node_CRUD|Knowledge Graph Node CRUD]]
- Incoming `calls` <- [[Knowledge_Graph_Node_Resolution_Auto_Link|Knowledge Graph Node Resolution & Auto-Link]]
- Incoming `calls` <- [[Knowledge_Graph_Project_Digest_Delta_Sync|Knowledge Graph Project Digest & Delta Sync]]
- Incoming `calls` <- [[Graph_Import_Blueprint_Merge_Service|Graph Import & Blueprint Merge Service]]
- Incoming `calls` <- [[HTTP_API_v1_Router_Body_Guardrails|HTTP API v1 Router & Body Guardrails]]
- Incoming `calls` <- [[MCP_Mutation_Project_Sync_Tools|MCP Mutation & Project Sync Tools]]
- Index: [[INDEX]]
