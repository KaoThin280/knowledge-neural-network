# Architecture, Deployment, Workflows & Decision Rules

## KNN System Overview
- **Category:** Architecture
- **Brief:** Open-source Knowledge Neural Network (KNN) platform combining FastAPI REST/MCP backend, PostgreSQL 16 + Redis, CLI stdio bridge/scanner, and zero-build ES Module frontend.
- **Files:** `README.md`, `pyproject.toml` | **Symbols:** `knn`, `KNN_MODE`
- **Description:** Root architectural hub for Knowledge Neural Network (KNN), supporting both split cloud deployment (Vercel static frontend + AWS VPS Docker backend) and zero-friction Local Personal Mode (`KNN_MODE=local`). Repositories are capped at <= 500 nodes in Server Mode for predictable low-RAM VPS operation.
- **Implementation & Invariants:** Connects HTTP API v1, MCP JSON-RPC 2.0 server (compact 6-tool default profile), PostgreSQL 16 weighted FTS/trigram + directed graph store, Redis repository-scoped cache, stdlib CLI scanner (`knn scan`), and zero-build ES Module SPA.
- **Outgoing:** -> [orchestrates] Split Deployment Topology (Vercel + AWS VPS); -> [orchestrates] Local Personal Mode Runtime; -> [enforces] 3-Tier L0/L1/L2 MCP Wire Format; -> [enforces] Dual-Mode Mutation Router; -> [depends_on] CI/CD & Architecture Quality Gates; -> [serves] HTTP API v1 Router & Body Guardrails; -> [serves] MCP JSON-RPC 2.0 Server & Profile Router; -> [serves] Frontend Application Shell; -> [serves] CLI Entrypoint & Subcommands

## Split Deployment Topology (Vercel + AWS VPS)
- **Category:** Architecture
- **Brief:** Static ES Module frontend on Vercel paired with single-host Docker Compose backend (API, PostgreSQL 16, Redis, docker-proxy) tuned for 2 vCPU / 4 GB RAM / 15 GB disk.
- **Files:** `infra/compose.yaml`, `infra/compose.app.yaml`, `infra/api/Dockerfile` | **Symbols:** `uvicorn`, `postgres`, `redis`, `docker-proxy`
- **Description:** Separates static frontend delivery (`frontend/app/` on Vercel with strict CSP) from the stateful Docker Compose backend on an AWS VPS (2 vCPU, 4 GB RAM, 15 GB disk). Container budgets allocate 1280m to PostgreSQL, 1024m to FastAPI (single uvicorn worker with `--limit-concurrency 64`), 128m to Redis, and 64m to pinned `tecnativa/docker-socket-proxy:0.3.2`.
- **Implementation & Invariants:** PostgreSQL 16 runs with `effective_cache_size=768MB`, `max_wal_size=512MB`, `random_page_cost=1.1`, `idle_in_transaction_session_timeout=60s`, and `statement_timeout=30000` to stay safely within VPS limits.
- **Outgoing:** -> [orchestrates] HTTP API v1 Router & Body Guardrails; -> [depends_on] PostgreSQL Connection Pool; -> [depends_on] Redis Cache & Repo Invalidation; -> [enforces] Rule: Scale Cap <= 500 Nodes & AWS VPS Resource Budget
- **Incoming:** <- [orchestrates] KNN System Overview

## Local Personal Mode Runtime
- **Category:** Architecture
- **Brief:** Single-user local Docker stack bound to 127.0.0.1 with auto-authenticated local@knn.local account, unlimited local quotas, Ollama support, and knn.local.toml overrides.
- **Files:** `infra/compose.local.yaml`, `knn.local.toml.example`, `backend/src/knn/core/local_config.py` | **Symbols:** `KNN_MODE`, `COMPOSE_PROJECT`, `DEFAULT_LOCAL_CONFIG_TOML`
- **Description:** Enables privacy-first local execution without third-party cloud dependencies (`KNN_MODE=local`). Binds HTTP and database ports strictly to 127.0.0.1, auto-authenticates `local@knn.local`, reads live configuration from `.knn/knn.local.toml`, and supports `auth_mode='none'` or `'token'` for local MCP clients.
- **Implementation & Invariants:** Local quotas default to `max_repositories=0` and `max_nodes_per_repo=0` (unlimited), while MCP defaults to `default_profile='compact'` and `include_structured_content=false`.
- **Outgoing:** -> [depends_on] Local TOML Configuration Engine; -> [orchestrates] CLI Docker Stack & Local Config Controller; -> [orchestrates] HTTP API v1 Router & Body Guardrails
- **Incoming:** <- [orchestrates] KNN System Overview; <- [implements] CLI Docker Stack & Local Config Controller

