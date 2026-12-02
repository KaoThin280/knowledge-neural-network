# Knowledge Neural Network (`knn_self_v1`) — Architecture & Knowledge Map (Commit `591422d`)

> Grounded snapshot at commit `591422d37156bda0a42bf43009de31bbcb57dfa6` (70 nodes, 180 directed edges).

## Architecture (6)

### KNN System Overview
- **Brief:** Open-source Knowledge Neural Network (KNN) platform combining FastAPI REST/MCP backend, PostgreSQL 16 + Redis, CLI stdio bridge/scanner, and zero-build ES Module frontend.
- **Files:** `README.md`, `pyproject.toml` | **Symbols:** `knn`, `KNN_MODE`
- **Description:** Root architectural hub for Knowledge Neural Network (KNN), supporting both split cloud deployment (Vercel static frontend + AWS VPS Docker backend) and zero-friction Local Personal Mode (`KNN_MODE=local`). Repositories are capped at <= 500 nodes in Server Mode for predictable low-RAM VPS operation.
- **Implementation & Invariants:** Connects HTTP API v1, MCP JSON-RPC 2.0 server (compact 6-tool default profile), PostgreSQL 16 weighted FTS/trigram + directed graph store, Redis repository-scoped cache, stdlib CLI scanner (`knn scan`), and zero-build ES Module SPA.
- **Outgoing Dependencies:** -> [orchestrates] Split Deployment Topology (Vercel + AWS VPS); -> [orchestrates] Local Personal Mode Runtime; -> [enforces] 3-Tier L0/L1/L2 MCP Wire Format; -> [enforces] Dual-Mode Mutation Router; -> [depends_on] CI/CD & Architecture Quality Gates; -> [serves] HTTP API v1 Router & Body Guardrails; -> [serves] MCP JSON-RPC 2.0 Server & Profile Router; -> [serves] Frontend Application Shell; -> [serves] CLI Entrypoint & Subcommands

### Split Deployment Topology (Vercel + AWS VPS)
- **Brief:** Static ES Module frontend on Vercel paired with single-host Docker Compose backend (API, PostgreSQL 16, Redis, docker-proxy) tuned for 2 vCPU / 4 GB RAM / 15 GB disk.
- **Files:** `infra/compose.yaml`, `infra/compose.app.yaml`, `infra/api/Dockerfile` | **Symbols:** `uvicorn`, `postgres`, `redis`, `docker-proxy`
- **Description:** Separates static frontend delivery (`frontend/app/` on Vercel with strict CSP) from the stateful Docker Compose backend on an AWS VPS (2 vCPU, 4 GB RAM, 15 GB disk). Container budgets allocate 1280m to PostgreSQL, 1024m to FastAPI (single uvicorn worker with `--limit-concurrency 64`), 128m to Redis, and 64m to pinned `tecnativa/docker-socket-proxy:0.3.2`.
- **Implementation & Invariants:** PostgreSQL 16 runs with `effective_cache_size=768MB`, `max_wal_size=512MB`, `random_page_cost=1.1`, `idle_in_transaction_session_timeout=60s`, and `statement_timeout=30000` to stay safely within VPS limits.
- **Outgoing Dependencies:** -> [orchestrates] HTTP API v1 Router & Body Guardrails; -> [depends_on] PostgreSQL Connection Pool; -> [depends_on] Redis Cache & Repo Invalidation; -> [enforces] Rule: Scale Cap <= 500 Nodes & AWS VPS Resource Budget
- **Incoming Callers / Dependents:** <- [orchestrates] KNN System Overview

### Local Personal Mode Runtime
- **Brief:** Single-user local Docker stack bound to 127.0.0.1 with auto-authenticated local@knn.local account, unlimited local quotas, Ollama support, and knn.local.toml overrides.
- **Files:** `infra/compose.local.yaml`, `knn.local.toml.example`, `backend/src/knn/core/local_config.py` | **Symbols:** `KNN_MODE`, `COMPOSE_PROJECT`, `DEFAULT_LOCAL_CONFIG_TOML`
- **Description:** Enables privacy-first local execution without third-party cloud dependencies (`KNN_MODE=local`). Binds HTTP and database ports strictly to 127.0.0.1, auto-authenticates `local@knn.local`, reads live configuration from `.knn/knn.local.toml`, and supports `auth_mode='none'` or `'token'` for local MCP clients.
- **Implementation & Invariants:** Local quotas default to `max_repositories=0` and `max_nodes_per_repo=0` (unlimited), while MCP defaults to `default_profile='compact'` and `include_structured_content=false`.
- **Outgoing Dependencies:** -> [depends_on] Local TOML Configuration Engine; -> [orchestrates] CLI Docker Stack & Local Config Controller; -> [orchestrates] HTTP API v1 Router & Body Guardrails
- **Incoming Callers / Dependents:** <- [orchestrates] KNN System Overview; <- [implements] CLI Docker Stack & Local Config Controller

### 3-Tier L0/L1/L2 MCP Wire Format
- **Brief:** Progressive Markdown serialization (L0 knowledge map, L1 context/search, L2 node card) with [[Node Name]] links, token-budget trimming, and compact profile omitting structuredContent.
- **Files:** `backend/src/knn/interfaces/mcp/server.py` | **Symbols:** `format_knowledge_map_l0`, `format_context_l1`, `format_node_l2`, `_trim_to_token_budget`
- **Description:** Eliminates raw UUID and duplicate JSON bloat on MCP wire responses by formatting tool outputs into bounded Markdown tiers (`format_knowledge_map_l0`, `format_context_l1`, `format_node_l2`) trimmed via `_trim_to_token_budget`. In the default `compact` profile, `structuredContent` is omitted so LLM clients only pay for compact Markdown text.
- **Implementation & Invariants:** Callers needing legacy JSON envelopes can opt in via `?profile=full` or `?structured=true` / `X-KNN-MCP-Structured: true`.
- **Incoming Callers / Dependents:** <- [enforces] KNN System Overview; <- [implements] MCP JSON-RPC 2.0 Server & Profile Router

### Dual-Mode Mutation Router
- **Brief:** Routes MCP write tools either directly to PostgreSQL + node_revisions in approval_mode=auto or to BR-17 change_proposals in review mode, with an auto-overwrite safety cap.
- **Files:** `backend/src/knn/interfaces/mcp/server.py`, `backend/src/knn/modules/ai/service.py` | **Symbols:** `_dispatch_mutation`, `AUTO_OVERWRITE_MAX_NODES`, `_effective_auto_overwrite_max_nodes`, `create_proposal`
- **Description:** Centralizes mutation safety in `server.py:_dispatch_mutation`. When `approval_mode == 'auto'` and `graph:write` is granted (and `force_review` is False), mutations apply immediately and record a 1-click undo snapshot in `node_revisions`. Otherwise (or when a batch overwrite exceeds `_effective_auto_overwrite_max_nodes()`), the router emits a pending BR-17 `change_proposals` record.
- **Implementation & Invariants:** Server Mode enforces `AUTO_OVERWRITE_MAX_NODES = 5`; Local Mode reads `limits.auto_overwrite_max_nodes` (default 20) from `knn.local.toml`.
- **Incoming Callers / Dependents:** <- [enforces] KNN System Overview; <- [implements] MCP JSON-RPC 2.0 Server & Profile Router

### CI/CD & Architecture Quality Gates
- **Brief:** Automated GitHub Actions workflows plus repository-local architecture boundary and Markdown documentation link validators.
- **Files:** `.github/workflows/backend-ci.yml`, `.github/workflows/frontend-ci.yml`, `.github/workflows/security.yml`, `.github/workflows/deploy.yml`, `scripts/check_architecture.py`, `scripts/check_docs.py` | **Symbols:** `check_architecture`, `check_docs`
- **Description:** Enforces module boundary rules, Markdown link integrity, unit/integration tests, frontend HTTP smoke checks, and security checks across `.github/workflows/` and `scripts/`.
- **Implementation & Invariants:** Runs `scripts/check_docs.py` across Markdown files and skill headers, and `scripts/check_architecture.py` to enforce clean hexagonal layering (`interfaces -> modules -> infrastructure/core`).
- **Incoming Callers / Dependents:** <- [depends_on] KNN System Overview

## Module (30)

### Core Settings & Secret Loader
- **Brief:** Centralized frozen Settings loaded from environment variables, reading DB password from KNN_DB_PASSWORD_FILE with PGPASSWORD fallback, plus quota and MCP profile defaults.
- **Files:** `backend/src/knn/core/config.py` | **Symbols:** `Settings`, `_bool_env`, `_read_db_password`, `load_llm_runtime_config`, `validate_production_settings`, `load_settings`, `settings`
- **Description:** Defines immutable `Settings` via `load_settings()` in `backend/src/knn/core/config.py`. Reads PostgreSQL secret from `KNN_DB_PASSWORD_FILE` (default `/run/secrets/app_db_password`) falling back to `PGPASSWORD` via `_read_db_password`, parses LLM runtime configs (`load_llm_runtime_config`), validates production invariants (`validate_production_settings`), and sets Server Mode defaults (`KNN_NODE_QUOTA=500`, `KNN_MAX_IMPORT_BODY_BYTES=10485760`, `KNN_MAX_MCP_BODY_BYTES=2097152`, `KNN_MCP_DEFAULT_PROFILE=compact`).
- **Implementation & Invariants:** Exported singleton `settings` is imported by database, cache, security, MCP server, HTTP API, and all domain services.
- **Incoming Callers / Dependents:** <- [depends_on] Local TOML Configuration Engine; <- [depends_on] Crypto, JWT & Secret Hashing; <- [depends_on] PostgreSQL Connection Pool; <- [depends_on] Redis Cache & Repo Invalidation; <- [depends_on] SMTP OTP Mailer; <- [depends_on] Identity & Auth Service; <- [depends_on] Repository Lifecycle & Quota Service; <- [depends_on] AI Assistant & Proposal Workflow Service; <- [depends_on] HTTP API v1 Router & Body Guardrails

