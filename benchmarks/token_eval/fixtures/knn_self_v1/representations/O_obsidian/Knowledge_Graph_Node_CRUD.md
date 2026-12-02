---
title: "Knowledge Graph Node CRUD"
category: "Module"
aliases: ["create_node", "update_node", "delete_node", "patch_node_section"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Knowledge Graph Node CRUD

**Brief:** Transactional node creation, optimistic-locked updates, section patching, deletion with neighbor reconnection, and full graph snapshot loading.
**Files:** `backend/src/knn/modules/knowledge_graph/service.py`
**Symbols:** `create_node`, `update_node`, `delete_node`, `patch_node_section`, `get_node`, `get_snapshot`

## Description
Implements `create_node`, `update_node`, `delete_node`, `patch_node_section`, `get_node`, and `get_snapshot` in `backend/src/knn/modules/knowledge_graph/service.py`. Enforces node quotas (`<= 500` in Server Mode), bumps repository version, and invalidates Redis cache via `cache.invalidate_repo`.

## Implementation & Invariants
Processes inline `[[Node]]` references on create/update and caches snapshots in Redis.

## Links
- Outgoing `calls` -> [[Repository_Lifecycle_Quota_Service|Repository Lifecycle & Quota Service]]
- Outgoing `calls` -> [[Text_Normalization_UUID_Guard|Text Normalization & UUID Guard]]
- Outgoing `calls` -> [[Redis_Cache_Repo_Invalidation|Redis Cache & Repo Invalidation]]
- Outgoing `calls` -> [[Knowledge_Graph_Hybrid_Directed_Edges|Knowledge Graph Hybrid Directed Edges]]
- Outgoing `writes_to` -> [[Table_nodes_node_aliases|Table: nodes & node_aliases]]
- Outgoing `writes_to` -> [[Table_node_sections|Table: node_sections]]
- Outgoing `writes_to` -> [[Table_categories_node_categories|Table: categories & node_categories]]
- Outgoing `writes_to` -> [[Table_repositories|Table: repositories]]
- Incoming `calls` <- [[Knowledge_Graph_Project_Digest_Delta_Sync|Knowledge Graph Project Digest & Delta Sync]]
- Incoming `calls` <- [[Graph_Import_Blueprint_Merge_Service|Graph Import & Blueprint Merge Service]]
- Incoming `calls` <- [[AI_Assistant_Proposal_Workflow_Service|AI Assistant & Proposal Workflow Service]]
- Incoming `calls` <- [[HTTP_API_v1_Router_Body_Guardrails|HTTP API v1 Router & Body Guardrails]]
- Incoming `calls` <- [[MCP_Discovery_Retrieval_Tools|MCP Discovery & Retrieval Tools]]
- Incoming `calls` <- [[MCP_Mutation_Project_Sync_Tools|MCP Mutation & Project Sync Tools]]
- Index: [[INDEX]]