## 3-Tier L0/L1/L2 MCP Wire Format
- **Category:** Architecture
- **Brief:** Progressive Markdown serialization (L0 knowledge map, L1 context/search, L2 node card) with [[Node Name]] links, token-budget trimming, and compact profile omitting structuredContent.
- **Files:** `backend/src/knn/interfaces/mcp/server.py` | **Symbols:** `format_knowledge_map_l0`, `format_context_l1`, `format_node_l2`, `_trim_to_token_budget`
- **Description:** Eliminates raw UUID and duplicate JSON bloat on MCP wire responses by formatting tool outputs into bounded Markdown tiers (`format_knowledge_map_l0`, `format_context_l1`, `format_node_l2`) trimmed via `_trim_to_token_budget`. In the default `compact` profile, `structuredContent` is omitted so LLM clients only pay for compact Markdown text.
- **Implementation & Invariants:** Callers needing legacy JSON envelopes can opt in via `?profile=full` or `?structured=true` / `X-KNN-MCP-Structured: true`.
- **Incoming:** <- [enforces] KNN System Overview; <- [implements] MCP JSON-RPC 2.0 Server & Profile Router

## Dual-Mode Mutation Router
- **Category:** Architecture
- **Brief:** Routes MCP write tools either directly to PostgreSQL + node_revisions in approval_mode=auto or to BR-17 change_proposals in review mode, with an auto-overwrite safety cap.
- **Files:** `backend/src/knn/interfaces/mcp/server.py`, `backend/src/knn/modules/ai/service.py` | **Symbols:** `_dispatch_mutation`, `AUTO_OVERWRITE_MAX_NODES`, `_effective_auto_overwrite_max_nodes`, `create_proposal`
- **Description:** Centralizes mutation safety in `server.py:_dispatch_mutation`. When `approval_mode == 'auto'` and `graph:write` is granted (and `force_review` is False), mutations apply immediately and record a 1-click undo snapshot in `node_revisions`. Otherwise (or when a batch overwrite exceeds `_effective_auto_overwrite_max_nodes()`), the router emits a pending BR-17 `change_proposals` record.
- **Implementation & Invariants:** Server Mode enforces `AUTO_OVERWRITE_MAX_NODES = 5`; Local Mode reads `limits.auto_overwrite_max_nodes` (default 20) from `knn.local.toml`.
- **Incoming:** <- [enforces] KNN System Overview; <- [implements] MCP JSON-RPC 2.0 Server & Profile Router

## CI/CD & Architecture Quality Gates
- **Category:** Architecture
- **Brief:** Automated GitHub Actions workflows plus repository-local architecture boundary and Markdown documentation link validators.
- **Files:** `.github/workflows/backend-ci.yml`, `.github/workflows/frontend-ci.yml`, `.github/workflows/security.yml`, `.github/workflows/deploy.yml`, `scripts/check_architecture.py`, `scripts/check_docs.py` | **Symbols:** `check_architecture`, `check_docs`
- **Description:** Enforces module boundary rules, Markdown link integrity, unit/integration tests, frontend HTTP smoke checks, and security checks across `.github/workflows/` and `scripts/`.
- **Implementation & Invariants:** Runs `scripts/check_docs.py` across Markdown files and skill headers, and `scripts/check_architecture.py` to enforce clean hexagonal layering (`interfaces -> modules -> infrastructure/core`).
- **Incoming:** <- [depends_on] KNN System Overview