### Local TOML Configuration Engine
- **Brief:** Atomic TOML reader/writer and validator for Local Personal Mode settings, MCP profile/auth mode, LLM keys (masked on read), and local limits.
- **Files:** `backend/src/knn/core/local_config.py`, `knn.local.toml.example` | **Symbols:** `MASKED_SECRET`, `VALID_MCP_AUTH_MODES`, `VALID_APPROVAL_MODES`, `VALID_MCP_PROFILES`, `get_local_config_path`, `_normalize_config`, `_write_toml_atomic`
- **Description:** Manages `.knn/knn.local.toml` in `backend/src/knn/core/local_config.py` with atomic file writes (`_write_toml_atomic`), secret masking (`MASKED_SECRET`), and strict validation against `VALID_MCP_AUTH_MODES`, `VALID_APPROVAL_MODES`, and `VALID_MCP_PROFILES` (`compact`, `full`).
- **Implementation & Invariants:** Provides `limits.auto_overwrite_max_nodes` (default 20), `mcp.default_profile` (`compact`), and `mcp.include_structured_content` (`false`) for Local Mode.
- **Outgoing Dependencies:** -> [depends_on] Core Settings & Secret Loader; -> [depends_on] Domain Error Hierarchy
- **Incoming Callers / Dependents:** <- [depends_on] Local Personal Mode Runtime; <- [depends_on] CLI Docker Stack & Local Config Controller; <- [depends_on] AI Assistant & Proposal Workflow Service; <- [depends_on] HTTP API v1 Router & Body Guardrails; <- [depends_on] MCP JSON-RPC 2.0 Server & Profile Router

### Domain Error Hierarchy
- **Brief:** Unified structured domain exception AppError(status, code, message) translated cleanly into HTTP JSON errors and MCP JSON-RPC errors.
- **Files:** `backend/src/knn/core/errors.py` | **Symbols:** `AppError`
- **Description:** Provides `AppError` in `backend/src/knn/core/errors.py` carrying HTTP status code, machine-readable error code (`validation_error`, `forbidden`, `not_found`, `conflict`), and human-readable message across all modules.
- **Implementation & Invariants:** Caught by `api_v1.py` middleware to emit structured REST error bodies and by MCP RPC error handling.
- **Incoming Callers / Dependents:** <- [depends_on] Local TOML Configuration Engine; <- [depends_on] Text Normalization & UUID Guard; <- [depends_on] Crypto, JWT & Secret Hashing

### Text Normalization & UUID Guard
- **Brief:** Unicode NFC/casefold text normalization, strict UUID validation, length-bounded text validation, and boundary-safe term matching for auto-linking.
- **Files:** `backend/src/knn/core/normalization.py` | **Symbols:** `normalize_text`, `parse_uuid`, `validate_text`, `match_term_in_text`
- **Description:** Implements `normalize_text`, `parse_uuid`, `validate_text`, and `match_term_in_text` in `backend/src/knn/core/normalization.py` to keep node/alias/category matching consistent across Vietnamese and English text.
- **Implementation & Invariants:** Used across graph CRUD, alias resolution, search, import/export, MCP access, and AI chat grounding.
- **Outgoing Dependencies:** -> [depends_on] Domain Error Hierarchy
- **Incoming Callers / Dependents:** <- [calls] Identity & Auth Service; <- [calls] Repository Lifecycle & Quota Service; <- [calls] Knowledge Graph Node CRUD; <- [calls] Knowledge Graph Node Resolution & Auto-Link; <- [calls] Knowledge Graph Weighted Search Engine

### Crypto, JWT & Secret Hashing
- **Brief:** Password hashing/verification, SHA-256 secret hashing for opaque tokens/Key X, OTP generation, and HS256 JWT access token signing/decoding.
- **Files:** `backend/src/knn/core/security.py` | **Symbols:** `hash_password`, `verify_password`, `hash_secret`, `generate_otp_code`, `generate_opaque_token`, `create_access_token`, `decode_access_token`
- **Description:** Implements `hash_password`, `verify_password`, `hash_secret`, `generate_otp_code`, `generate_opaque_token`, `create_access_token`, and `decode_access_token` in `backend/src/knn/core/security.py`.
- **Implementation & Invariants:** Ensures Key X MCP bearer tokens and refresh tokens are stored only as hashes in PostgreSQL.
- **Outgoing Dependencies:** -> [depends_on] Core Settings & Secret Loader; -> [depends_on] Domain Error Hierarchy
- **Incoming Callers / Dependents:** <- [calls] Identity & Auth Service; <- [calls] MCP Access & Key X Authorization Service

### Audit Trail Sanitizer
- **Brief:** Writes structured audit_logs entries while recursively redacting sensitive keys (tokens, secrets, passwords, authorization headers).
- **Files:** `backend/src/knn/core/audit.py` | **Symbols:** `write_audit`, `_is_sensitive_key`, `_sanitize_value`, `_optional_uuid`
- **Description:** Provides `write_audit` in `backend/src/knn/core/audit.py` with `_is_sensitive_key`, `_sanitize_value`, and `_optional_uuid` so REST, MCP tool calls, imports, and community actions are auditable without leaking credentials.
- **Implementation & Invariants:** Every MCP `tools/call` writes an `audit_logs` record tagged with `source='mcp'`, `authorization_id`, `client_id`, and `approval_mode`.
- **Outgoing Dependencies:** -> [writes_to] Table: audit_logs, import_jobs & reports
- **Incoming Callers / Dependents:** <- [calls] Graph Import & Blueprint Merge Service; <- [calls] Community Voting, Reviews & Preferences; <- [calls] MCP JSON-RPC 2.0 Server & Profile Router

### PostgreSQL Connection Pool
- **Brief:** psycopg3 connection pool lifecycle, transactional context manager db_transaction, health checks, and pool utilization metrics.
- **Files:** `backend/src/knn/infrastructure/database/pool.py` | **Symbols:** `init_pool`, `close_pool`, `db_transaction`, `check_db_health`, `get_pool_metrics`
- **Description:** Manages PostgreSQL 16 connections via `init_pool`, `close_pool`, `db_transaction`, `check_db_health`, and `get_pool_metrics` in `backend/src/knn/infrastructure/database/pool.py`.
- **Implementation & Invariants:** All HTTP endpoints and MCP tool calls execute inside `db_transaction()` for atomic commit/rollback.
- **Outgoing Dependencies:** -> [depends_on] Core Settings & Secret Loader
- **Incoming Callers / Dependents:** <- [depends_on] Split Deployment Topology (Vercel + AWS VPS); <- [calls] Infrastructure & Container Monitoring; <- [calls] HTTP API v1 Router & Body Guardrails

### Redis Cache & Repo Invalidation
- **Brief:** Redis-backed snapshot/search cache with repository-scoped invalidation (cache.invalidate_repo), rate-limiting helpers, and latency percentiles.
- **Files:** `backend/src/knn/infrastructure/cache/redis_cache.py` | **Symbols:** `RedisCache`, `cache`, `invalidate_repo`, `_percentile`
- **Description:** Implements `RedisCache` singleton `cache` in `backend/src/knn/infrastructure/cache/redis_cache.py`. Exposes `invalidate_repo(repo_id)` to evict cached graph snapshots and digests after any node, edge, repo, import, or admin mutation.
- **Implementation & Invariants:** Directly invoked by 6 modules: `knowledge_graph/service.py`, `repositories/service.py`, `import_export/service.py`, `ai/service.py`, `administration/service.py`, and `interfaces/mcp/server.py`.
- **Outgoing Dependencies:** -> [depends_on] Core Settings & Secret Loader
- **Incoming Callers / Dependents:** <- [depends_on] Split Deployment Topology (Vercel + AWS VPS); <- [calls] Identity & Auth Service; <- [calls] Repository Lifecycle & Quota Service; <- [calls] Knowledge Graph Node CRUD; <- [calls] Knowledge Graph Hybrid Directed Edges; <- [calls] Knowledge Graph Project Digest & Delta Sync; <- [calls] Graph Import & Blueprint Merge Service; <- [calls] AI Assistant & Proposal Workflow Service; <- [calls] Community Voting, Reviews & Preferences; <- [calls] Admin Governance & Analytics Service; <- [calls] Infrastructure & Container Monitoring; <- [calls] MCP Mutation & Project Sync Tools

### SMTP OTP Mailer
- **Brief:** Transactional SMTP email sender for registration verification and password-reset OTP codes.
- **Files:** `backend/src/knn/infrastructure/email/smtp_mailer.py` | **Symbols:** `send_otp_email`
- **Description:** Implements `send_otp_email` in `backend/src/knn/infrastructure/email/smtp_mailer.py` using SMTP configuration from `Settings`.
- **Implementation & Invariants:** Called exclusively by `modules/identity/service.py` when issuing email OTPs.
- **Outgoing Dependencies:** -> [depends_on] Core Settings & Secret Loader
- **Incoming Callers / Dependents:** <- [calls] Identity & Auth Service

### CLI Entrypoint & Subcommands
- **Brief:** Argparse CLI exposing init, start, stop, status, logs, config, mcp (--profile, --structured), and scan (--compact, --no-edges, --no-hashes).
- **Files:** `cli/knn_cli/main.py` | **Symbols:** `_build_parser`, `main`
- **Description:** Defines `_build_parser` and `main` in `cli/knn_cli/main.py`, routing Docker workspace commands to `docker_ctl.py` and MCP stdio / project scanning commands to `bridge.py`.
- **Implementation & Invariants:** Entry point for local open-source developers managing the Docker stack or connecting IDE Coding Agents.
- **Outgoing Dependencies:** -> [calls] CLI Stdio Bridge & Zero-LLM Scanner; -> [calls] CLI Docker Stack & Local Config Controller
- **Incoming Callers / Dependents:** <- [serves] KNN System Overview

### CLI Stdio Bridge & Zero-LLM Scanner
- **Brief:** Stdio-to-HTTP JSON-RPC 2.0 MCP bridge with _NoRedirects credential guard and Python-stdlib zero-LLM repository scanner generating symbols, directed dependency edges, and CRLF-normalized file hashes.
- **Files:** `cli/knn_cli/bridge.py` | **Symbols:** `DEFAULT_MCP_URL`, `_NoRedirects`, `_send_rpc`, `build_mcp_headers`, `run_mcp_stdio`, `scan_directory`, `analyze_python_file`, `compute_file_hash`, `detect_git_commit`
- **Description:** Defines `DEFAULT_MCP_URL = 'http://127.0.0.1:8000/mcp'`, `_NoRedirects` (an `HTTPRedirectHandler` returning `None` so Bearer credentials never leak across HTTP redirects), `_send_rpc`, `build_mcp_headers` (`X-KNN-MCP-Profile`, `X-KNN-MCP-Structured`), and `run_mcp_stdio` in `cli/knn_cli/bridge.py`. Also implements `scan_directory(root, include_edges=True, include_hashes=True)` using Python stdlib only: Python AST imports (`analyze_python_file`), JS/TS imports + tsconfig paths, SQL FK/view/DML cross-language refs (`depends_on`, `reads_from`, `writes_to`), `detect_git_commit`, and 16-char CRLF-normalized SHA-256 `compute_file_hash`.
- **Implementation & Invariants:** Produces an `ingest_project_blueprint`-compatible JSON payload at 0 LLM tokens, warning on stderr if `len(nodes) > 500`.
- **Outgoing Dependencies:** -> [calls] HTTP API v1 Router & Body Guardrails; -> [calls] MCP JSON-RPC 2.0 Server & Profile Router; -> [enforces] Rule: Key X Scope Enforcement & Credential Redirect Guard
- **Incoming Callers / Dependents:** <- [calls] CLI Entrypoint & Subcommands; <- [calls] Legacy Bridge Compatibility Shim; <- [calls] Workflow: Project P Ingest & Blueprint Bootstrap; <- [calls] Token Evaluation Benchmark Suite

