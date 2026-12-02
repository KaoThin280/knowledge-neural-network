---
title: "HTTP API v1 Router & Body Guardrails"
category: "API & Contract"
aliases: ["api_v1.py", "FastAPI app", "/api/v1", "/mcp"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# HTTP API v1 Router & Body Guardrails

**Brief:** FastAPI application exposing /api/v1/* REST endpoints, POST /mcp JSON-RPC endpoint (with ?profile & ?structured resolution and 2 MiB body cap), and POST /api/v1/repositories/{id}/drift.
**Files:** `backend/src/knn/interfaces/http/api_v1.py`
**Symbols:** `app`, `POST /mcp`, `POST /api/v1/repositories/{repo_id}/drift`

## Description
Primary HTTP interface in `backend/src/knn/interfaces/http/api_v1.py`. Enforces per-route request body caps (`KNN_MAX_JSON_BODY_BYTES=512KB` for standard JSON, `KNN_MAX_MCP_BODY_BYTES=2MiB` for `/mcp`, `KNN_MAX_IMPORT_BODY_BYTES=10MB` for imports), resolves MCP profile (`?profile` > `X-KNN-MCP-Profile` > local/server default `compact`), resolves `include_structured_content`, authenticates JWT or Key X tokens, and exposes stale-anchor drift checks.

## Implementation & Invariants
Delegates business logic cleanly to domain modules and `interfaces/mcp/server.py:handle_mcp_rpc`.

## Links
- Outgoing `depends_on` -> [[Core_Settings_Secret_Loader|Core Settings & Secret Loader]]
- Outgoing `depends_on` -> [[Local_TOML_Configuration_Engine|Local TOML Configuration Engine]]
- Outgoing `calls` -> [[PostgreSQL_Connection_Pool|PostgreSQL Connection Pool]]
- Outgoing `calls` -> [[Identity_Auth_Service|Identity & Auth Service]]
- Outgoing `calls` -> [[Repository_Lifecycle_Quota_Service|Repository Lifecycle & Quota Service]]
- Outgoing `calls` -> [[Knowledge_Graph_Node_CRUD|Knowledge Graph Node CRUD]]
- Outgoing `calls` -> [[Knowledge_Graph_Hybrid_Directed_Edges|Knowledge Graph Hybrid Directed Edges]]
- Outgoing `calls` -> [[Knowledge_Graph_Weighted_Search_Engine|Knowledge Graph Weighted Search Engine]]
- Outgoing `calls` -> [[Knowledge_Graph_Traversal_Impact_Engine|Knowledge Graph Traversal & Impact Engine]]
- Outgoing `calls` -> [[Knowledge_Graph_Project_Digest_Delta_Sync|Knowledge Graph Project Digest & Delta Sync]]
- Outgoing `calls` -> [[Graph_Import_Blueprint_Merge_Service|Graph Import & Blueprint Merge Service]]
- Outgoing `calls` -> [[Tabular_CSV_XLSX_Importer|Tabular CSV & XLSX Importer]]
- Outgoing `calls` -> [[AI_Assistant_Proposal_Workflow_Service|AI Assistant & Proposal Workflow Service]]
- Outgoing `calls` -> [[MCP_Access_Key_X_Authorization_Service|MCP Access & Key X Authorization Service]]
- Outgoing `calls` -> [[Community_Voting_Reviews_Preferences|Community Voting, Reviews & Preferences]]
- Outgoing `calls` -> [[Admin_Governance_Analytics_Service|Admin Governance & Analytics Service]]
- Outgoing `calls` -> [[MCP_JSON_RPC_2_0_Server_Profile_Router|MCP JSON-RPC 2.0 Server & Profile Router]]
- Outgoing `enforces` -> [[Rule_MCP_Compact_Profile_Default_No_structuredContent_Bloat|Rule: MCP Compact Profile Default & No structuredContent Bloat]]
- Incoming `serves` <- [[KNN_System_Overview|KNN System Overview]]
- Incoming `orchestrates` <- [[Split_Deployment_Topology_Vercel_AWS_VPS|Split Deployment Topology (Vercel + AWS VPS)]]
- Incoming `orchestrates` <- [[Local_Personal_Mode_Runtime|Local Personal Mode Runtime]]
- Incoming `calls` <- [[CLI_Stdio_Bridge_Zero_LLM_Scanner|CLI Stdio Bridge & Zero-LLM Scanner]]
- Incoming `calls` <- [[Frontend_HTTP_API_Client|Frontend HTTP API Client]]
- Incoming `calls` <- [[Workflow_Post_Task_Delta_Sync_Drift_Detection|Workflow: Post-Task Delta Sync & Drift Detection]]
- Index: [[INDEX]]