## Workflow: Project P Ingest & Blueprint Bootstrap
- **Category:** Workflow
- **Brief:** Two-stage project onboarding: deterministic `knn scan` (0 LLM tokens) extracts modules, symbols, directed edges, and file hashes, followed by `ingest_project_blueprint`.
- **Files:** `cli/knn_cli/bridge.py`, `backend/src/knn/interfaces/mcp/server.py`, `backend/src/knn/modules/import_export/service.py` | **Symbols:** `scan_directory`, `_tool_ingest_project_blueprint`, `ingest_project_blueprint`
- **Description:** Bootstraps a repository into KNN across `cli/knn_cli/bridge.py:scan_directory` -> MCP `ingest_project_blueprint` -> `import_export/service.py:ingest_project_blueprint`, creating the 7 canonical categories and auto-binding unbound Key X authorizations.
- **Implementation & Invariants:** Eliminates cold-start LLM crawling cost for structural dependencies while allowing optional targeted LLM enrichment of architectural rules.
- **Outgoing:** -> [calls] CLI Stdio Bridge & Zero-LLM Scanner; -> [calls] MCP Mutation & Project Sync Tools; -> [calls] Graph Import & Blueprint Merge Service

## Workflow: Pre-Edit Impact Analysis
- **Category:** Workflow
- **Brief:** Resolves target files/symbols/nodes and returns 1-2 hop directional upstream callers and downstream dependencies before modifying code.
- **Files:** `backend/src/knn/interfaces/mcp/server.py`, `backend/src/knn/modules/knowledge_graph/service.py` | **Symbols:** `_tool_analyze_change_impact`, `analyze_change_impact`, `traverse_impact_graph`
- **Description:** Executes MCP `analyze_change_impact` -> `knowledge_graph/service.py:analyze_change_impact` -> `traverse_impact_graph` so coding agents inspect impacted rules, APIs, and callers in a single bounded call before editing.
- **Implementation & Invariants:** Avoids multi-turn recursive grep loops across large codebases.
- **Outgoing:** -> [calls] MCP Impact & Path Tools; -> [calls] Knowledge Graph Traversal & Impact Engine

## Workflow: Post-Task Delta Sync & Drift Detection
- **Category:** Workflow
- **Brief:** Incrementally updates touched nodes, sections, edges, commit_sha, and file_hashes via sync_project_delta and detects stale anchors via POST /drift.
- **Files:** `backend/src/knn/interfaces/mcp/server.py`, `backend/src/knn/interfaces/http/api_v1.py`, `backend/src/knn/modules/knowledge_graph/service.py` | **Symbols:** `_tool_sync_project_delta`, `sync_project_delta`, `record_revision`
- **Description:** After a coding task lands, agents call MCP `sync_project_delta` to persist changed anchors and record `node_revisions`. Subsequent sessions or CI can call `POST /api/v1/repositories/{repo_id}/drift` with current file hashes from `knn scan` to pinpoint stale nodes.
- **Implementation & Invariants:** Keeps knowledge graph synchronized across fresh chat sessions at low incremental token cost.
- **Outgoing:** -> [calls] MCP Mutation & Project Sync Tools; -> [calls] Knowledge Graph Project Digest & Delta Sync; -> [calls] HTTP API v1 Router & Body Guardrails

## Workflow: External Key X Authorization & Auto-Binding
- **Category:** Workflow
- **Brief:** Issues hashed account-level or repo-bound Key X tokens via UI/REST, validates scopes on /mcp, and auto-binds unbound tokens on first blueprint ingest.
- **Files:** `backend/src/knn/modules/mcp_access/service.py`, `backend/src/knn/interfaces/mcp/server.py`, `frontend/app/account_io.js` | **Symbols:** `create_authorization`, `resolve_mcp_context`, `bind_authorization_repository`, `_enforce_repo_scope`
- **Description:** End-to-end external MCP auth flow across `frontend/app/account_io.js` -> `api_v1.py` -> `mcp_access/service.py` -> `mcp/server.py`.
- **Implementation & Invariants:** Read-only Key X tokens automatically see a 4-tool read-only compact schema on `tools/list`.
- **Outgoing:** -> [calls] MCP Access & Key X Authorization Service; -> [calls] MCP JSON-RPC 2.0 Server & Profile Router; -> [calls] Frontend Account, IO & MCP Quick-Connect