### CLI Docker Stack & Local Config Controller
- **Brief:** Manages the knn-local Docker Compose stack and bootstraps/edits .knn/knn.local.toml with unlimited local defaults and compact MCP profile.
- **Files:** `cli/knn_cli/docker_ctl.py` | **Symbols:** `COMPOSE_PROJECT`, `DEFAULT_LOCAL_CONFIG_TOML`, `init_workspace`, `start_stack`, `load_local_config`, `set_config_key`
- **Description:** Defines `COMPOSE_PROJECT = 'knn-local'` and `DEFAULT_LOCAL_CONFIG_TOML` (`max_repositories = 0`, `max_nodes_per_repo = 0`, `auto_overwrite_max_nodes = 20`, `default_profile = 'compact'`, `include_structured_content = false`) in `cli/knn_cli/docker_ctl.py`, exposing `init_workspace`, `start_stack`, `load_local_config`, and `set_config_key`.
- **Implementation & Invariants:** Orchestrates `infra/compose.yaml` + `infra/compose.local.yaml` without requiring cloud accounts.
- **Outgoing Dependencies:** -> [implements] Local Personal Mode Runtime; -> [depends_on] Local TOML Configuration Engine
- **Incoming Callers / Dependents:** <- [orchestrates] Local Personal Mode Runtime; <- [calls] CLI Entrypoint & Subcommands

### Identity & Auth Service
- **Brief:** User registration, email OTP verification, password login, refresh token rotation, and admin bootstrap.
- **Files:** `backend/src/knn/modules/identity/service.py` | **Symbols:** `register_user`, `verify_email`, `login_user`, `refresh_session`, `bootstrap_admin`, `_issue_otp`, `_verify_otp`
- **Description:** Implements `register_user`, `verify_email`, `login_user`, `refresh_session`, and `bootstrap_admin` in `backend/src/knn/modules/identity/service.py`, storing sessions in `auth_sessions` and OTPs in `email_otps`.
- **Implementation & Invariants:** Uses `core/security.py` for JWT/hashing and `infrastructure/email/smtp_mailer.py` for OTP emails.
- **Outgoing Dependencies:** -> [depends_on] Core Settings & Secret Loader; -> [calls] Crypto, JWT & Secret Hashing; -> [calls] Text Normalization & UUID Guard; -> [calls] Redis Cache & Repo Invalidation; -> [calls] SMTP OTP Mailer; -> [writes_to] Table: users & user_profiles; -> [writes_to] Table: auth_sessions & email_otps
- **Incoming Callers / Dependents:** <- [calls] HTTP API v1 Router & Body Guardrails

### Repository Lifecycle & Quota Service
- **Brief:** Repository CRUD, visibility access guards (get_repo_for_read/write), Server vs Local quota enforcement, and view/vote decoration.
- **Files:** `backend/src/knn/modules/repositories/service.py` | **Symbols:** `create_repo`, `get_repo_for_read`, `get_repo_for_write`, `_effective_repo_quota`, `list_my_repos`, `list_public_repos`
- **Description:** Implements `create_repo`, `update_repo`, `delete_repo`, `get_repo_for_read`, `get_repo_for_write`, `list_my_repos`, `list_public_repos`, and `_effective_repo_quota` in `backend/src/knn/modules/repositories/service.py`.
- **Implementation & Invariants:** Calls `cache.invalidate_repo` on repository mutations and enforces optimistic concurrency via `_check_version`.
- **Outgoing Dependencies:** -> [depends_on] Core Settings & Secret Loader; -> [calls] Text Normalization & UUID Guard; -> [calls] Redis Cache & Repo Invalidation; -> [writes_to] Table: repositories; -> [reads_from] Table: repository_votes, app_reviews & user_view_preferences
- **Incoming Callers / Dependents:** <- [calls] Knowledge Graph Node CRUD; <- [calls] Knowledge Graph Hybrid Directed Edges; <- [calls] Knowledge Graph Weighted Search Engine; <- [calls] Knowledge Graph Traversal & Impact Engine; <- [calls] Graph Import & Blueprint Merge Service; <- [calls] AI Assistant & Proposal Workflow Service; <- [calls] MCP Access & Key X Authorization Service; <- [calls] Community Voting, Reviews & Preferences; <- [calls] Admin Governance & Analytics Service; <- [calls] Seed Data & Community Bootstrapper; <- [calls] HTTP API v1 Router & Body Guardrails

### Knowledge Graph Node CRUD
- **Brief:** Transactional node creation, optimistic-locked updates, section patching, deletion with neighbor reconnection, and full graph snapshot loading.
- **Files:** `backend/src/knn/modules/knowledge_graph/service.py` | **Symbols:** `create_node`, `update_node`, `delete_node`, `patch_node_section`, `get_node`, `get_snapshot`
- **Description:** Implements `create_node`, `update_node`, `delete_node`, `patch_node_section`, `get_node`, and `get_snapshot` in `backend/src/knn/modules/knowledge_graph/service.py`. Enforces node quotas (`<= 500` in Server Mode), bumps repository version, and invalidates Redis cache via `cache.invalidate_repo`.
- **Implementation & Invariants:** Processes inline `[[Node]]` references on create/update and caches snapshots in Redis.
- **Outgoing Dependencies:** -> [calls] Repository Lifecycle & Quota Service; -> [calls] Text Normalization & UUID Guard; -> [calls] Redis Cache & Repo Invalidation; -> [calls] Knowledge Graph Hybrid Directed Edges; -> [writes_to] Table: nodes & node_aliases; -> [writes_to] Table: node_sections; -> [writes_to] Table: categories & node_categories; -> [writes_to] Table: repositories
- **Incoming Callers / Dependents:** <- [calls] Knowledge Graph Project Digest & Delta Sync; <- [calls] Graph Import & Blueprint Merge Service; <- [calls] AI Assistant & Proposal Workflow Service; <- [calls] HTTP API v1 Router & Body Guardrails; <- [calls] MCP Discovery & Retrieval Tools; <- [calls] MCP Mutation & Project Sync Tools

### Knowledge Graph Node Resolution & Auto-Link
- **Brief:** Resolves UUIDs, exact normalized names, or unique aliases to nodes, matches code anchors (files/symbols), and scans descriptions for auto-linking.
- **Files:** `backend/src/knn/modules/knowledge_graph/service.py` | **Symbols:** `resolve_node_ref`, `auto_link_node`, `lookup_nodes_by_code_anchor`
- **Description:** Implements `resolve_node_ref`, `auto_link_node`, and `lookup_nodes_by_code_anchor` in `backend/src/knn/modules/knowledge_graph/service.py`. `resolve_node_ref` raises 409 conflict on ambiguous aliases and 404 when missing.
- **Implementation & Invariants:** Called directly by `interfaces/mcp/server.py`, `modules/ai/service.py`, and internal graph operations (`create_edge`, `find_shortest_path`, `analyze_change_impact`, `sync_project_delta`).
- **Outgoing Dependencies:** -> [calls] Text Normalization & UUID Guard; -> [reads_from] Table: nodes & node_aliases; -> [calls] Knowledge Graph Hybrid Directed Edges
- **Incoming Callers / Dependents:** <- [calls] Knowledge Graph Hybrid Directed Edges; <- [calls] Knowledge Graph Traversal & Impact Engine; <- [calls] Knowledge Graph Project Digest & Delta Sync; <- [calls] AI Assistant & Proposal Workflow Service; <- [calls] MCP Discovery & Retrieval Tools; <- [calls] MCP Impact & Path Tools; <- [calls] MCP Mutation & Project Sync Tools

### Knowledge Graph Hybrid Directed Edges
- **Brief:** Creates, updates, flips, and deletes undirected or directed labeled edges honoring Migration 006 partial unique indexes.
- **Files:** `backend/src/knn/modules/knowledge_graph/service.py` | **Symbols:** `upsert_edge`, `create_edge`, `update_edge`, `delete_edge`, `unlink_edges`, `normalize_relation_type`
- **Description:** Implements `upsert_edge`, `create_edge`, `update_edge`, `delete_edge`, `unlink_edges`, and `normalize_relation_type` in `backend/src/knn/modules/knowledge_graph/service.py`. Canonicalizes undirected pairs (`least`/`greatest`) and preserves direction (`node_a_id -> node_b_id`) for directed edges with 1..64 char `relation_type`.
- **Implementation & Invariants:** Directly called by `modules/import_export/service.py` and `interfaces/mcp/server.py` (`_tool_manage_edges`, `_tool_sync_project_delta`).
- **Outgoing Dependencies:** -> [calls] Repository Lifecycle & Quota Service; -> [calls] Knowledge Graph Node Resolution & Auto-Link; -> [calls] Redis Cache & Repo Invalidation; -> [writes_to] Table: edges (Hybrid Directed & Labeled); -> [enforces] Rule: Migration 006 Directed vs Undirected Edge Uniqueness
- **Incoming Callers / Dependents:** <- [calls] Knowledge Graph Node CRUD; <- [calls] Knowledge Graph Node Resolution & Auto-Link; <- [calls] Knowledge Graph Project Digest & Delta Sync; <- [calls] Graph Import & Blueprint Merge Service; <- [calls] HTTP API v1 Router & Body Guardrails; <- [calls] MCP Mutation & Project Sync Tools

### Knowledge Graph Weighted Search Engine
- **Brief:** PostgreSQL weighted full-text + pg_trgm trigram search across node names, aliases, briefs, descriptions, sections, and code anchors (files, symbols, endpoints) with LIKE fallback.
- **Files:** `backend/src/knn/modules/knowledge_graph/service.py` | **Symbols:** `search_nodes`, `_search_nodes_like_fallback`, `_build_snippet`
- **Description:** Implements `search_nodes`, `_search_nodes_like_fallback`, and `_build_snippet` in `backend/src/knn/modules/knowledge_graph/service.py`. Ranks matches using PostgreSQL `ts_rank_cd` + `similarity()` + exact/prefix bonuses across names, aliases, briefs, descriptions, `node_sections`, and JSONB `metadata` code anchors (`files`, `symbols`, `endpoints`) — requiring zero vector DBs.
- **Implementation & Invariants:** Designed to stay fast and low-RAM on a 2 vCPU / 4 GB RAM VPS at <= 500 nodes per repository.
- **Outgoing Dependencies:** -> [calls] Repository Lifecycle & Quota Service; -> [calls] Text Normalization & UUID Guard; -> [reads_from] Table: nodes & node_aliases; -> [reads_from] Table: node_sections; -> [reads_from] Table: categories & node_categories
- **Incoming Callers / Dependents:** <- [calls] AI Assistant & Proposal Workflow Service; <- [calls] HTTP API v1 Router & Body Guardrails; <- [calls] MCP Discovery & Retrieval Tools

