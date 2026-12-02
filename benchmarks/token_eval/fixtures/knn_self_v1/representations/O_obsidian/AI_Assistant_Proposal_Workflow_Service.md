---
title: "AI Assistant & Proposal Workflow Service"
category: "Module"
aliases: ["ai/service.py", "create_proposal", "PROPOSAL_TTL_MINUTES"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# AI Assistant & Proposal Workflow Service

**Brief:** In-app graph-grounded AI chat tool loop (MAX_TOOL_ROUNDS=4) and BR-17 change_proposals lifecycle (PROPOSAL_TTL_MINUTES=30).
**Files:** `backend/src/knn/modules/ai/service.py`
**Symbols:** `SUPPORTED_PROPOSAL_OPS`, `PROPOSAL_TTL_MINUTES`, `MAX_TOOL_ROUNDS`, `create_proposal`, `list_proposals`

## Description
Implements conversation persistence (`ai_conversations`, `ai_messages`), daily quota tracking (`ai_daily_usage`), bounded tool rounds (`MAX_TOOL_ROUNDS = 4`), and BR-17 change proposals (`SUPPORTED_PROPOSAL_OPS`, `PROPOSAL_TTL_MINUTES = 30`, `create_proposal`, `list_proposals`, approve/reject) in `backend/src/knn/modules/ai/service.py`.

## Implementation & Invariants
Calls `graph_service.resolve_node_ref` and `cache.invalidate_repo` when approving proposals into live graph state.

## Links
- Outgoing `depends_on` -> [[Core_Settings_Secret_Loader|Core Settings & Secret Loader]]
- Outgoing `depends_on` -> [[Local_TOML_Configuration_Engine|Local TOML Configuration Engine]]
- Outgoing `calls` -> [[Repository_Lifecycle_Quota_Service|Repository Lifecycle & Quota Service]]
- Outgoing `calls` -> [[Knowledge_Graph_Node_Resolution_Auto_Link|Knowledge Graph Node Resolution & Auto-Link]]
- Outgoing `calls` -> [[Knowledge_Graph_Node_CRUD|Knowledge Graph Node CRUD]]
- Outgoing `calls` -> [[Knowledge_Graph_Weighted_Search_Engine|Knowledge Graph Weighted Search Engine]]
- Outgoing `calls` -> [[Redis_Cache_Repo_Invalidation|Redis Cache & Repo Invalidation]]
- Outgoing `writes_to` -> [[Table_change_proposals|Table: change_proposals]]
- Outgoing `writes_to` -> [[Table_ai_conversations_ai_messages_ai_daily_usage|Table: ai_conversations, ai_messages & ai_daily_usage]]
- Incoming `calls` <- [[HTTP_API_v1_Router_Body_Guardrails|HTTP API v1 Router & Body Guardrails]]
- Incoming `calls` <- [[MCP_Mutation_Project_Sync_Tools|MCP Mutation & Project Sync Tools]]
- Index: [[INDEX]]
