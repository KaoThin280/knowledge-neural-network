# Core Config, Security, Audit, PostgreSQL Pool, Redis Cache & CLI

## Core Settings & Secret Loader
- **Category:** Module
- **Brief:** Centralized frozen Settings loaded from environment variables, reading DB password from KNN_DB_PASSWORD_FILE with PGPASSWORD fallback, plus quota and MCP profile defaults.
- **Files:** `backend/src/knn/core/config.py` | **Symbols:** `Settings`, `_bool_env`, `_read_db_password`, `load_llm_runtime_config`, `validate_production_settings`, `load_settings`, `settings`
- **Description:** Defines immutable `Settings` via `load_settings()` in `backend/src/knn/core/config.py`. Reads PostgreSQL secret from `KNN_DB_PASSWORD_FILE` (default `/run/secrets/app_db_password`) falling back to `PGPASSWORD` via `_read_db_password`, parses LLM runtime configs (`load_llm_runtime_config`), validates production invariants (`validate_production_settings`), and sets Server Mode defaults (`KNN_NODE_QUOTA=500`, `KNN_MAX_IMPORT_BODY_BYTES=10485760`, `KNN_MAX_MCP_BODY_BYTES=2097152`, `KNN_MCP_DEFAULT_PROFILE=compact`).
- **Implementation & Invariants:** Exported singleton `settings` is imported by database, cache, security, MCP server, HTTP API, and all domain services.
- **Incoming:** <- [depends_on] Local TOML Configuration Engine; <- [depends_on] Crypto, JWT & Secret Hashing; <- [depends_on] PostgreSQL Connection Pool; <- [depends_on] Redis Cache & Repo Invalidation; <- [depends_on] SMTP OTP Mailer; <- [depends_on] Identity & Auth Service; <- [depends_on] Repository Lifecycle & Quota Service; <- [depends_on] AI Assistant & Proposal Workflow Service; <- [depends_on] HTTP API v1 Router & Body Guardrails

## Local TOML Configuration Engine
- **Category:** Module
- **Brief:** Atomic TOML reader/writer and validator for Local Personal Mode settings, MCP profile/auth mode, LLM keys (masked on read), and local limits.
- **Files:** `backend/src/knn/core/local_config.py`, `knn.local.toml.example` | **Symbols:** `MASKED_SECRET`, `VALID_MCP_AUTH_MODES`, `VALID_APPROVAL_MODES`, `VALID_MCP_PROFILES`, `get_local_config_path`, `_normalize_config`, `_write_toml_atomic`
- **Description:** Manages `.knn/knn.local.toml` in `backend/src/knn/core/local_config.py` with atomic file writes (`_write_toml_atomic`), secret masking (`MASKED_SECRET`), and strict validation against `VALID_MCP_AUTH_MODES`, `VALID_APPROVAL_MODES`, and `VALID_MCP_PROFILES` (`compact`, `full`).
- **Implementation & Invariants:** Provides `limits.auto_overwrite_max_nodes` (default 20), `mcp.default_profile` (`compact`), and `mcp.include_structured_content` (`false`) for Local Mode.
- **Outgoing:** -> [depends_on] Core Settings & Secret Loader; -> [depends_on] Domain Error Hierarchy
- **Incoming:** <- [depends_on] Local Personal Mode Runtime; <- [depends_on] CLI Docker Stack & Local Config Controller; <- [depends_on] AI Assistant & Proposal Workflow Service; <- [depends_on] HTTP API v1 Router & Body Guardrails; <- [depends_on] MCP JSON-RPC 2.0 Server & Profile Router

## Domain Error Hierarchy
- **Category:** Module
- **Brief:** Unified structured domain exception AppError(status, code, message) translated cleanly into HTTP JSON errors and MCP JSON-RPC errors.
- **Files:** `backend/src/knn/core/errors.py` | **Symbols:** `AppError`
- **Description:** Provides `AppError` in `backend/src/knn/core/errors.py` carrying HTTP status code, machine-readable error code (`validation_error`, `forbidden`, `not_found`, `conflict`), and human-readable message across all modules.
- **Implementation & Invariants:** Caught by `api_v1.py` middleware to emit structured REST error bodies and by MCP RPC error handling.
- **Incoming:** <- [depends_on] Local TOML Configuration Engine; <- [depends_on] Text Normalization & UUID Guard; <- [depends_on] Crypto, JWT & Secret Hashing

## Text Normalization & UUID Guard
- **Category:** Module
- **Brief:** Unicode NFC/casefold text normalization, strict UUID validation, length-bounded text validation, and boundary-safe term matching for auto-linking.
- **Files:** `backend/src/knn/core/normalization.py` | **Symbols:** `normalize_text`, `parse_uuid`, `validate_text`, `match_term_in_text`
- **Description:** Implements `normalize_text`, `parse_uuid`, `validate_text`, and `match_term_in_text` in `backend/src/knn/core/normalization.py` to keep node/alias/category matching consistent across Vietnamese and English text.
- **Implementation & Invariants:** Used across graph CRUD, alias resolution, search, import/export, MCP access, and AI chat grounding.
- **Outgoing:** -> [depends_on] Domain Error Hierarchy
- **Incoming:** <- [calls] Identity & Auth Service; <- [calls] Repository Lifecycle & Quota Service; <- [calls] Knowledge Graph Node CRUD; <- [calls] Knowledge Graph Node Resolution & Auto-Link; <- [calls] Knowledge Graph Weighted Search Engine