### Knowledge Graph Traversal & Impact Engine
- **Brief:** Directional 1-2 hop recursive CTE impact analysis (upstream callers vs downstream dependencies) and bounded BFS shortest-path queries.
- **Files:** `backend/src/knn/modules/knowledge_graph/service.py` | **Symbols:** `get_neighbors`, `find_shortest_path`, `traverse_impact_graph`, `analyze_change_impact`
- **Description:** Implements `get_neighbors`, `find_shortest_path`, `traverse_impact_graph`, and `analyze_change_impact` in `backend/src/knn/modules/knowledge_graph/service.py`. Resolves seed nodes from target names, file paths, or symbol names and walks directed edges strictly without zig-zagging (`upstream` vs `downstream`).
- **Implementation & Invariants:** Powers one-shot 2-hop blast-radius discovery in MCP `analyze_change_impact` and REST impact endpoints.
- **Outgoing Dependencies:** -> [calls] Repository Lifecycle & Quota Service; -> [calls] Knowledge Graph Node Resolution & Auto-Link; -> [reads_from] Table: nodes & node_aliases; -> [reads_from] Table: edges (Hybrid Directed & Labeled)
- **Incoming Callers / Dependents:** <- [calls] HTTP API v1 Router & Body Guardrails; <- [calls] MCP Impact & Path Tools; <- [calls] Workflow: Pre-Edit Impact Analysis

### Knowledge Graph Project Digest & Delta Sync
- **Brief:** Compact repository digest generation, incremental delta synchronization with file_hashes/commit_sha drift metadata, and node_revisions 1-click undo audit history.
- **Files:** `backend/src/knn/modules/knowledge_graph/service.py` | **Symbols:** `get_project_digest`, `sync_project_delta`, `record_revision`, `list_revisions`, `normalize_node_metadata`
- **Description:** Implements `get_project_digest`, `sync_project_delta`, `record_revision`, `list_revisions`, and `normalize_node_metadata` in `backend/src/knn/modules/knowledge_graph/service.py`. Validates code-anchor metadata keys (`node_type`, `files`, `symbols`, `endpoints`, `commit_sha`, `file_hashes`, `last_synced_at`) and records before/after snapshots for rollback.
- **Implementation & Invariants:** Calls `cache.invalidate_repo` after applying delta nodes, sections, and edges.
- **Outgoing Dependencies:** -> [calls] Knowledge Graph Node CRUD; -> [calls] Knowledge Graph Node Resolution & Auto-Link; -> [calls] Knowledge Graph Hybrid Directed Edges; -> [calls] Redis Cache & Repo Invalidation; -> [writes_to] Table: node_revisions; -> [writes_to] Table: repositories
- **Incoming Callers / Dependents:** <- [calls] HTTP API v1 Router & Body Guardrails; <- [calls] MCP Discovery & Retrieval Tools; <- [calls] MCP Mutation & Project Sync Tools; <- [calls] Workflow: Post-Task Delta Sync & Drift Detection

### Graph Import & Blueprint Merge Service
- **Brief:** JSON v1.0 export/import, bulk graph merging (fail/skip/merge_append/overwrite), and Project P blueprint ingestion with auto-repo creation.
- **Files:** `backend/src/knn/modules/import_export/service.py` | **Symbols:** `export_repository_json`, `import_repository_json`, `merge_graph_batch`, `ingest_project_blueprint`
- **Description:** Implements `export_repository_json`, `import_repository_json`, `merge_graph_batch`, and `ingest_project_blueprint` in `backend/src/knn/modules/import_export/service.py`. Supports `dry_run` preview, directed edge normalization, auto-binding unbound Key X authorizations, and `cache.invalidate_repo`.
- **Implementation & Invariants:** Respects `KNN_MAX_IMPORT_BODY_BYTES` (10 MB) and node quotas (`<= 500` in Server Mode).
- **Outgoing Dependencies:** -> [calls] Repository Lifecycle & Quota Service; -> [calls] Knowledge Graph Node CRUD; -> [calls] Knowledge Graph Hybrid Directed Edges; -> [calls] MCP Access & Key X Authorization Service; -> [calls] Redis Cache & Repo Invalidation; -> [calls] Audit Trail Sanitizer; -> [writes_to] Table: nodes & node_aliases; -> [writes_to] Table: edges (Hybrid Directed & Labeled)
- **Incoming Callers / Dependents:** <- [calls] Tabular CSV & XLSX Importer; <- [calls] Seed Data & Community Bootstrapper; <- [calls] HTTP API v1 Router & Body Guardrails; <- [calls] MCP Mutation & Project Sync Tools; <- [calls] Workflow: Project P Ingest & Blueprint Bootstrap

### Tabular CSV & XLSX Importer
- **Brief:** Delimiter-sniffed CSV and zip-bomb-guarded multi-sheet XLSX graph importers writing import_jobs records.
- **Files:** `backend/src/knn/modules/import_export/service.py` | **Symbols:** `import_repository_csv`, `import_repository_xlsx`, `_detect_csv_delimiter`, `_validate_xlsx_zip_guard`, `_parse_multisheet_xlsx`
- **Description:** Implements `import_repository_csv`, `import_repository_xlsx`, `_detect_csv_delimiter`, `_validate_xlsx_zip_guard`, and `_parse_multisheet_xlsx` in `backend/src/knn/modules/import_export/service.py`.
- **Implementation & Invariants:** Guards against oversized/malicious ZIP entries before parsing workbook sheets into graph batches.
- **Outgoing Dependencies:** -> [calls] Graph Import & Blueprint Merge Service; -> [writes_to] Table: audit_logs, import_jobs & reports
- **Incoming Callers / Dependents:** <- [calls] HTTP API v1 Router & Body Guardrails

### AI Assistant & Proposal Workflow Service
- **Brief:** In-app graph-grounded AI chat tool loop (MAX_TOOL_ROUNDS=4) and BR-17 change_proposals lifecycle (PROPOSAL_TTL_MINUTES=30).
- **Files:** `backend/src/knn/modules/ai/service.py` | **Symbols:** `SUPPORTED_PROPOSAL_OPS`, `PROPOSAL_TTL_MINUTES`, `MAX_TOOL_ROUNDS`, `create_proposal`, `list_proposals`
- **Description:** Implements conversation persistence (`ai_conversations`, `ai_messages`), daily quota tracking (`ai_daily_usage`), bounded tool rounds (`MAX_TOOL_ROUNDS = 4`), and BR-17 change proposals (`SUPPORTED_PROPOSAL_OPS`, `PROPOSAL_TTL_MINUTES = 30`, `create_proposal`, `list_proposals`, approve/reject) in `backend/src/knn/modules/ai/service.py`.
- **Implementation & Invariants:** Calls `graph_service.resolve_node_ref` and `cache.invalidate_repo` when approving proposals into live graph state.
- **Outgoing Dependencies:** -> [depends_on] Core Settings & Secret Loader; -> [depends_on] Local TOML Configuration Engine; -> [calls] Repository Lifecycle & Quota Service; -> [calls] Knowledge Graph Node Resolution & Auto-Link; -> [calls] Knowledge Graph Node CRUD; -> [calls] Knowledge Graph Weighted Search Engine; -> [calls] Redis Cache & Repo Invalidation; -> [writes_to] Table: change_proposals; -> [writes_to] Table: ai_conversations, ai_messages & ai_daily_usage
- **Incoming Callers / Dependents:** <- [calls] HTTP API v1 Router & Body Guardrails; <- [calls] MCP Mutation & Project Sync Tools

### MCP Access & Key X Authorization Service
- **Brief:** Manages account-scoped or repo-bound Key X tokens, validates scopes (VALID_SCOPES/WRITE_SCOPES) and approval_mode, and resolves MCP request context.
- **Files:** `backend/src/knn/modules/mcp_access/service.py` | **Symbols:** `VALID_SCOPES`, `WRITE_SCOPES`, `VALID_APPROVAL_MODES`, `create_authorization`, `bind_authorization_repository`, `revoke_authorization`, `resolve_mcp_context`
- **Description:** Implements `create_authorization`, `list_authorizations`, `bind_authorization_repository`, `update_authorization`, `revoke_authorization`, and `resolve_mcp_context` in `backend/src/knn/modules/mcp_access/service.py`. Stores hashed secrets in `mcp_authorizations` with nullable `repository_id` (Migration 005) for first-blueprint auto-binding.
- **Implementation & Invariants:** Called by `interfaces/http/api_v1.py` on every `/mcp` request and by `import_export/service.py` on auto-bind.
- **Outgoing Dependencies:** -> [calls] Crypto, JWT & Secret Hashing; -> [calls] Repository Lifecycle & Quota Service; -> [writes_to] Table: mcp_authorizations; -> [enforces] Rule: Key X Scope Enforcement & Credential Redirect Guard
- **Incoming Callers / Dependents:** <- [calls] Graph Import & Blueprint Merge Service; <- [calls] HTTP API v1 Router & Body Guardrails; <- [calls] Workflow: External Key X Authorization & Auto-Binding

### Community Voting, Reviews & Preferences
- **Brief:** Public repository upvote-only voting, application reviews, moderation reports, and per-user graph view preferences.
- **Files:** `backend/src/knn/modules/community/service.py` | **Symbols:** `vote_repository`, `remove_vote`, `upsert_app_review`, `create_report`, `get_view_preferences`, `update_view_preferences`
- **Description:** Implements `vote_repository`, `remove_vote`, `get_repo_votes`, `upsert_app_review`, `delete_app_review`, `list_app_reviews`, `create_report`, `get_view_preferences`, and `update_view_preferences` in `backend/src/knn/modules/community/service.py`.
- **Implementation & Invariants:** Writes audit records for reports and respects Migration 002 upvote-only semantics.
- **Outgoing Dependencies:** -> [calls] Repository Lifecycle & Quota Service; -> [calls] Audit Trail Sanitizer; -> [calls] Redis Cache & Repo Invalidation; -> [writes_to] Table: repository_votes, app_reviews & user_view_preferences; -> [writes_to] Table: audit_logs, import_jobs & reports
- **Incoming Callers / Dependents:** <- [calls] HTTP API v1 Router & Body Guardrails

