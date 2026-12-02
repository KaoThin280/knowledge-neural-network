---
title: "Knowledge Graph Project Digest & Delta Sync"
category: "Module"
aliases: ["get_project_digest", "sync_project_delta", "record_revision", "normalize_node_metadata"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Knowledge Graph Project Digest & Delta Sync

**Brief:** Compact repository digest generation, incremental delta synchronization with file_hashes/commit_sha drift metadata, and node_revisions 1-click undo audit history.
**Files:** `backend/src/knn/modules/knowledge_graph/service.py`
**Symbols:** `get_project_digest`, `sync_project_delta`, `record_revision`, `list_revisions`, `normalize_node_metadata`

## Description
Implements `get_project_digest`, `sync_project_delta`, `record_revision`, `list_revisions`, and `normalize_node_metadata` in `backend/src/knn/modules/knowledge_graph/service.py`. Validates code-anchor metadata keys (`node_type`, `files`, `symbols`, `endpoints`, `commit_sha`, `file_hashes`, `last_synced_at`) and records before/after snapshots for rollback.

## Implementation & Invariants
Calls `cache.invalidate_repo` after applying delta nodes, sections, and edges.

## Links
- Outgoing `calls` -> [[Knowledge_Graph_Node_CRUD|Knowledge Graph Node CRUD]]
- Outgoing `calls` -> [[Knowledge_Graph_Node_Resolution_Auto_Link|Knowledge Graph Node Resolution & Auto-Link]]
- Outgoing `calls` -> [[Knowledge_Graph_Hybrid_Directed_Edges|Knowledge Graph Hybrid Directed Edges]]
- Outgoing `calls` -> [[Redis_Cache_Repo_Invalidation|Redis Cache & Repo Invalidation]]
- Outgoing `writes_to` -> [[Table_node_revisions|Table: node_revisions]]
- Outgoing `writes_to` -> [[Table_repositories|Table: repositories]]
- Incoming `calls` <- [[HTTP_API_v1_Router_Body_Guardrails|HTTP API v1 Router & Body Guardrails]]
- Incoming `calls` <- [[MCP_Discovery_Retrieval_Tools|MCP Discovery & Retrieval Tools]]
- Incoming `calls` <- [[MCP_Mutation_Project_Sync_Tools|MCP Mutation & Project Sync Tools]]
- Incoming `calls` <- [[Workflow_Post_Task_Delta_Sync_Drift_Detection|Workflow: Post-Task Delta Sync & Drift Detection]]
- Index: [[INDEX]]