## Crypto, JWT & Secret Hashing
- **Category:** Module
- **Brief:** Password hashing/verification, SHA-256 secret hashing for opaque tokens/Key X, OTP generation, and HS256 JWT access token signing/decoding.
- **Files:** `backend/src/knn/core/security.py` | **Symbols:** `hash_password`, `verify_password`, `hash_secret`, `generate_otp_code`, `generate_opaque_token`, `create_access_token`, `decode_access_token`
- **Description:** Implements `hash_password`, `verify_password`, `hash_secret`, `generate_otp_code`, `generate_opaque_token`, `create_access_token`, and `decode_access_token` in `backend/src/knn/core/security.py`.
- **Implementation & Invariants:** Ensures Key X MCP bearer tokens and refresh tokens are stored only as hashes in PostgreSQL.
- **Outgoing:** -> [depends_on] Core Settings & Secret Loader; -> [depends_on] Domain Error Hierarchy
- **Incoming:** <- [calls] Identity & Auth Service; <- [calls] MCP Access & Key X Authorization Service

## Audit Trail Sanitizer
- **Category:** Module
- **Brief:** Writes structured audit_logs entries while recursively redacting sensitive keys (tokens, secrets, passwords, authorization headers).
- **Files:** `backend/src/knn/core/audit.py` | **Symbols:** `write_audit`, `_is_sensitive_key`, `_sanitize_value`, `_optional_uuid`
- **Description:** Provides `write_audit` in `backend/src/knn/core/audit.py` with `_is_sensitive_key`, `_sanitize_value`, and `_optional_uuid` so REST, MCP tool calls, imports, and community actions are auditable without leaking credentials.
- **Implementation & Invariants:** Every MCP `tools/call` writes an `audit_logs` record tagged with `source='mcp'`, `authorization_id`, `client_id`, and `approval_mode`.
- **Outgoing:** -> [writes_to] Table: audit_logs, import_jobs & reports
- **Incoming:** <- [calls] Graph Import & Blueprint Merge Service; <- [calls] Community Voting, Reviews & Preferences; <- [calls] MCP JSON-RPC 2.0 Server & Profile Router

## PostgreSQL Connection Pool
- **Category:** Module
- **Brief:** psycopg3 connection pool lifecycle, transactional context manager db_transaction, health checks, and pool utilization metrics.
- **Files:** `backend/src/knn/infrastructure/database/pool.py` | **Symbols:** `init_pool`, `close_pool`, `db_transaction`, `check_db_health`, `get_pool_metrics`
- **Description:** Manages PostgreSQL 16 connections via `init_pool`, `close_pool`, `db_transaction`, `check_db_health`, and `get_pool_metrics` in `backend/src/knn/infrastructure/database/pool.py`.
- **Implementation & Invariants:** All HTTP endpoints and MCP tool calls execute inside `db_transaction()` for atomic commit/rollback.
- **Outgoing:** -> [depends_on] Core Settings & Secret Loader
- **Incoming:** <- [depends_on] Split Deployment Topology (Vercel + AWS VPS); <- [calls] Infrastructure & Container Monitoring; <- [calls] HTTP API v1 Router & Body Guardrails

## Redis Cache & Repo Invalidation
- **Category:** Module
- **Brief:** Redis-backed snapshot/search cache with repository-scoped invalidation (cache.invalidate_repo), rate-limiting helpers, and latency percentiles.
- **Files:** `backend/src/knn/infrastructure/cache/redis_cache.py` | **Symbols:** `RedisCache`, `cache`, `invalidate_repo`, `_percentile`
- **Description:** Implements `RedisCache` singleton `cache` in `backend/src/knn/infrastructure/cache/redis_cache.py`. Exposes `invalidate_repo(repo_id)` to evict cached graph snapshots and digests after any node, edge, repo, import, or admin mutation.
- **Implementation & Invariants:** Directly invoked by 6 modules: `knowledge_graph/service.py`, `repositories/service.py`, `import_export/service.py`, `ai/service.py`, `administration/service.py`, and `interfaces/mcp/server.py`.
- **Outgoing:** -> [depends_on] Core Settings & Secret Loader
- **Incoming:** <- [depends_on] Split Deployment Topology (Vercel + AWS VPS); <- [calls] Identity & Auth Service; <- [calls] Repository Lifecycle & Quota Service; <- [calls] Knowledge Graph Node CRUD; <- [calls] Knowledge Graph Hybrid Directed Edges; <- [calls] Knowledge Graph Project Digest & Delta Sync; <- [calls] Graph Import & Blueprint Merge Service; <- [calls] AI Assistant & Proposal Workflow Service; <- [calls] Community Voting, Reviews & Preferences; <- [calls] Admin Governance & Analytics Service; <- [calls] Infrastructure & Container Monitoring; <- [calls] MCP Mutation & Project Sync Tools