### Admin Governance & Analytics Service
- **Brief:** Admin-gated user management, statistics rollups, moderation reports, audit log inspection, sample repo creation, and Prometheus metrics export.
- **Files:** `backend/src/knn/modules/administration/service.py` | **Symbols:** `_require_admin`, `get_statistics`, `list_users`, `update_user`, `list_audit_logs`, `get_live_overview`, `get_prometheus_metrics`
- **Description:** Implements `_require_admin`, `get_statistics`, `refresh_statistics`, `list_users`, `update_user`, `create_sample_repo`, `list_reports`, `update_report`, `list_audit_logs`, `get_live_overview`, `get_analytics`, `get_infrastructure_history`, and `get_prometheus_metrics` in `backend/src/knn/modules/administration/service.py`.
- **Implementation & Invariants:** Calls `cache.invalidate_repo` when modifying repositories/samples and delegates telemetry collection to `monitoring.py`.
- **Outgoing Dependencies:** -> [calls] Repository Lifecycle & Quota Service; -> [calls] Infrastructure & Container Monitoring; -> [calls] Redis Cache & Repo Invalidation; -> [writes_to] Table: users & user_profiles; -> [reads_from] Table: audit_logs, import_jobs & reports; -> [reads_from] Table: admin_statistics, analytics_hourly_rollups & infra_metrics_samples
- **Incoming Callers / Dependents:** <- [calls] HTTP API v1 Router & Body Guardrails

### Infrastructure & Container Monitoring
- **Brief:** Collects host cgroup v2 CPU/RAM, Docker container stats (via read-only docker-proxy), PostgreSQL metrics, capacity assessments, and webhook/email alerts.
- **Files:** `backend/src/knn/modules/administration/monitoring.py` | **Symbols:** `collect_docker_containers`, `collect_system_metrics`, `assess_capacity`, `evaluate_alerts`, `persist_infra_sample`
- **Description:** Implements `collect_docker_containers`, `collect_system_metrics`, `assess_capacity`, `evaluate_alerts`, `dispatch_alerts_if_needed`, and `persist_infra_sample` in `backend/src/knn/modules/administration/monitoring.py`.
- **Implementation & Invariants:** Persists periodic telemetry into `infra_metrics_samples` to monitor AWS VPS 2 vCPU / 4 GB RAM headroom.
- **Outgoing Dependencies:** -> [calls] PostgreSQL Connection Pool; -> [calls] Redis Cache & Repo Invalidation; -> [writes_to] Table: admin_statistics, analytics_hourly_rollups & infra_metrics_samples
- **Incoming Callers / Dependents:** <- [calls] Admin Governance & Analytics Service

### Seed Data & Community Bootstrapper
- **Brief:** Sample Knowledge Orbit graph seed and CLI script for bootstrapping public demo repositories.
- **Files:** `backend/seeds/knowledge_orbit.py`, `backend/seeds/knowledge_orbit.sql`, `scripts/seed_community_repos.py` | **Symbols:** `knowledge_orbit`, `seed_community_repos`
- **Description:** Provides sample repository data in `backend/seeds/knowledge_orbit.py` and `backend/seeds/knowledge_orbit.sql`, plus `scripts/seed_community_repos.py` for seeding public demo graphs.
- **Implementation & Invariants:** Used during fresh local or staging setup to populate an example knowledge graph.
- **Outgoing Dependencies:** -> [calls] Repository Lifecycle & Quota Service; -> [calls] Graph Import & Blueprint Merge Service

### Legacy Bridge Compatibility Shim
- **Brief:** Thin backward-compatible script shims delegating stdio MCP bridging and scanning to cli/knn_cli/bridge.py.
- **Files:** `scripts/knn_agent_bridge.py`, `scripts/knn_mcp_stdio.py` | **Symbols:** `run_mcp_stdio`, `scan_directory`
- **Description:** Preserves existing invocations of `scripts/knn_agent_bridge.py` and `scripts/knn_mcp_stdio.py` by delegating `run_mcp_stdio` and `scan_directory` to `cli/knn_cli/bridge.py` without duplicating scanner logic.
- **Implementation & Invariants:** Keeps legacy IDE MCP configs working while consolidating all logic in `cli/knn_cli/bridge.py`.
- **Outgoing Dependencies:** -> [calls] CLI Stdio Bridge & Zero-LLM Scanner

### Token Evaluation Benchmark Suite
- **Brief:** 5-arm (R/M/S/O/K) multi-turn LLM evaluation harness with symmetric prompts, deterministic grader, task-clustered paired bootstrap, Effective USD accounting, and Phase B setup cost tracker.
- **Files:** `benchmarks/token_eval/runner/harness.py`, `benchmarks/token_eval/runner/arm_adapters.py`, `benchmarks/token_eval/runner/openrouter_client.py`, `benchmarks/token_eval/runner/setup_cost.py`, `benchmarks/token_eval/grader/scoring.py`, `benchmarks/token_eval/grader/report.py` | **Symbols:** `run_benchmark`, `build_arm_adapter`, `grade_trace`, `cluster_paired_bootstrap_savings`, `measure_setup_costs`
- **Description:** Evaluates KNN MCP against Raw Repo (R), Static RepoMap (M), Progressive Skill (S), and Obsidian MCP (O) across T1-T6 tasks in `benchmarks/token_eval/` without modifying target repositories on disk.
- **Implementation & Invariants:** Supports both `--dry-run` ($0) and live OpenRouter + live `--knn-url` execution across `compact` and `full` MCP profiles.
- **Outgoing Dependencies:** -> [calls] MCP JSON-RPC 2.0 Server & Profile Router; -> [calls] CLI Stdio Bridge & Zero-LLM Scanner

## Data Model (14)

### Table: users & user_profiles
- **Brief:** Core account credentials, role flags, and public profile metadata with case-insensitive unique email and username indexes.
- **Files:** `backend/migrations/001_baseline.sql` | **Symbols:** `users`, `user_profiles`, `users_email_key`, `user_profiles_username_key`
- **Description:** Defined in `backend/migrations/001_baseline.sql`. `users` stores account state, password hash, and admin role; `user_profiles` stores display name and username indexed by `users_email_key` and `user_profiles_username_key`.
- **Implementation & Invariants:** Referenced by `auth_sessions`, `repositories`, `mcp_authorizations`, `change_proposals`, and `audit_logs`.
- **Incoming Callers / Dependents:** <- [writes_to] Identity & Auth Service; <- [writes_to] Admin Governance & Analytics Service

### Table: auth_sessions & email_otps
- **Brief:** Hashed refresh-token session records and time-limited email OTP verification challenges.
- **Files:** `backend/migrations/001_baseline.sql` | **Symbols:** `auth_sessions`, `email_otps`
- **Description:** Defined in `backend/migrations/001_baseline.sql`. Supports revocable refresh sessions and hashed one-time verification codes.
- **Implementation & Invariants:** Managed exclusively by `modules/identity/service.py`.
- **Incoming Callers / Dependents:** <- [writes_to] Identity & Auth Service

### Table: repositories
- **Brief:** Knowledge repository container storing owner, visibility, optimistic version, home_node_id, and JSONB project metadata (tech_stack, last_synced_commit).
- **Files:** `backend/migrations/001_baseline.sql`, `backend/migrations/005_project_graph_code_anchors.sql` | **Symbols:** `repositories`
- **Description:** Defined in `001_baseline.sql` and extended in `005_project_graph_code_anchors.sql` with JSONB `metadata` for Project P sync state (`project_root_name`, `tech_stack`, `last_synced_commit`, `last_synced_at`).
- **Implementation & Invariants:** Parent foreign-key scope for `nodes`, `categories`, `edges`, `node_revisions`, `change_proposals`, and `mcp_authorizations`.
- **Incoming Callers / Dependents:** <- [writes_to] Repository Lifecycle & Quota Service; <- [writes_to] Knowledge Graph Node CRUD; <- [writes_to] Knowledge Graph Project Digest & Delta Sync

### Table: nodes & node_aliases
- **Brief:** Core knowledge graph vertices with normalized_name, brief, description, optimistic version, JSONB code-anchor metadata (files/symbols/endpoints/file_hashes), and alias table.
- **Files:** `backend/migrations/001_baseline.sql`, `backend/migrations/005_project_graph_code_anchors.sql` | **Symbols:** `nodes`, `node_aliases`
- **Description:** Defined in `001_baseline.sql` and extended in `005_project_graph_code_anchors.sql` with GIN-indexed JSONB `metadata` holding verified code anchors (`node_type`, `files`, `symbols`, `endpoints`, `commit_sha`, `file_hashes`, `last_synced_at`).
- **Implementation & Invariants:** Indexed for PostgreSQL weighted FTS + `pg_trgm` similarity search without external vector stores.
- **Incoming Callers / Dependents:** <- [writes_to] Knowledge Graph Node CRUD; <- [reads_from] Knowledge Graph Node Resolution & Auto-Link; <- [reads_from] Knowledge Graph Weighted Search Engine; <- [reads_from] Knowledge Graph Traversal & Impact Engine; <- [writes_to] Graph Import & Blueprint Merge Service

### Table: node_sections
- **Brief:** Ordered titled Markdown sub-sections attached to a node for surgical L2 section reads and incremental delta patches.
- **Files:** `backend/migrations/001_baseline.sql` | **Symbols:** `node_sections`
- **Description:** Defined in `backend/migrations/001_baseline.sql`. Stores `(node_id, position, title, content)` so MCP `get_node(section_title=...)` and `patch_node_section` avoid loading or rewriting entire node descriptions.
- **Implementation & Invariants:** Indexed and searched by `knowledge_graph/service.py:search_nodes`.
- **Incoming Callers / Dependents:** <- [writes_to] Knowledge Graph Node CRUD; <- [reads_from] Knowledge Graph Weighted Search Engine

### Table: categories & node_categories
- **Brief:** Repository-scoped categories (7 canonical Project P categories) and node-category junction with partial unique primary-category index.
- **Files:** `backend/migrations/001_baseline.sql` | **Symbols:** `categories`, `node_categories`, `node_categories_primary_key`
- **Description:** Defined in `backend/migrations/001_baseline.sql`. Enforces at most one `is_primary=true` category per node via `node_categories_primary_key`.
- **Implementation & Invariants:** Drives L0 knowledge map grouping and Project Digest category counts.
- **Incoming Callers / Dependents:** <- [writes_to] Knowledge Graph Node CRUD; <- [reads_from] Knowledge Graph Weighted Search Engine

