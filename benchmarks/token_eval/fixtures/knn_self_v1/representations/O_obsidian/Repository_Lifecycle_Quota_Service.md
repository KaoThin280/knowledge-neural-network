---
title: "Repository Lifecycle & Quota Service"
category: "Module"
aliases: ["repositories/service.py", "create_repo", "get_repo_for_read"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Repository Lifecycle & Quota Service

**Brief:** Repository CRUD, visibility access guards (get_repo_for_read/write), Server vs Local quota enforcement, and view/vote decoration.
**Files:** `backend/src/knn/modules/repositories/service.py`
**Symbols:** `create_repo`, `get_repo_for_read`, `get_repo_for_write`, `_effective_repo_quota`, `list_my_repos`, `list_public_repos`

## Description
Implements `create_repo`, `update_repo`, `delete_repo`, `get_repo_for_read`, `get_repo_for_write`, `list_my_repos`, `list_public_repos`, and `_effective_repo_quota` in `backend/src/knn/modules/repositories/service.py`.

## Implementation & Invariants
Calls `cache.invalidate_repo` on repository mutations and enforces optimistic concurrency via `_check_version`.

## Links
- Outgoing `depends_on` -> [[Core_Settings_Secret_Loader|Core Settings & Secret Loader]]
- Outgoing `calls` -> [[Text_Normalization_UUID_Guard|Text Normalization & UUID Guard]]
- Outgoing `calls` -> [[Redis_Cache_Repo_Invalidation|Redis Cache & Repo Invalidation]]
- Outgoing `writes_to` -> [[Table_repositories|Table: repositories]]
- Outgoing `reads_from` -> [[Table_repository_votes_app_reviews_user_view_preferences|Table: repository_votes, app_reviews & user_view_preferences]]
- Incoming `calls` <- [[Knowledge_Graph_Node_CRUD|Knowledge Graph Node CRUD]]
- Incoming `calls` <- [[Knowledge_Graph_Hybrid_Directed_Edges|Knowledge Graph Hybrid Directed Edges]]
- Incoming `calls` <- [[Knowledge_Graph_Weighted_Search_Engine|Knowledge Graph Weighted Search Engine]]
- Incoming `calls` <- [[Knowledge_Graph_Traversal_Impact_Engine|Knowledge Graph Traversal & Impact Engine]]
- Incoming `calls` <- [[Graph_Import_Blueprint_Merge_Service|Graph Import & Blueprint Merge Service]]
- Incoming `calls` <- [[AI_Assistant_Proposal_Workflow_Service|AI Assistant & Proposal Workflow Service]]
- Incoming `calls` <- [[MCP_Access_Key_X_Authorization_Service|MCP Access & Key X Authorization Service]]
- Incoming `calls` <- [[Community_Voting_Reviews_Preferences|Community Voting, Reviews & Preferences]]
- Incoming `calls` <- [[Admin_Governance_Analytics_Service|Admin Governance & Analytics Service]]
- Incoming `calls` <- [[Seed_Data_Community_Bootstrapper|Seed Data & Community Bootstrapper]]
- Incoming `calls` <- [[HTTP_API_v1_Router_Body_Guardrails|HTTP API v1 Router & Body Guardrails]]
- Index: [[INDEX]]
