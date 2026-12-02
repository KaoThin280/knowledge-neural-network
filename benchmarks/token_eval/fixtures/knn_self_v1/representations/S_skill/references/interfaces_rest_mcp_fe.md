# HTTP API v1, MCP JSON-RPC 2.0 Server & Zero-Build Frontend ES Modules

## HTTP API v1 Router & Body Guardrails
- **Category:** API & Contract
- **Brief:** FastAPI application exposing /api/v1/* REST endpoints, POST /mcp JSON-RPC endpoint (with ?profile & ?structured resolution and 2 MiB body cap), and POST /api/v1/repositories/{id}/drift.
- **Files:** `backend/src/knn/interfaces/http/api_v1.py` | **Symbols:** `app`, `POST /mcp`, `POST /api/v1/repositories/{repo_id}/drift`
- **Description:** Primary HTTP interface in `backend/src/knn/interfaces/http/api_v1.py`. Enforces per-route request body caps (`KNN_MAX_JSON_BODY_BYTES=512KB` for standard JSON, `KNN_MAX_MCP_BODY_BYTES=2MiB` for `/mcp`, `KNN_MAX_IMPORT_BODY_BYTES=10MB` for imports), resolves MCP profile (`?profile` > `X-KNN-MCP-Profile` > local/server default `compact`), resolves `include_structured_content`, authenticates JWT or Key X tokens, and exposes stale-anchor drift checks.
- **Implementation & Invariants:** Delegates business logic cleanly to domain modules and `interfaces/mcp/server.py:handle_mcp_rpc`.
- **Outgoing:** -> [depends_on] Core Settings & Secret Loader; -> [depends_on] Local TOML Configuration Engine; -> [calls] PostgreSQL Connection Pool; -> [calls] Identity & Auth Service; -> [calls] Repository Lifecycle & Quota Service; -> [calls] Knowledge Graph Node CRUD; -> [calls] Knowledge Graph Hybrid Directed Edges; -> [calls] Knowledge Graph Weighted Search Engine; -> [calls] Knowledge Graph Traversal & Impact Engine; -> [calls] Knowledge Graph Project Digest & Delta Sync; -> [calls] Graph Import & Blueprint Merge Service; -> [calls] Tabular CSV & XLSX Importer; -> [calls] AI Assistant & Proposal Workflow Service; -> [calls] MCP Access & Key X Authorization Service; -> [calls] Community Voting, Reviews & Preferences; -> [calls] Admin Governance & Analytics Service; -> [calls] MCP JSON-RPC 2.0 Server & Profile Router; -> [enforces] Rule: MCP Compact Profile Default & No structuredContent Bloat
- **Incoming:** <- [serves] KNN System Overview; <- [orchestrates] Split Deployment Topology (Vercel + AWS VPS); <- [orchestrates] Local Personal Mode Runtime; <- [calls] CLI Stdio Bridge & Zero-LLM Scanner; <- [calls] Frontend HTTP API Client; <- [calls] Workflow: Post-Task Delta Sync & Drift Detection

## MCP JSON-RPC 2.0 Server & Profile Router
- **Category:** API & Contract
- **Brief:** MCP JSON-RPC 2.0 dispatcher supporting 24 handlers, compact (6-tool default, 4 read-only) vs full profiles, scope/repo guards, and built-in Project P prompts.
- **Files:** `backend/src/knn/interfaces/mcp/server.py` | **Symbols:** `handle_mcp_rpc`, `TOOL_DEFINITIONS`, `PROMPT_DEFINITIONS`, `AUTO_OVERWRITE_MAX_NODES`, `_effective_auto_overwrite_max_nodes`, `_enforce_repo_scope`, `_check_tool_scope`
- **Description:** Implements `handle_mcp_rpc`, `TOOL_DEFINITIONS`, `PROMPT_DEFINITIONS`, `_enforce_repo_scope`, `_check_tool_scope`, and `_dispatch_mutation` in `backend/src/knn/interfaces/mcp/server.py`. Defaults to `compact` profile (6 core tools, ~600 schema tokens, omitting `structuredContent`) while keeping all 24 handlers callable via `tools/call` and stripping internal `requiredScope` keys from `tools/list`.
- **Implementation & Invariants:** Audits every tool invocation via `core/audit.py:write_audit`.
- **Outgoing:** -> [orchestrates] MCP Discovery & Retrieval Tools; -> [orchestrates] MCP Impact & Path Tools; -> [orchestrates] MCP Mutation & Project Sync Tools; -> [calls] Audit Trail Sanitizer; -> [depends_on] Local TOML Configuration Engine; -> [implements] 3-Tier L0/L1/L2 MCP Wire Format; -> [implements] Dual-Mode Mutation Router; -> [enforces] Rule: BR-17 Dual-Mode Mutation & Auto-Overwrite Guardrail; -> [enforces] Rule: MCP Compact Profile Default & No structuredContent Bloat; -> [enforces] Rule: Key X Scope Enforcement & Credential Redirect Guard
- **Incoming:** <- [serves] KNN System Overview; <- [calls] CLI Stdio Bridge & Zero-LLM Scanner; <- [calls] HTTP API v1 Router & Body Guardrails; <- [calls] Workflow: External Key X Authorization & Auto-Binding; <- [calls] Token Evaluation Benchmark Suite

## MCP Discovery & Retrieval Tools
- **Category:** API & Contract
- **Brief:** Core read-side MCP tools returning bounded L0/L1/L2 Markdown with code anchors, symbols, and incident edges.
- **Files:** `backend/src/knn/interfaces/mcp/server.py` | **Symbols:** `_tool_get_project_digest`, `_tool_search_nodes`, `_tool_get_node`, `_tool_query_context`, `_tool_get_knowledge_map`
- **Description:** Implements `_tool_get_project_digest`, `_tool_search_nodes`, `_tool_get_node`, `_tool_query_context`, `_tool_get_knowledge_map`, and `_tool_list_repositories` in `backend/src/knn/interfaces/mcp/server.py`. `get_project_digest`, `search_nodes`, and `get_node` form the 3 read tools of the `compact` profile.
- **Implementation & Invariants:** Calls `knowledge_graph/service.py` search, snapshot, digest, and node resolution routines.
- **Outgoing:** -> [calls] Knowledge Graph Weighted Search Engine; -> [calls] Knowledge Graph Node CRUD; -> [calls] Knowledge Graph Node Resolution & Auto-Link; -> [calls] Knowledge Graph Project Digest & Delta Sync
- **Incoming:** <- [orchestrates] MCP JSON-RPC 2.0 Server & Profile Router

## MCP Impact & Path Tools
- **Category:** API & Contract
- **Brief:** Graph traversal MCP tools exposing 1-2 hop directional upstream/downstream blast-radius analysis with files, symbols, and labeled edges.
- **Files:** `backend/src/knn/interfaces/mcp/server.py` | **Symbols:** `_tool_analyze_change_impact`, `_tool_get_neighbors`, `_tool_find_path`
- **Description:** Implements `_tool_analyze_change_impact`, `_tool_get_neighbors`, and `_tool_find_path` in `backend/src/knn/interfaces/mcp/server.py`. `analyze_change_impact` is included in the 6-tool `compact` profile with a neutral, scientific tool description.
- **Implementation & Invariants:** Renders upstream callers, downstream dependencies, code-anchor files/symbols, and directed edge arrows in one bounded call.
- **Outgoing:** -> [calls] Knowledge Graph Traversal & Impact Engine; -> [calls] Knowledge Graph Node Resolution & Auto-Link
- **Incoming:** <- [orchestrates] MCP JSON-RPC 2.0 Server & Profile Router; <- [calls] Workflow: Pre-Edit Impact Analysis

## MCP Mutation & Project Sync Tools
- **Category:** API & Contract
- **Brief:** Write-side MCP tools routed via Dual-Mode Mutation Router for incremental delta sync, blueprint ingestion, section patching, and directed edge updates.
- **Files:** `backend/src/knn/interfaces/mcp/server.py` | **Symbols:** `_tool_sync_project_delta`, `_tool_ingest_project_blueprint`, `_tool_upsert_node`, `_tool_patch_node_section`, `_tool_manage_edges`, `_tool_batch_merge_graph`
- **Description:** Implements `_tool_sync_project_delta`, `_tool_ingest_project_blueprint`, `_tool_upsert_node`, `_tool_patch_node_section`, `_tool_manage_edges`, `_tool_batch_merge_graph`, and `_tool_delete_node` in `backend/src/knn/interfaces/mcp/server.py`. `sync_project_delta` and `ingest_project_blueprint` are the 2 write tools in the `compact` profile (omitted automatically for read-only Key X tokens).
- **Implementation & Invariants:** Invalidates Redis cache (`cache.invalidate_repo`) and records `node_revisions` when auto-applied.
- **Outgoing:** -> [calls] Knowledge Graph Node CRUD; -> [calls] Knowledge Graph Node Resolution & Auto-Link; -> [calls] Knowledge Graph Hybrid Directed Edges; -> [calls] Knowledge Graph Project Digest & Delta Sync; -> [calls] Graph Import & Blueprint Merge Service; -> [calls] AI Assistant & Proposal Workflow Service; -> [calls] Redis Cache & Repo Invalidation
- **Incoming:** <- [orchestrates] MCP JSON-RPC 2.0 Server & Profile Router; <- [calls] Workflow: Project P Ingest & Blueprint Bootstrap; <- [calls] Workflow: Post-Task Delta Sync & Drift Detection

## Frontend HTTP API Client
- **Category:** API & Contract
- **Brief:** Zero-build ES Module REST client resolving API_BASE from meta/window config with JWT bearer headers and token refresh.
- **Files:** `frontend/app/api.js` | **Symbols:** `API_BASE`, `api`, `getAccessToken`, `getRefreshToken`, `setTokens`, `clearTokens`, `consumeOAuthFragment`
- **Description:** Implements `API_BASE`, `api`, `getAccessToken`, `getRefreshToken`, `setTokens`, `clearTokens`, and `consumeOAuthFragment` in `frontend/app/api.js` for the Vercel-hosted static frontend.
- **Implementation & Invariants:** Connects the Vercel static UI to the AWS VPS FastAPI `/api/v1/*` endpoints.
- **Outgoing:** -> [calls] HTTP API v1 Router & Body Guardrails
- **Incoming:** <- [calls] Frontend Application Shell; <- [calls] Frontend Interactive Graph Engine; <- [calls] Frontend AI Chat & Proposal Panel; <- [calls] Frontend Account, IO & MCP Quick-Connect

## Frontend Application Shell
- **Category:** API & Contract
- **Brief:** Main zero-build ES Module SPA coordinator wiring repository selection, node inspection, graph canvas, AI panel, and account modals.
- **Files:** `frontend/app/app.js` | **Symbols:** `app`
- **Description:** Coordinates workspace state, navigation, search, node editing, and modal controllers in `frontend/app/app.js` without any bundler or framework runtime.
- **Implementation & Invariants:** Imports `api.js`, `graph.js`, `ai_panel.js`, `account_io.js`, and `markdown_renderer.js`.
- **Outgoing:** -> [calls] Frontend HTTP API Client; -> [orchestrates] Frontend Interactive Graph Engine; -> [orchestrates] Frontend AI Chat & Proposal Panel; -> [orchestrates] Frontend Account, IO & MCP Quick-Connect
- **Incoming:** <- [serves] KNN System Overview

## Frontend Interactive Graph Engine
- **Category:** API & Contract
- **Brief:** Interactive canvas/force graph renderer supporting directed edge arrows, relation labels, category colors, and impact highlighting.
- **Files:** `frontend/app/graph.js` | **Symbols:** `KnowledgeGraphEngine`, `NODE_SIZE_PERCENT`
- **Description:** Implements `KnowledgeGraphEngine` and `NODE_SIZE_PERCENT` in `frontend/app/graph.js` to visualize undirected and Migration-006 directed labeled edges.
- **Implementation & Invariants:** Consumes graph snapshots and edge directionality metadata from `api.js`.
- **Outgoing:** -> [calls] Frontend HTTP API Client; -> [reads_from] Table: edges (Hybrid Directed & Labeled)
- **Incoming:** <- [orchestrates] Frontend Application Shell

## Frontend AI Chat & Proposal Panel
- **Category:** API & Contract
- **Brief:** In-app AI chat interface with graph-grounded citations and 1-click BR-17 change proposal approval/rejection.
- **Files:** `frontend/app/ai_panel.js` | **Symbols:** `createAiPanel`
- **Description:** Implements `createAiPanel` in `frontend/app/ai_panel.js`, rendering grounded responses via `markdown_renderer.js` and managing pending `change_proposals`.
- **Implementation & Invariants:** Communicates with `/api/v1/repositories/{id}/ai/*` and proposal endpoints via `api.js`.
- **Outgoing:** -> [calls] Frontend HTTP API Client; -> [calls] Frontend Account, IO & MCP Quick-Connect
- **Incoming:** <- [orchestrates] Frontend Application Shell

## Frontend Account, IO & MCP Quick-Connect
- **Category:** API & Contract
- **Brief:** Import/export modals, Key X MCP Quick-Connect snippets (/mcp?profile=compact), Local Settings modal, and zero-innerHTML safe Markdown renderer.
- **Files:** `frontend/app/account_io.js`, `frontend/app/markdown_renderer.js` | **Symbols:** `createImportExportController`, `createAccountModalController`, `createLocalSettingsModalController`, `renderRichMarkdown`, `sanitizeExternalUrl`
- **Description:** Combines `createImportExportController`, `createAccountModalController`, and `createLocalSettingsModalController` in `frontend/app/account_io.js` with `renderRichMarkdown`, `sanitizeExternalUrl`, and `buildLexiconMatcher` in `frontend/app/markdown_renderer.js`.
- **Implementation & Invariants:** Strict zero-`innerHTML` DOM construction prevents XSS on Vercel under strict CSP; MCP Quick-Connect defaults to compact profile.
- **Outgoing:** -> [calls] Frontend HTTP API Client; -> [enforces] Rule: Zero-innerHTML Frontend & Audit Secret Redaction
- **Incoming:** <- [orchestrates] Frontend Application Shell; <- [calls] Frontend AI Chat & Proposal Panel; <- [calls] Workflow: External Key X Authorization & Auto-Binding