### Table: edges (Hybrid Directed & Labeled)
- **Brief:** Hybrid undirected and directed labeled graph edges with partial unique indexes edges_undirected_uniq and edges_directed_uniq and no self-loops.
- **Files:** `backend/migrations/001_baseline.sql`, `backend/migrations/006_directed_labeled_edges.sql` | **Symbols:** `edges`, `edges_undirected_uniq`, `edges_directed_uniq`
- **Description:** Defined in `001_baseline.sql` and upgraded in `006_directed_labeled_edges.sql` with `is_directed BOOLEAN` and `relation_type VARCHAR(64)`. Partial unique index `edges_undirected_uniq` deduplicates `(repository_id, least(node_a_id,node_b_id), greatest(node_a_id,node_b_id), lower(btrim(relation_type))) WHERE NOT is_directed`, while `edges_directed_uniq` deduplicates `(repository_id, node_a_id, node_b_id, lower(btrim(relation_type))) WHERE is_directed`.
- **Implementation & Invariants:** Allows distinct directed relation types (`calls`, `depends_on`, `reads_from`, `writes_to`) between the same pair of nodes while forbidding duplicates and self-loops.
- **Incoming Callers / Dependents:** <- [writes_to] Knowledge Graph Hybrid Directed Edges; <- [reads_from] Knowledge Graph Traversal & Impact Engine; <- [writes_to] Graph Import & Blueprint Merge Service; <- [reads_from] Frontend Interactive Graph Engine

### Table: node_revisions
- **Brief:** Immutable before/after JSONB snapshots of every auto-applied MCP or REST node/delta mutation enabling 1-click undo auditability.
- **Files:** `backend/migrations/004_merge_revisions_search_telemetry.sql` | **Symbols:** `node_revisions`
- **Description:** Defined in `backend/migrations/004_merge_revisions_search_telemetry.sql`. Stores `repository_id`, `node_id`, `actor_id`, `authorization_id`, `source`, `operation`, `before_snapshot`, `after_snapshot`, and `reverted_at`.
- **Implementation & Invariants:** Written automatically by `_dispatch_mutation` and `sync_project_delta` when `approval_mode='auto'`.
- **Incoming Callers / Dependents:** <- [writes_to] Knowledge Graph Project Digest & Delta Sync

### Table: mcp_authorizations
- **Brief:** External Key X MCP credentials with hashed token, nullable repository_id (account-level auto-bind), scopes array, approval_mode, and expiry/revocation.
- **Files:** `backend/migrations/001_baseline.sql`, `backend/migrations/005_project_graph_code_anchors.sql` | **Symbols:** `mcp_authorizations`
- **Description:** Defined in `001_baseline.sql` and updated in `005_project_graph_code_anchors.sql` to make `repository_id` nullable so an account-level Key X binds automatically on first `ingest_project_blueprint` or `create_or_update_repository`.
- **Implementation & Invariants:** Queried on every authenticated `/mcp` request by `mcp_access/service.py:resolve_mcp_context`.
- **Incoming Callers / Dependents:** <- [writes_to] MCP Access & Key X Authorization Service

### Table: change_proposals
- **Brief:** Pending/approved/rejected BR-17 graph change proposals created by AI chat or MCP review-mode mutations.
- **Files:** `backend/migrations/001_baseline.sql` | **Symbols:** `change_proposals`
- **Description:** Defined in `backend/migrations/001_baseline.sql`. Stores structured mutation `payload` (`create_node`, `update_node`, `delete_node`, `create_edge`, `remove_edge`, `batch_merge_graph`), `status`, `source`, and `expires_at` (`PROPOSAL_TTL_MINUTES=30`).
- **Implementation & Invariants:** Reviewed and approved/rejected by repository owners in the web UI or REST API.
- **Incoming Callers / Dependents:** <- [writes_to] AI Assistant & Proposal Workflow Service

### Table: ai_conversations, ai_messages & ai_daily_usage
- **Brief:** In-app AI chat history and per-user daily token/request usage counters.
- **Files:** `backend/migrations/001_baseline.sql`, `backend/migrations/003_ai_agent_sessions_usage.sql` | **Symbols:** `ai_conversations`, `ai_messages`, `ai_daily_usage`
- **Description:** Defined in `001_baseline.sql` and `003_ai_agent_sessions_usage.sql`. Tracks conversation threads, messages with tool citations, and daily quota usage.
- **Implementation & Invariants:** Managed by `modules/ai/service.py`.
- **Incoming Callers / Dependents:** <- [writes_to] AI Assistant & Proposal Workflow Service

### Table: repository_votes, app_reviews & user_view_preferences
- **Brief:** Upvote-only public repository votes (Migration 002), user app reviews, and saved graph layout preferences.
- **Files:** `backend/migrations/001_baseline.sql`, `backend/migrations/002_upvote_only.sql` | **Symbols:** `repository_votes`, `app_reviews`, `user_view_preferences`
- **Description:** Defined in `001_baseline.sql` and refined in `002_upvote_only.sql` to enforce upvote-only repository voting.
- **Implementation & Invariants:** Managed by `modules/community/service.py`.
- **Incoming Callers / Dependents:** <- [reads_from] Repository Lifecycle & Quota Service; <- [writes_to] Community Voting, Reviews & Preferences

### Table: audit_logs, import_jobs & reports
- **Brief:** Sanitized security/MCP audit trail, bulk import job records, and community abuse reports.
- **Files:** `backend/migrations/001_baseline.sql` | **Symbols:** `audit_logs`, `import_jobs`, `reports`
- **Description:** Defined in `backend/migrations/001_baseline.sql`. `audit_logs` records actor, action, source (`rest`/`mcp`), result, request_id, and redacted metadata.
- **Implementation & Invariants:** Written via `core/audit.py:write_audit` and queried by `modules/administration/service.py`.
- **Incoming Callers / Dependents:** <- [writes_to] Audit Trail Sanitizer; <- [writes_to] Tabular CSV & XLSX Importer; <- [writes_to] Community Voting, Reviews & Preferences; <- [reads_from] Admin Governance & Analytics Service

### Table: admin_statistics, analytics_hourly_rollups & infra_metrics_samples
- **Brief:** Platform-wide counters, hourly search/usage rollups, and periodic VPS container/Postgres resource samples.
- **Files:** `backend/migrations/001_baseline.sql`, `backend/migrations/004_merge_revisions_search_telemetry.sql` | **Symbols:** `admin_statistics`, `analytics_hourly_rollups`, `infra_metrics_samples`
- **Description:** Defined in `001_baseline.sql` and `004_merge_revisions_search_telemetry.sql` to support admin dashboards and VPS capacity alerts without heavy APM infrastructure.
- **Implementation & Invariants:** Populated by `modules/administration/monitoring.py` and queried by `modules/administration/service.py`.
- **Incoming Callers / Dependents:** <- [reads_from] Admin Governance & Analytics Service; <- [writes_to] Infrastructure & Container Monitoring

## API & Contract (10)