## Rule: Scale Cap <= 500 Nodes & AWS VPS Resource Budget
- **Category:** Decision & Rule
- **Brief:** Repositories are capped at <= 500 nodes in Server Mode (KNN_NODE_QUOTA=500) so PostgreSQL + Redis run comfortably on 2 vCPU / 4 GB RAM / 15 GB disk without vector DBs.
- **Files:** `backend/src/knn/core/config.py`, `infra/compose.yaml`, `infra/compose.app.yaml`, `infra/api/Dockerfile` | **Symbols:** `Settings`, `KNN_NODE_QUOTA`, `KNN_MAX_MCP_BODY_BYTES`
- **Description:** Architectural decision capping Server Mode repositories at 500 nodes (`KNN_NODE_QUOTA=500`, `KNN_USER_REPO_QUOTA=2`, `KNN_MAX_MCP_BODY_BYTES=2097152`, `KNN_MAX_IMPORT_BODY_BYTES=10485760`) while keeping Local Mode unlimited (`0`). Deliberately avoids heavy ML/embedding or vector-DB sidecars so the entire backend fits in 2 vCPU / 4 GB RAM.
- **Implementation & Invariants:** PostgreSQL weighted FTS + `pg_trgm` + directed BFS provides deterministic sub-50ms retrieval at <= 500 nodes.
- **Incoming:** <- [enforces] Split Deployment Topology (Vercel + AWS VPS)

## Rule: BR-17 Dual-Mode Mutation & Auto-Overwrite Guardrail
- **Category:** Decision & Rule
- **Brief:** Forces human-reviewed BR-17 change_proposals whenever approval_mode=review OR a bulk overwrite exceeds AUTO_OVERWRITE_MAX_NODES (5 in Server Mode, configurable 20 in Local Mode).
- **Files:** `backend/src/knn/interfaces/mcp/server.py`, `backend/src/knn/core/local_config.py`, `backend/src/knn/modules/ai/service.py` | **Symbols:** `AUTO_OVERWRITE_MAX_NODES`, `_effective_auto_overwrite_max_nodes`, `PROPOSAL_TTL_MINUTES`, `_dispatch_mutation`
- **Description:** Prevents runaway automated agents from silently overwriting an entire knowledge graph. Even when `approval_mode='auto'` and `graph:write` is granted, `batch_merge_graph` with `conflict_strategy='overwrite'` forces `review` mode if `to_merge > _effective_auto_overwrite_max_nodes()` (`AUTO_OVERWRITE_MAX_NODES = 5` in Server Mode, `limits.auto_overwrite_max_nodes` in Local Mode). Proposals expire after `PROPOSAL_TTL_MINUTES = 30`.
- **Implementation & Invariants:** All direct auto-mode writes record reversible `node_revisions` snapshots.
- **Incoming:** <- [enforces] MCP JSON-RPC 2.0 Server & Profile Router

## Rule: Migration 006 Directed vs Undirected Edge Uniqueness
- **Category:** Decision & Rule
- **Brief:** Undirected edges default to relation_type='related' with symmetric deduplication; directed edges preserve from->to direction and support multiple labeled relations per pair.
- **Files:** `backend/migrations/006_directed_labeled_edges.sql`, `backend/src/knn/modules/knowledge_graph/service.py` | **Symbols:** `edges_undirected_uniq`, `edges_directed_uniq`, `upsert_edge`, `normalize_relation_type`
- **Description:** Enforced at both database level (`edges_undirected_uniq` and `edges_directed_uniq` in `006_directed_labeled_edges.sql`) and service level (`upsert_edge`, `create_edge`, `update_edge`, `normalize_relation_type` in `knowledge_graph/service.py`). Self-loops are always rejected; `relation_type` is trimmed and capped at 64 chars.
- **Implementation & Invariants:** Enables accurate directional upstream/downstream impact traversal without breaking legacy undirected personal notes.
- **Incoming:** <- [enforces] Knowledge Graph Hybrid Directed Edges

