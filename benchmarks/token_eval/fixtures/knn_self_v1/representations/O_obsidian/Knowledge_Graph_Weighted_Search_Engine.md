---
title: "Knowledge Graph Weighted Search Engine"
category: "Module"
aliases: ["search_nodes", "pg_trgm", "FTS Search"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Knowledge Graph Weighted Search Engine

**Brief:** PostgreSQL weighted full-text + pg_trgm trigram search across node names, aliases, briefs, descriptions, sections, and code anchors (files, symbols, endpoints) with LIKE fallback.
**Files:** `backend/src/knn/modules/knowledge_graph/service.py`
**Symbols:** `search_nodes`, `_search_nodes_like_fallback`, `_build_snippet`

## Description
Implements `search_nodes`, `_search_nodes_like_fallback`, and `_build_snippet` in `backend/src/knn/modules/knowledge_graph/service.py`. Ranks matches using PostgreSQL `ts_rank_cd` + `similarity()` + exact/prefix bonuses across names, aliases, briefs, descriptions, `node_sections`, and JSONB `metadata` code anchors (`files`, `symbols`, `endpoints`) — requiring zero vector DBs.

## Implementation & Invariants
Designed to stay fast and low-RAM on a 2 vCPU / 4 GB RAM VPS at <= 500 nodes per repository.

## Links
- Outgoing `calls` -> [[Repository_Lifecycle_Quota_Service|Repository Lifecycle & Quota Service]]
- Outgoing `calls` -> [[Text_Normalization_UUID_Guard|Text Normalization & UUID Guard]]
- Outgoing `reads_from` -> [[Table_nodes_node_aliases|Table: nodes & node_aliases]]
- Outgoing `reads_from` -> [[Table_node_sections|Table: node_sections]]
- Outgoing `reads_from` -> [[Table_categories_node_categories|Table: categories & node_categories]]
- Incoming `calls` <- [[AI_Assistant_Proposal_Workflow_Service|AI Assistant & Proposal Workflow Service]]
- Incoming `calls` <- [[HTTP_API_v1_Router_Body_Guardrails|HTTP API v1 Router & Body Guardrails]]
- Incoming `calls` <- [[MCP_Discovery_Retrieval_Tools|MCP Discovery & Retrieval Tools]]
- Index: [[INDEX]]
