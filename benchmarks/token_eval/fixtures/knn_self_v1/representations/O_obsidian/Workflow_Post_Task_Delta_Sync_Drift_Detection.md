---
title: "Workflow: Post-Task Delta Sync & Drift Detection"
category: "Workflow"
aliases: ["sync-delta", "Drift Detection"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Workflow: Post-Task Delta Sync & Drift Detection

**Brief:** Incrementally updates touched nodes, sections, edges, commit_sha, and file_hashes via sync_project_delta and detects stale anchors via POST /drift.
**Files:** `backend/src/knn/interfaces/mcp/server.py`, `backend/src/knn/interfaces/http/api_v1.py`, `backend/src/knn/modules/knowledge_graph/service.py`
**Symbols:** `_tool_sync_project_delta`, `sync_project_delta`, `record_revision`

## Description
After a coding task lands, agents call MCP `sync_project_delta` to persist changed anchors and record `node_revisions`. Subsequent sessions or CI can call `POST /api/v1/repositories/{repo_id}/drift` with current file hashes from `knn scan` to pinpoint stale nodes.

## Implementation & Invariants
Keeps knowledge graph synchronized across fresh chat sessions at low incremental token cost.

## Links
- Outgoing `calls` -> [[MCP_Mutation_Project_Sync_Tools|MCP Mutation & Project Sync Tools]]
- Outgoing `calls` -> [[Knowledge_Graph_Project_Digest_Delta_Sync|Knowledge Graph Project Digest & Delta Sync]]
- Outgoing `calls` -> [[HTTP_API_v1_Router_Body_Guardrails|HTTP API v1 Router & Body Guardrails]]
- Index: [[INDEX]]