## SMTP OTP Mailer
- **Category:** Module
- **Brief:** Transactional SMTP email sender for registration verification and password-reset OTP codes.
- **Files:** `backend/src/knn/infrastructure/email/smtp_mailer.py` | **Symbols:** `send_otp_email`
- **Description:** Implements `send_otp_email` in `backend/src/knn/infrastructure/email/smtp_mailer.py` using SMTP configuration from `Settings`.
- **Implementation & Invariants:** Called exclusively by `modules/identity/service.py` when issuing email OTPs.
- **Outgoing:** -> [depends_on] Core Settings & Secret Loader
- **Incoming:** <- [calls] Identity & Auth Service

## CLI Entrypoint & Subcommands
- **Category:** Module
- **Brief:** Argparse CLI exposing init, start, stop, status, logs, config, mcp (--profile, --structured), and scan (--compact, --no-edges, --no-hashes).
- **Files:** `cli/knn_cli/main.py` | **Symbols:** `_build_parser`, `main`
- **Description:** Defines `_build_parser` and `main` in `cli/knn_cli/main.py`, routing Docker workspace commands to `docker_ctl.py` and MCP stdio / project scanning commands to `bridge.py`.
- **Implementation & Invariants:** Entry point for local open-source developers managing the Docker stack or connecting IDE Coding Agents.
- **Outgoing:** -> [calls] CLI Stdio Bridge & Zero-LLM Scanner; -> [calls] CLI Docker Stack & Local Config Controller
- **Incoming:** <- [serves] KNN System Overview

## CLI Stdio Bridge & Zero-LLM Scanner
- **Category:** Module
- **Brief:** Stdio-to-HTTP JSON-RPC 2.0 MCP bridge with _NoRedirects credential guard and Python-stdlib zero-LLM repository scanner generating symbols, directed dependency edges, and CRLF-normalized file hashes.
- **Files:** `cli/knn_cli/bridge.py` | **Symbols:** `DEFAULT_MCP_URL`, `_NoRedirects`, `_send_rpc`, `build_mcp_headers`, `run_mcp_stdio`, `scan_directory`, `analyze_python_file`, `compute_file_hash`, `detect_git_commit`
- **Description:** Defines `DEFAULT_MCP_URL = 'http://127.0.0.1:8000/mcp'`, `_NoRedirects` (an `HTTPRedirectHandler` returning `None` so Bearer credentials never leak across HTTP redirects), `_send_rpc`, `build_mcp_headers` (`X-KNN-MCP-Profile`, `X-KNN-MCP-Structured`), and `run_mcp_stdio` in `cli/knn_cli/bridge.py`. Also implements `scan_directory(root, include_edges=True, include_hashes=True)` using Python stdlib only: Python AST imports (`analyze_python_file`), JS/TS imports + tsconfig paths, SQL FK/view/DML cross-language refs (`depends_on`, `reads_from`, `writes_to`), `detect_git_commit`, and 16-char CRLF-normalized SHA-256 `compute_file_hash`.
- **Implementation & Invariants:** Produces an `ingest_project_blueprint`-compatible JSON payload at 0 LLM tokens, warning on stderr if `len(nodes) > 500`.
- **Outgoing:** -> [calls] HTTP API v1 Router & Body Guardrails; -> [calls] MCP JSON-RPC 2.0 Server & Profile Router; -> [enforces] Rule: Key X Scope Enforcement & Credential Redirect Guard
- **Incoming:** <- [calls] CLI Entrypoint & Subcommands; <- [calls] Legacy Bridge Compatibility Shim; <- [calls] Workflow: Project P Ingest & Blueprint Bootstrap; <- [calls] Token Evaluation Benchmark Suite

## CLI Docker Stack & Local Config Controller
- **Category:** Module
- **Brief:** Manages the knn-local Docker Compose stack and bootstraps/edits .knn/knn.local.toml with unlimited local defaults and compact MCP profile.
- **Files:** `cli/knn_cli/docker_ctl.py` | **Symbols:** `COMPOSE_PROJECT`, `DEFAULT_LOCAL_CONFIG_TOML`, `init_workspace`, `start_stack`, `load_local_config`, `set_config_key`
- **Description:** Defines `COMPOSE_PROJECT = 'knn-local'` and `DEFAULT_LOCAL_CONFIG_TOML` (`max_repositories = 0`, `max_nodes_per_repo = 0`, `auto_overwrite_max_nodes = 20`, `default_profile = 'compact'`, `include_structured_content = false`) in `cli/knn_cli/docker_ctl.py`, exposing `init_workspace`, `start_stack`, `load_local_config`, and `set_config_key`.
- **Implementation & Invariants:** Orchestrates `infra/compose.yaml` + `infra/compose.local.yaml` without requiring cloud accounts.
- **Outgoing:** -> [implements] Local Personal Mode Runtime; -> [depends_on] Local TOML Configuration Engine
- **Incoming:** <- [orchestrates] Local Personal Mode Runtime; <- [calls] CLI Entrypoint & Subcommands
