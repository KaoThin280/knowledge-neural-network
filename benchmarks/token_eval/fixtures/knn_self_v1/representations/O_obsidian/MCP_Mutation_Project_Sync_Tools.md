---
title: "MCP Mutation & Project Sync Tools"
category: "API & Contract"
aliases: ["sync_project_delta", "ingest_project_blueprint", "manage_edges", "upsert_node"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# MCP Mutation & Project Sync Tools

**Brief:** Write-side MCP tools routed via Dual-Mode Mutation Router for incremental delta sync, blueprint ingestion, section patching, and directed edge updates.
**Files:** `backend/src/knn/interfaces/mcp/server.py`
**Symbols:** `_tool_sync_project_delta`, `_tool_ingest_project_blueprint`, `_tool_upsert_node`, `_tool_patch_node_section`, `_tool_manage_edges`, `_tool_batch_merge_graph`

## Description
Implements `_tool_sync_project_delta`, `_tool_ingest_project_blueprint`, `_tool_upsert_node`, `_tool_patch_node_section`, `_tool_manage_edges`, `_tool_batch_merge_graph`, and `_tool_delete_node` in `backend/src/knn/interfaces/mcp/server.py`. `sync_project_delta` and `ingest_project_blueprint` are the 2 write tools in the `compact` profile (omitted automatically for read-only Key X tokens).

## Implementation & Invariants
Invalidates Redis cache (`cache.invalidate_repo`) and records `node_revisions` when auto-applied.

## Links
- Outgoing `calls` -> [[Knowledge_Graph_Node_CRUD|Knowledge Graph Node CRUD]]
- Outgoing `calls` -> [[Knowledge_Graph_Node_Resolution_Auto_Link|Knowledge Graph Node Resolution & Auto-Link]]
- Outgoing `calls` -> [[Knowledge_Graph_Hybrid_Directed_Edges|Knowledge Graph Hybrid Directed Edges]]
- Outgoing `calls` -> [[Knowledge_Graph_Project_Digest_Delta_Sync|Knowledge Graph Project Digest & Delta Sync]]
- Outgoing `calls` -> [[Graph_Import_Blueprint_Merge_Service|Graph Import & Blueprint Merge Service]]
- Outgoing `calls` -> [[AI_Assistant_Proposal_Workflow_Service|AI Assistant & Proposal Workflow Service]]
- Outgoing `calls` -> [[Redis_Cache_Repo_Invalidation|Redis Cache & Repo Invalidation]]
- Incoming `orchestrates` <- [[MCP_JSON_RPC_2_0_Server_Profile_Router|MCP JSON-RPC 2.0 Server & Profile Router]]
- Incoming `calls` <- [[Workflow_Project_P_Ingest_Blueprint_Bootstrap|Workflow: Project P Ingest & Blueprint Bootstrap]]
- Incoming `calls` <- [[Workflow_Post_Task_Delta_Sync_Drift_Detection|Workflow: Post-Task Delta Sync & Drift Detection]]
- Index: [[INDEX]]