### HTTP API v1 Router & Body Guardrails
- **Brief:** FastAPI application exposing /api/v1/* REST endpoints, POST /mcp JSON-RPC endpoint (with ?profile & ?structured resolution and 2 MiB body cap), and POST /api/v1/repositories/{id}/drift.
- **Files:** `backend/src/knn/interfaces/http/api_v1.py` | **Symbols:** `app`, `POST /mcp`, `POST /api/v1/repositories/{repo_id}/drift`
- **Description:** Primary HTTP interface in `backend/src/knn/interfaces/http/api_v1.py`. Enforces per-route request body caps (`KNN_MAX_JSON_BODY_BYTES=512KB` for standard JSON, `KNN_MAX_MCP_BODY_BYTES=2MiB` for `/mcp`, `KNN_MAX_IMPORT_BODY_BYTES=10MB` for imports), resolves MCP profile (`?profile` > `X-KNN-MCP-Profile` > local/server default `compact`), resolves `include_structured_content`, authenticates JWT or Key X tokens, and exposes stale-anchor drift checks.
- **Implementation & Invariants:** Delegates business logic cleanly to domain modules and `interfaces/mcp/server.py:handle_mcp_rpc`.
- **Outgoing Dependencies:** -> [depends_on] Core Settings & Secret Loader; -> [depends_on] Local TOML Configuration Engine; -> [calls] PostgreSQL Connection Pool; -> [calls] Identity & Auth Service; -> [calls] Repository Lifecycle & Quota Service; -> [calls] Knowledge Graph Node CRUD; -> [calls] Knowledge Graph Hybrid Directed Edges; -> [calls] Knowledge Graph Weighted Search Engine; -> [calls] Knowledge Graph Traversal & Impact Engine; -> [calls] Knowledge Graph Project Digest & Delta Sync; -> [calls] Graph Import & Blueprint Merge Service; -> [calls] Tabular CSV & XLSX Importer; -> [calls] AI Assistant & Proposal Workflow Service; -> [calls] MCP Access & Key X Authorization Service; -> [calls] Community Voting, Reviews & Preferences; -> [calls] Admin Governance & Analytics Service; -> [calls] MCP JSON-RPC 2.0 Server & Profile Router; -> [enforces] Rule: MCP Compact Profile Default & No structuredContent Bloat
- **Incoming Callers / Dependents:** <- [serves] KNN System Overview; <- [orchestrates] Split Deployment Topology (Vercel + AWS VPS); <- [orchestrates] Local Personal Mode Runtime; <- [calls] CLI Stdio Bridge & Zero-LLM Scanner; <- [calls] Frontend HTTP API Client; <- [calls] Workflow: Post-Task Delta Sync & Drift Detection

### MCP JSON-RPC 2.0 Server & Profile Router
- **Brief:** MCP JSON-RPC 2.0 dispatcher supporting 24 handlers, compact (6-tool default, 4 read-only) vs full profiles, scope/repo guards, and built-in Project P prompts.
- **Files:** `backend/src/knn/interfaces/mcp/server.py` | **Symbols:** `handle_mcp_rpc`, `TOOL_DEFINITIONS`, `PROMPT_DEFINITIONS`, `AUTO_OVERWRITE_MAX_NODES`, `_effective_auto_overwrite_max_nodes`, `_enforce_repo_scope`, `_check_tool_scope`
- **Description:** Implements `handle_mcp_rpc`, `TOOL_DEFINITIONS`, `PROMPT_DEFINITIONS`, `_enforce_repo_scope`, `_check_tool_scope`, and `_dispatch_mutation` in `backend/src/knn/interfaces/mcp/server.py`. Defaults to `compact` profile (6 core tools, ~600 schema tokens, omitting `structuredContent`) while keeping all 24 handlers callable via `tools/call` and stripping internal `requiredScope` keys from `tools/list`.
- **Implementation & Invariants:** Audits every tool invocation via `core/audit.py:write_audit`.
- **Outgoing Dependencies:** -> [orchestrates] MCP Discovery & Retrieval Tools; -> [orchestrates] MCP Impact & Path Tools; -> [orchestrates] MCP Mutation & Project Sync Tools; -> [calls] Audit Trail Sanitizer; -> [depends_on] Local TOML Configuration Engine; -> [implements] 3-Tier L0/L1/L2 MCP Wire Format; -> [implements] Dual-Mode Mutation Router; -> [enforces] Rule: BR-17 Dual-Mode Mutation & Auto-Overwrite Guardrail; -> [enforces] Rule: MCP Compact Profile Default & No structuredContent Bloat; -> [enforces] Rule: Key X Scope Enforcement & Credential Redirect Guard
- **Incoming Callers / Dependents:** <- [serves] KNN System Overview; <- [calls] CLI Stdio Bridge & Zero-LLM Scanner; <- [calls] HTTP API v1 Router & Body Guardrails; <- [calls] Workflow: External Key X Authorization & Auto-Binding; <- [calls] Token Evaluation Benchmark Suite

### MCP Discovery & Retrieval Tools
- **Brief:** Core read-side MCP tools returning bounded L0/L1/L2 Markdown with code anchors, symbols, and incident edges.
- **Files:** `backend/src/knn/interfaces/mcp/server.py` | **Symbols:** `_tool_get_project_digest`, `_tool_search_nodes`, `_tool_get_node`, `_tool_query_context`, `_tool_get_knowledge_map`
- **Description:** Implements `_tool_get_project_digest`, `_tool_search_nodes`, `_tool_get_node`, `_tool_query_context`, `_tool_get_knowledge_map`, and `_tool_list_repositories` in `backend/src/knn/interfaces/mcp/server.py`. `get_project_digest`, `search_nodes`, and `get_node` form the 3 read tools of the `compact` profile.
- **Implementation & Invariants:** Calls `knowledge_graph/service.py` search, snapshot, digest, and node resolution routines.
- **Outgoing Dependencies:** -> [calls] Knowledge Graph Weighted Search Engine; -> [calls] Knowledge Graph Node CRUD; -> [calls] Knowledge Graph Node Resolution & Auto-Link; -> [calls] Knowledge Graph Project Digest & Delta Sync
- **Incoming Callers / Dependents:** <- [orchestrates] MCP JSON-RPC 2.0 Server & Profile Router

### MCP Impact & Path Tools
- **Brief:** Graph traversal MCP tools exposing 1-2 hop directional upstream/downstream blast-radius analysis with files, symbols, and labeled edges.
- **Files:** `backend/src/knn/interfaces/mcp/server.py` | **Symbols:** `_tool_analyze_change_impact`, `_tool_get_neighbors`, `_tool_find_path`
- **Description:** Implements `_tool_analyze_change_impact`, `_tool_get_neighbors`, and `_tool_find_path` in `backend/src/knn/interfaces/mcp/server.py`. `analyze_change_impact` is included in the 6-tool `compact` profile with a neutral, scientific tool description.
- **Implementation & Invariants:** Renders upstream callers, downstream dependencies, code-anchor files/symbols, and directed edge arrows in one bounded call.
- **Outgoing Dependencies:** -> [calls] Knowledge Graph Traversal & Impact Engine; -> [calls] Knowledge Graph Node Resolution & Auto-Link
- **Incoming Callers / Dependents:** <- [orchestrates] MCP JSON-RPC 2.0 Server & Profile Router; <- [calls] Workflow: Pre-Edit Impact Analysis

### MCP Mutation & Project Sync Tools
- **Brief:** Write-side MCP tools routed via Dual-Mode Mutation Router for incremental delta sync, blueprint ingestion, section patching, and directed edge updates.
- **Files:** `backend/src/knn/interfaces/mcp/server.py` | **Symbols:** `_tool_sync_project_delta`, `_tool_ingest_project_blueprint`, `_tool_upsert_node`, `_tool_patch_node_section`, `_tool_manage_edges`, `_tool_batch_merge_graph`
- **Description:** Implements `_tool_sync_project_delta`, `_tool_ingest_project_blueprint`, `_tool_upsert_node`, `_tool_patch_node_section`, `_tool_manage_edges`, `_tool_batch_merge_graph`, and `_tool_delete_node` in `backend/src/knn/interfaces/mcp/server.py`. `sync_project_delta` and `ingest_project_blueprint` are the 2 write tools in the `compact` profile (omitted automatically for read-only Key X tokens).
- **Implementation & Invariants:** Invalidates Redis cache (`cache.invalidate_repo`) and records `node_revisions` when auto-applied.
- **Outgoing Dependencies:** -> [calls] Knowledge Graph Node CRUD; -> [calls] Knowledge Graph Node Resolution & Auto-Link; -> [calls] Knowledge Graph Hybrid Directed Edges; -> [calls] Knowledge Graph Project Digest & Delta Sync; -> [calls] Graph Import & Blueprint Merge Service; -> [calls] AI Assistant & Proposal Workflow Service; -> [calls] Redis Cache & Repo Invalidation
- **Incoming Callers / Dependents:** <- [orchestrates] MCP JSON-RPC 2.0 Server & Profile Router; <- [calls] Workflow: Project P Ingest & Blueprint Bootstrap; <- [calls] Workflow: Post-Task Delta Sync & Drift Detection

### Frontend HTTP API Client
- **Brief:** Zero-build ES Module REST client resolving API_BASE from meta/window config with JWT bearer headers and token refresh.
- **Files:** `frontend/app/api.js` | **Symbols:** `API_BASE`, `api`, `getAccessToken`, `getRefreshToken`, `setTokens`, `clearTokens`, `consumeOAuthFragment`
- **Description:** Implements `API_BASE`, `api`, `getAccessToken`, `getRefreshToken`, `setTokens`, `clearTokens`, and `consumeOAuthFragment` in `frontend/app/api.js` for the Vercel-hosted static frontend.
- **Implementation & Invariants:** Connects the Vercel static UI to the AWS VPS FastAPI `/api/v1/*` endpoints.
- **Outgoing Dependencies:** -> [calls] HTTP API v1 Router & Body Guardrails
- **Incoming Callers / Dependents:** <- [calls] Frontend Application Shell; <- [calls] Frontend Interactive Graph Engine; <- [calls] Frontend AI Chat & Proposal Panel; <- [calls] Frontend Account, IO & MCP Quick-Connect

### Frontend Application Shell
- **Brief:** Main zero-build ES Module SPA coordinator wiring repository selection, node inspection, graph canvas, AI panel, and account modals.
- **Files:** `frontend/app/app.js` | **Symbols:** `app`
- **Description:** Coordinates workspace state, navigation, search, node editing, and modal controllers in `frontend/app/app.js` without any bundler or framework runtime.
- **Implementation & Invariants:** Imports `api.js`, `graph.js`, `ai_panel.js`, `account_io.js`, and `markdown_renderer.js`.
- **Outgoing Dependencies:** -> [calls] Frontend HTTP API Client; -> [orchestrates] Frontend Interactive Graph Engine; -> [orchestrates] Frontend AI Chat & Proposal Panel; -> [orchestrates] Frontend Account, IO & MCP Quick-Connect
- **Incoming Callers / Dependents:** <- [serves] KNN System Overview

### Frontend Interactive Graph Engine
- **Brief:** Interactive canvas/force graph renderer supporting directed edge arrows, relation labels, category colors, and impact highlighting.
- **Files:** `frontend/app/graph.js` | **Symbols:** `KnowledgeGraphEngine`, `NODE_SIZE_PERCENT`
- **Description:** Implements `KnowledgeGraphEngine` and `NODE_SIZE_PERCENT` in `frontend/app/graph.js` to visualize undirected and Migration-006 directed labeled edges.
- **Implementation & Invariants:** Consumes graph snapshots and edge directionality metadata from `api.js`.
- **Outgoing Dependencies:** -> [calls] Frontend HTTP API Client; -> [reads_from] Table: edges (Hybrid Directed & Labeled)
- **Incoming Callers / Dependents:** <- [orchestrates] Frontend Application Shell

### Frontend AI Chat & Proposal Panel
- **Brief:** In-app AI chat interface with graph-grounded citations and 1-click BR-17 change proposal approval/rejection.
- **Files:** `frontend/app/ai_panel.js` | **Symbols:** `createAiPanel`
- **Description:** Implements `createAiPanel` in `frontend/app/ai_panel.js`, rendering grounded responses via `markdown_renderer.js` and managing pending `change_proposals`.
- **Implementation & Invariants:** Communicates with `/api/v1/repositories/{id}/ai/*` and proposal endpoints via `api.js`.
- **Outgoing Dependencies:** -> [calls] Frontend HTTP API Client; -> [calls] Frontend Account, IO & MCP Quick-Connect
- **Incoming Callers / Dependents:** <- [orchestrates] Frontend Application Shell

### Frontend Account, IO & MCP Quick-Connect
- **Brief:** Import/export modals, Key X MCP Quick-Connect snippets (/mcp?profile=compact), Local Settings modal, and zero-innerHTML safe Markdown renderer.
- **Files:** `frontend/app/account_io.js`, `frontend/app/markdown_renderer.js` | **Symbols:** `createImportExportController`, `createAccountModalController`, `createLocalSettingsModalController`, `renderRichMarkdown`, `sanitizeExternalUrl`
- **Description:** Combines `createImportExportController`, `createAccountModalController`, and `createLocalSettingsModalController` in `frontend/app/account_io.js` with `renderRichMarkdown`, `sanitizeExternalUrl`, and `buildLexiconMatcher` in `frontend/app/markdown_renderer.js`.
- **Implementation & Invariants:** Strict zero-`innerHTML` DOM construction prevents XSS on Vercel under strict CSP; MCP Quick-Connect defaults to compact profile.
- **Outgoing Dependencies:** -> [calls] Frontend HTTP API Client; -> [enforces] Rule: Zero-innerHTML Frontend & Audit Secret Redaction
- **Incoming Callers / Dependents:** <- [orchestrates] Frontend Application Shell; <- [calls] Frontend AI Chat & Proposal Panel; <- [calls] Workflow: External Key X Authorization & Auto-Binding

## Workflow (4)

### Workflow: Project P Ingest & Blueprint Bootstrap
- **Brief:** Two-stage project onboarding: deterministic `knn scan` (0 LLM tokens) extracts modules, symbols, directed edges, and file hashes, followed by `ingest_project_blueprint`.
- **Files:** `cli/knn_cli/bridge.py`, `backend/src/knn/interfaces/mcp/server.py`, `backend/src/knn/modules/import_export/service.py` | **Symbols:** `scan_directory`, `_tool_ingest_project_blueprint`, `ingest_project_blueprint`
- **Description:** Bootstraps a repository into KNN across `cli/knn_cli/bridge.py:scan_directory` -> MCP `ingest_project_blueprint` -> `import_export/service.py:ingest_project_blueprint`, creating the 7 canonical categories and auto-binding unbound Key X authorizations.
- **Implementation & Invariants:** Eliminates cold-start LLM crawling cost for structural dependencies while allowing optional targeted LLM enrichment of architectural rules.
- **Outgoing Dependencies:** -> [calls] CLI Stdio Bridge & Zero-LLM Scanner; -> [calls] MCP Mutation & Project Sync Tools; -> [calls] Graph Import & Blueprint Merge Service

### Workflow: Pre-Edit Impact Analysis
- **Brief:** Resolves target files/symbols/nodes and returns 1-2 hop directional upstream callers and downstream dependencies before modifying code.
- **Files:** `backend/src/knn/interfaces/mcp/server.py`, `backend/src/knn/modules/knowledge_graph/service.py` | **Symbols:** `_tool_analyze_change_impact`, `analyze_change_impact`, `traverse_impact_graph`
- **Description:** Executes MCP `analyze_change_impact` -> `knowledge_graph/service.py:analyze_change_impact` -> `traverse_impact_graph` so coding agents inspect impacted rules, APIs, and callers in a single bounded call before editing.
- **Implementation & Invariants:** Avoids multi-turn recursive grep loops across large codebases.
- **Outgoing Dependencies:** -> [calls] MCP Impact & Path Tools; -> [calls] Knowledge Graph Traversal & Impact Engine

### Workflow: Post-Task Delta Sync & Drift Detection
- **Brief:** Incrementally updates touched nodes, sections, edges, commit_sha, and file_hashes via sync_project_delta and detects stale anchors via POST /drift.
- **Files:** `backend/src/knn/interfaces/mcp/server.py`, `backend/src/knn/interfaces/http/api_v1.py`, `backend/src/knn/modules/knowledge_graph/service.py` | **Symbols:** `_tool_sync_project_delta`, `sync_project_delta`, `record_revision`
- **Description:** After a coding task lands, agents call MCP `sync_project_delta` to persist changed anchors and record `node_revisions`. Subsequent sessions or CI can call `POST /api/v1/repositories/{repo_id}/drift` with current file hashes from `knn scan` to pinpoint stale nodes.
- **Implementation & Invariants:** Keeps knowledge graph synchronized across fresh chat sessions at low incremental token cost.
- **Outgoing Dependencies:** -> [calls] MCP Mutation & Project Sync Tools; -> [calls] Knowledge Graph Project Digest & Delta Sync; -> [calls] HTTP API v1 Router & Body Guardrails

### Workflow: External Key X Authorization & Auto-Binding
- **Brief:** Issues hashed account-level or repo-bound Key X tokens via UI/REST, validates scopes on /mcp, and auto-binds unbound tokens on first blueprint ingest.
- **Files:** `backend/src/knn/modules/mcp_access/service.py`, `backend/src/knn/interfaces/mcp/server.py`, `frontend/app/account_io.js` | **Symbols:** `create_authorization`, `resolve_mcp_context`, `bind_authorization_repository`, `_enforce_repo_scope`
- **Description:** End-to-end external MCP auth flow across `frontend/app/account_io.js` -> `api_v1.py` -> `mcp_access/service.py` -> `mcp/server.py`.
- **Implementation & Invariants:** Read-only Key X tokens automatically see a 4-tool read-only compact schema on `tools/list`.
- **Outgoing Dependencies:** -> [calls] MCP Access & Key X Authorization Service; -> [calls] MCP JSON-RPC 2.0 Server & Profile Router; -> [calls] Frontend Account, IO & MCP Quick-Connect

## Decision & Rule (6)

### Rule: Scale Cap <= 500 Nodes & AWS VPS Resource Budget
- **Brief:** Repositories are capped at <= 500 nodes in Server Mode (KNN_NODE_QUOTA=500) so PostgreSQL + Redis run comfortably on 2 vCPU / 4 GB RAM / 15 GB disk without vector DBs.
- **Files:** `backend/src/knn/core/config.py`, `infra/compose.yaml`, `infra/compose.app.yaml`, `infra/api/Dockerfile` | **Symbols:** `Settings`, `KNN_NODE_QUOTA`, `KNN_MAX_MCP_BODY_BYTES`
- **Description:** Architectural decision capping Server Mode repositories at 500 nodes (`KNN_NODE_QUOTA=500`, `KNN_USER_REPO_QUOTA=2`, `KNN_MAX_MCP_BODY_BYTES=2097152`, `KNN_MAX_IMPORT_BODY_BYTES=10485760`) while keeping Local Mode unlimited (`0`). Deliberately avoids heavy ML/embedding or vector-DB sidecars so the entire backend fits in 2 vCPU / 4 GB RAM.
- **Implementation & Invariants:** PostgreSQL weighted FTS + `pg_trgm` + directed BFS provides deterministic sub-50ms retrieval at <= 500 nodes.
- **Incoming Callers / Dependents:** <- [enforces] Split Deployment Topology (Vercel + AWS VPS)

### Rule: BR-17 Dual-Mode Mutation & Auto-Overwrite Guardrail
- **Brief:** Forces human-reviewed BR-17 change_proposals whenever approval_mode=review OR a bulk overwrite exceeds AUTO_OVERWRITE_MAX_NODES (5 in Server Mode, configurable 20 in Local Mode).
- **Files:** `backend/src/knn/interfaces/mcp/server.py`, `backend/src/knn/core/local_config.py`, `backend/src/knn/modules/ai/service.py` | **Symbols:** `AUTO_OVERWRITE_MAX_NODES`, `_effective_auto_overwrite_max_nodes`, `PROPOSAL_TTL_MINUTES`, `_dispatch_mutation`
- **Description:** Prevents runaway automated agents from silently overwriting an entire knowledge graph. Even when `approval_mode='auto'` and `graph:write` is granted, `batch_merge_graph` with `conflict_strategy='overwrite'` forces `review` mode if `to_merge > _effective_auto_overwrite_max_nodes()` (`AUTO_OVERWRITE_MAX_NODES = 5` in Server Mode, `limits.auto_overwrite_max_nodes` in Local Mode). Proposals expire after `PROPOSAL_TTL_MINUTES = 30`.
- **Implementation & Invariants:** All direct auto-mode writes record reversible `node_revisions` snapshots.
- **Incoming Callers / Dependents:** <- [enforces] MCP JSON-RPC 2.0 Server & Profile Router

### Rule: Migration 006 Directed vs Undirected Edge Uniqueness
- **Brief:** Undirected edges default to relation_type='related' with symmetric deduplication; directed edges preserve from->to direction and support multiple labeled relations per pair.
- **Files:** `backend/migrations/006_directed_labeled_edges.sql`, `backend/src/knn/modules/knowledge_graph/service.py` | **Symbols:** `edges_undirected_uniq`, `edges_directed_uniq`, `upsert_edge`, `normalize_relation_type`
- **Description:** Enforced at both database level (`edges_undirected_uniq` and `edges_directed_uniq` in `006_directed_labeled_edges.sql`) and service level (`upsert_edge`, `create_edge`, `update_edge`, `normalize_relation_type` in `knowledge_graph/service.py`). Self-loops are always rejected; `relation_type` is trimmed and capped at 64 chars.
- **Implementation & Invariants:** Enables accurate directional upstream/downstream impact traversal without breaking legacy undirected personal notes.
- **Incoming Callers / Dependents:** <- [enforces] Knowledge Graph Hybrid Directed Edges

### Rule: Key X Scope Enforcement & Credential Redirect Guard
- **Brief:** Enforces repository binding + granular scopes on /mcp and blocks HTTP redirects in CLI stdio bridge via _NoRedirects so Bearer tokens never leak.
- **Files:** `backend/src/knn/modules/mcp_access/service.py`, `backend/src/knn/interfaces/mcp/server.py`, `cli/knn_cli/bridge.py` | **Symbols:** `VALID_SCOPES`, `WRITE_SCOPES`, `_enforce_repo_scope`, `_check_tool_scope`, `_NoRedirects`, `_send_rpc`
- **Description:** Combines server-side Key X verification (`mcp_access/service.py:resolve_mcp_context`, `server.py:_enforce_repo_scope`, `_check_tool_scope` against `VALID_SCOPES`/`WRITE_SCOPES`) with client-side `_NoRedirects` (`HTTPRedirectHandler` returning `None`) in `cli/knn_cli/bridge.py:_send_rpc`.
- **Implementation & Invariants:** Guarantees a repo-bound Key X receives 403 Forbidden if attempting to access another repository UUID.
- **Incoming Callers / Dependents:** <- [enforces] CLI Stdio Bridge & Zero-LLM Scanner; <- [enforces] MCP Access & Key X Authorization Service; <- [enforces] MCP JSON-RPC 2.0 Server & Profile Router

### Rule: Zero-innerHTML Frontend & Audit Secret Redaction
- **Brief:** Frontend renders all Markdown/UI strictly via DOM APIs (zero innerHTML, sanitized external URLs); backend redacts sensitive keys in audit_logs and local TOML API responses.
- **Files:** `frontend/app/markdown_renderer.js`, `backend/src/knn/core/audit.py`, `backend/src/knn/core/local_config.py` | **Symbols:** `renderRichMarkdown`, `sanitizeExternalUrl`, `_is_sensitive_key`, `_sanitize_value`, `MASKED_SECRET`
- **Description:** Enforces XSS defense-in-depth in `frontend/app/markdown_renderer.js` (`renderRichMarkdown`, `sanitizeExternalUrl`) and secret hygiene in `backend/src/knn/core/audit.py` (`_is_sensitive_key`, `_sanitize_value`) and `local_config.py` (`MASKED_SECRET`).
- **Implementation & Invariants:** Prevents token exfiltration via Markdown injection, audit log dumps, or local settings endpoints.
- **Incoming Callers / Dependents:** <- [enforces] Frontend Account, IO & MCP Quick-Connect

### Rule: MCP Compact Profile Default & No structuredContent Bloat
- **Brief:** Defaults /mcp to profile=compact (6 core tools, ~600 schema tokens) and omits duplicate structuredContent JSON unless full/structured is explicitly requested.
- **Files:** `backend/src/knn/interfaces/mcp/server.py`, `backend/src/knn/core/config.py`, `backend/src/knn/interfaces/http/api_v1.py` | **Symbols:** `TOOL_DEFINITIONS`, `handle_mcp_rpc`, `KNN_MCP_DEFAULT_PROFILE`
- **Description:** Reduces per-turn MCP tool schema tax by ~80% compared to exposing all 24 tools (~3,800+ tokens) and eliminates ~50% wire duplication from `structuredContent`. Resolved via `?profile` > `X-KNN-MCP-Profile` > `KNN_MCP_DEFAULT_PROFILE` (`compact` in both Server and Local Mode), while `tools/call` remains 100% backward-compatible for all 24 handlers.
- **Implementation & Invariants:** Raw `file_hashes` drift maps are never leaked into `format_node_l2` Markdown output.
- **Incoming Callers / Dependents:** <- [enforces] HTTP API v1 Router & Body Guardrails; <- [enforces] MCP JSON-RPC 2.0 Server & Profile Router