## Rule: Key X Scope Enforcement & Credential Redirect Guard
- **Category:** Decision & Rule
- **Brief:** Enforces repository binding + granular scopes on /mcp and blocks HTTP redirects in CLI stdio bridge via _NoRedirects so Bearer tokens never leak.
- **Files:** `backend/src/knn/modules/mcp_access/service.py`, `backend/src/knn/interfaces/mcp/server.py`, `cli/knn_cli/bridge.py` | **Symbols:** `VALID_SCOPES`, `WRITE_SCOPES`, `_enforce_repo_scope`, `_check_tool_scope`, `_NoRedirects`, `_send_rpc`
- **Description:** Combines server-side Key X verification (`mcp_access/service.py:resolve_mcp_context`, `server.py:_enforce_repo_scope`, `_check_tool_scope` against `VALID_SCOPES`/`WRITE_SCOPES`) with client-side `_NoRedirects` (`HTTPRedirectHandler` returning `None`) in `cli/knn_cli/bridge.py:_send_rpc`.
- **Implementation & Invariants:** Guarantees a repo-bound Key X receives 403 Forbidden if attempting to access another repository UUID.
- **Incoming:** <- [enforces] CLI Stdio Bridge & Zero-LLM Scanner; <- [enforces] MCP Access & Key X Authorization Service; <- [enforces] MCP JSON-RPC 2.0 Server & Profile Router

## Rule: Zero-innerHTML Frontend & Audit Secret Redaction
- **Category:** Decision & Rule
- **Brief:** Frontend renders all Markdown/UI strictly via DOM APIs (zero innerHTML, sanitized external URLs); backend redacts sensitive keys in audit_logs and local TOML API responses.
- **Files:** `frontend/app/markdown_renderer.js`, `backend/src/knn/core/audit.py`, `backend/src/knn/core/local_config.py` | **Symbols:** `renderRichMarkdown`, `sanitizeExternalUrl`, `_is_sensitive_key`, `_sanitize_value`, `MASKED_SECRET`
- **Description:** Enforces XSS defense-in-depth in `frontend/app/markdown_renderer.js` (`renderRichMarkdown`, `sanitizeExternalUrl`) and secret hygiene in `backend/src/knn/core/audit.py` (`_is_sensitive_key`, `_sanitize_value`) and `local_config.py` (`MASKED_SECRET`).
- **Implementation & Invariants:** Prevents token exfiltration via Markdown injection, audit log dumps, or local settings endpoints.
- **Incoming:** <- [enforces] Frontend Account, IO & MCP Quick-Connect

## Rule: MCP Compact Profile Default & No structuredContent Bloat
- **Category:** Decision & Rule
- **Brief:** Defaults /mcp to profile=compact (6 core tools, ~600 schema tokens) and omits duplicate structuredContent JSON unless full/structured is explicitly requested.
- **Files:** `backend/src/knn/interfaces/mcp/server.py`, `backend/src/knn/core/config.py`, `backend/src/knn/interfaces/http/api_v1.py` | **Symbols:** `TOOL_DEFINITIONS`, `handle_mcp_rpc`, `KNN_MCP_DEFAULT_PROFILE`
- **Description:** Reduces per-turn MCP tool schema tax by ~80% compared to exposing all 24 tools (~3,800+ tokens) and eliminates ~50% wire duplication from `structuredContent`. Resolved via `?profile` > `X-KNN-MCP-Profile` > `KNN_MCP_DEFAULT_PROFILE` (`compact` in both Server and Local Mode), while `tools/call` remains 100% backward-compatible for all 24 handlers.
- **Implementation & Invariants:** Raw `file_hashes` drift maps are never leaked into `format_node_l2` Markdown output.
- **Incoming:** <- [enforces] HTTP API v1 Router & Body Guardrails; <- [enforces] MCP JSON-RPC 2.0 Server & Profile Router
