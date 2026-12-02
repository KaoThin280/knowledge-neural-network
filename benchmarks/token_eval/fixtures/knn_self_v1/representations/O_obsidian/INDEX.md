---
tags: [moc, index, knn-self-v1]
commit: 591422d37156bda0a42bf43009de31bbcb57dfa6
---

# Knowledge Neural Network (`knn_self_v1`) — Vault MOC (70 notes)

## Architecture (6)
- [[KNN_System_Overview|KNN System Overview]] — Open-source Knowledge Neural Network (KNN) platform combining FastAPI REST/MCP backend, PostgreSQL 16 + Redis, CLI stdio bridge/scanner, and zero-build ES Module frontend.
- [[Split_Deployment_Topology_Vercel_AWS_VPS|Split Deployment Topology (Vercel + AWS VPS)]] — Static ES Module frontend on Vercel paired with single-host Docker Compose backend (API, PostgreSQL 16, Redis, docker-proxy) tuned for 2 vCPU / 4 GB RAM / 15 GB disk.
- [[Local_Personal_Mode_Runtime|Local Personal Mode Runtime]] — Single-user local Docker stack bound to 127.0.0.1 with auto-authenticated local@knn.local account, unlimited local quotas, Ollama support, and knn.local.toml overrides.
- [[3_Tier_L0_L1_L2_MCP_Wire_Format|3-Tier L0/L1/L2 MCP Wire Format]] — Progressive Markdown serialization (L0 knowledge map, L1 context/search, L2 node card) with [[Node Name]] links, token-budget trimming, and compact profile omitting structuredContent.
- [[Dual_Mode_Mutation_Router|Dual-Mode Mutation Router]] — Routes MCP write tools either directly to PostgreSQL + node_revisions in approval_mode=auto or to BR-17 change_proposals in review mode, with an auto-overwrite safety cap.
- [[CI_CD_Architecture_Quality_Gates|CI/CD & Architecture Quality Gates]] — Automated GitHub Actions workflows plus repository-local architecture boundary and Markdown documentation link validators.

## Module (30)
- [[Core_Settings_Secret_Loader|Core Settings & Secret Loader]] — Centralized frozen Settings loaded from environment variables, reading DB password from KNN_DB_PASSWORD_FILE with PGPASSWORD fallback, plus quota and MCP profile defaults.
- [[Local_TOML_Configuration_Engine|Local TOML Configuration Engine]] — Atomic TOML reader/writer and validator for Local Personal Mode settings, MCP profile/auth mode, LLM keys (masked on read), and local limits.
- [[Domain_Error_Hierarchy|Domain Error Hierarchy]] — Unified structured domain exception AppError(status, code, message) translated cleanly into HTTP JSON errors and MCP JSON-RPC errors.
- [[Text_Normalization_UUID_Guard|Text Normalization & UUID Guard]] — Unicode NFC/casefold text normalization, strict UUID validation, length-bounded text validation, and boundary-safe term matching for auto-linking.
- [[Crypto_JWT_Secret_Hashing|Crypto, JWT & Secret Hashing]] — Password hashing/verification, SHA-256 secret hashing for opaque tokens/Key X, OTP generation, and HS256 JWT access token signing/decoding.
- [[Audit_Trail_Sanitizer|Audit Trail Sanitizer]] — Writes structured audit_logs entries while recursively redacting sensitive keys (tokens, secrets, passwords, authorization headers).
- [[PostgreSQL_Connection_Pool|PostgreSQL Connection Pool]] — psycopg3 connection pool lifecycle, transactional context manager db_transaction, health checks, and pool utilization metrics.
- [[Redis_Cache_Repo_Invalidation|Redis Cache & Repo Invalidation]] — Redis-backed snapshot/search cache with repository-scoped invalidation (cache.invalidate_repo), rate-limiting helpers, and latency percentiles.
- [[SMTP_OTP_Mailer|SMTP OTP Mailer]] — Transactional SMTP email sender for registration verification and password-reset OTP codes.
- [[CLI_Entrypoint_Subcommands|CLI Entrypoint & Subcommands]] — Argparse CLI exposing init, start, stop, status, logs, config, mcp (--profile, --structured), and scan (--compact, --no-edges, --no-hashes).
- [[CLI_Stdio_Bridge_Zero_LLM_Scanner|CLI Stdio Bridge & Zero-LLM Scanner]] — Stdio-to-HTTP JSON-RPC 2.0 MCP bridge with _NoRedirects credential guard and Python-stdlib zero-LLM repository scanner generating symbols, directed dependency edges, and CRLF-normalized file hashes.
- [[CLI_Docker_Stack_Local_Config_Controller|CLI Docker Stack & Local Config Controller]] — Manages the knn-local Docker Compose stack and bootstraps/edits .knn/knn.local.toml with unlimited local defaults and compact MCP profile.
- [[Identity_Auth_Service|Identity & Auth Service]] — User registration, email OTP verification, password login, refresh token rotation, and admin bootstrap.
- [[Repository_Lifecycle_Quota_Service|Repository Lifecycle & Quota Service]] — Repository CRUD, visibility access guards (get_repo_for_read/write), Server vs Local quota enforcement, and view/vote decoration.
- [[Knowledge_Graph_Node_CRUD|Knowledge Graph Node CRUD]] — Transactional node creation, optimistic-locked updates, section patching, deletion with neighbor reconnection, and full graph snapshot loading.
- [[Knowledge_Graph_Node_Resolution_Auto_Link|Knowledge Graph Node Resolution & Auto-Link]] — Resolves UUIDs, exact normalized names, or unique aliases to nodes, matches code anchors (files/symbols), and scans descriptions for auto-linking.
- [[Knowledge_Graph_Hybrid_Directed_Edges|Knowledge Graph Hybrid Directed Edges]] — Creates, updates, flips, and deletes undirected or directed labeled edges honoring Migration 006 partial unique indexes.
- [[Knowledge_Graph_Weighted_Search_Engine|Knowledge Graph Weighted Search Engine]] — PostgreSQL weighted full-text + pg_trgm trigram search across node names, aliases, briefs, descriptions, sections, and code anchors (files, symbols, endpoints) with LIKE fallback.
- [[Knowledge_Graph_Traversal_Impact_Engine|Knowledge Graph Traversal & Impact Engine]] — Directional 1-2 hop recursive CTE impact analysis (upstream callers vs downstream dependencies) and bounded BFS shortest-path queries.
- [[Knowledge_Graph_Project_Digest_Delta_Sync|Knowledge Graph Project Digest & Delta Sync]] — Compact repository digest generation, incremental delta synchronization with file_hashes/commit_sha drift metadata, and node_revisions 1-click undo audit history.
- [[Graph_Import_Blueprint_Merge_Service|Graph Import & Blueprint Merge Service]] — JSON v1.0 export/import, bulk graph merging (fail/skip/merge_append/overwrite), and Project P blueprint ingestion with auto-repo creation.
- [[Tabular_CSV_XLSX_Importer|Tabular CSV & XLSX Importer]] — Delimiter-sniffed CSV and zip-bomb-guarded multi-sheet XLSX graph importers writing import_jobs records.
- [[AI_Assistant_Proposal_Workflow_Service|AI Assistant & Proposal Workflow Service]] — In-app graph-grounded AI chat tool loop (MAX_TOOL_ROUNDS=4) and BR-17 change_proposals lifecycle (PROPOSAL_TTL_MINUTES=30).
- [[MCP_Access_Key_X_Authorization_Service|MCP Access & Key X Authorization Service]] — Manages account-scoped or repo-bound Key X tokens, validates scopes (VALID_SCOPES/WRITE_SCOPES) and approval_mode, and resolves MCP request context.
- [[Community_Voting_Reviews_Preferences|Community Voting, Reviews & Preferences]] — Public repository upvote-only voting, application reviews, moderation reports, and per-user graph view preferences.
- [[Admin_Governance_Analytics_Service|Admin Governance & Analytics Service]] — Admin-gated user management, statistics rollups, moderation reports, audit log inspection, sample repo creation, and Prometheus metrics export.
- [[Infrastructure_Container_Monitoring|Infrastructure & Container Monitoring]] — Collects host cgroup v2 CPU/RAM, Docker container stats (via read-only docker-proxy), PostgreSQL metrics, capacity assessments, and webhook/email alerts.
- [[Seed_Data_Community_Bootstrapper|Seed Data & Community Bootstrapper]] — Sample Knowledge Orbit graph seed and CLI script for bootstrapping public demo repositories.
- [[Legacy_Bridge_Compatibility_Shim|Legacy Bridge Compatibility Shim]] — Thin backward-compatible script shims delegating stdio MCP bridging and scanning to cli/knn_cli/bridge.py.
- [[Token_Evaluation_Benchmark_Suite|Token Evaluation Benchmark Suite]] — 5-arm (R/M/S/O/K) multi-turn LLM evaluation harness with symmetric prompts, deterministic grader, task-clustered paired bootstrap, Effective USD accounting, and Phase B setup cost tracker.

## Data Model (14)
- [[Table_users_user_profiles|Table: users & user_profiles]] — Core account credentials, role flags, and public profile metadata with case-insensitive unique email and username indexes.
- [[Table_auth_sessions_email_otps|Table: auth_sessions & email_otps]] — Hashed refresh-token session records and time-limited email OTP verification challenges.
- [[Table_repositories|Table: repositories]] — Knowledge repository container storing owner, visibility, optimistic version, home_node_id, and JSONB project metadata (tech_stack, last_synced_commit).
- [[Table_nodes_node_aliases|Table: nodes & node_aliases]] — Core knowledge graph vertices with normalized_name, brief, description, optimistic version, JSONB code-anchor metadata (files/symbols/endpoints/file_hashes), and alias table.
- [[Table_node_sections|Table: node_sections]] — Ordered titled Markdown sub-sections attached to a node for surgical L2 section reads and incremental delta patches.
- [[Table_categories_node_categories|Table: categories & node_categories]] — Repository-scoped categories (7 canonical Project P categories) and node-category junction with partial unique primary-category index.
- [[Table_edges_Hybrid_Directed_Labeled|Table: edges (Hybrid Directed & Labeled)]] — Hybrid undirected and directed labeled graph edges with partial unique indexes edges_undirected_uniq and edges_directed_uniq and no self-loops.
- [[Table_node_revisions|Table: node_revisions]] — Immutable before/after JSONB snapshots of every auto-applied MCP or REST node/delta mutation enabling 1-click undo auditability.
- [[Table_mcp_authorizations|Table: mcp_authorizations]] — External Key X MCP credentials with hashed token, nullable repository_id (account-level auto-bind), scopes array, approval_mode, and expiry/revocation.
- [[Table_change_proposals|Table: change_proposals]] — Pending/approved/rejected BR-17 graph change proposals created by AI chat or MCP review-mode mutations.
- [[Table_ai_conversations_ai_messages_ai_daily_usage|Table: ai_conversations, ai_messages & ai_daily_usage]] — In-app AI chat history and per-user daily token/request usage counters.
- [[Table_repository_votes_app_reviews_user_view_preferences|Table: repository_votes, app_reviews & user_view_preferences]] — Upvote-only public repository votes (Migration 002), user app reviews, and saved graph layout preferences.
- [[Table_audit_logs_import_jobs_reports|Table: audit_logs, import_jobs & reports]] — Sanitized security/MCP audit trail, bulk import job records, and community abuse reports.
- [[Table_admin_statistics_analytics_hourly_rollups_infra_metrics_sa|Table: admin_statistics, analytics_hourly_rollups & infra_metrics_samples]] — Platform-wide counters, hourly search/usage rollups, and periodic VPS container/Postgres resource samples.

## API & Contract (10)
- [[HTTP_API_v1_Router_Body_Guardrails|HTTP API v1 Router & Body Guardrails]] — FastAPI application exposing /api/v1/* REST endpoints, POST /mcp JSON-RPC endpoint (with ?profile & ?structured resolution and 2 MiB body cap), and POST /api/v1/repositories/{id}/drift.
- [[MCP_JSON_RPC_2_0_Server_Profile_Router|MCP JSON-RPC 2.0 Server & Profile Router]] — MCP JSON-RPC 2.0 dispatcher supporting 24 handlers, compact (6-tool default, 4 read-only) vs full profiles, scope/repo guards, and built-in Project P prompts.
- [[MCP_Discovery_Retrieval_Tools|MCP Discovery & Retrieval Tools]] — Core read-side MCP tools returning bounded L0/L1/L2 Markdown with code anchors, symbols, and incident edges.
- [[MCP_Impact_Path_Tools|MCP Impact & Path Tools]] — Graph traversal MCP tools exposing 1-2 hop directional upstream/downstream blast-radius analysis with files, symbols, and labeled edges.
- [[MCP_Mutation_Project_Sync_Tools|MCP Mutation & Project Sync Tools]] — Write-side MCP tools routed via Dual-Mode Mutation Router for incremental delta sync, blueprint ingestion, section patching, and directed edge updates.
- [[Frontend_HTTP_API_Client|Frontend HTTP API Client]] — Zero-build ES Module REST client resolving API_BASE from meta/window config with JWT bearer headers and token refresh.
- [[Frontend_Application_Shell|Frontend Application Shell]] — Main zero-build ES Module SPA coordinator wiring repository selection, node inspection, graph canvas, AI panel, and account modals.
- [[Frontend_Interactive_Graph_Engine|Frontend Interactive Graph Engine]] — Interactive canvas/force graph renderer supporting directed edge arrows, relation labels, category colors, and impact highlighting.
- [[Frontend_AI_Chat_Proposal_Panel|Frontend AI Chat & Proposal Panel]] — In-app AI chat interface with graph-grounded citations and 1-click BR-17 change proposal approval/rejection.
- [[Frontend_Account_IO_MCP_Quick_Connect|Frontend Account, IO & MCP Quick-Connect]] — Import/export modals, Key X MCP Quick-Connect snippets (/mcp?profile=compact), Local Settings modal, and zero-innerHTML safe Markdown renderer.

## Workflow (4)
- [[Workflow_Project_P_Ingest_Blueprint_Bootstrap|Workflow: Project P Ingest & Blueprint Bootstrap]] — Two-stage project onboarding: deterministic `knn scan` (0 LLM tokens) extracts modules, symbols, directed edges, and file hashes, followed by `ingest_project_blueprint`.
- [[Workflow_Pre_Edit_Impact_Analysis|Workflow: Pre-Edit Impact Analysis]] — Resolves target files/symbols/nodes and returns 1-2 hop directional upstream callers and downstream dependencies before modifying code.
- [[Workflow_Post_Task_Delta_Sync_Drift_Detection|Workflow: Post-Task Delta Sync & Drift Detection]] — Incrementally updates touched nodes, sections, edges, commit_sha, and file_hashes via sync_project_delta and detects stale anchors via POST /drift.
- [[Workflow_External_Key_X_Authorization_Auto_Binding|Workflow: External Key X Authorization & Auto-Binding]] — Issues hashed account-level or repo-bound Key X tokens via UI/REST, validates scopes on /mcp, and auto-binds unbound tokens on first blueprint ingest.

## Decision & Rule (6)
- [[Rule_Scale_Cap_500_Nodes_AWS_VPS_Resource_Budget|Rule: Scale Cap <= 500 Nodes & AWS VPS Resource Budget]] — Repositories are capped at <= 500 nodes in Server Mode (KNN_NODE_QUOTA=500) so PostgreSQL + Redis run comfortably on 2 vCPU / 4 GB RAM / 15 GB disk without vector DBs.
- [[Rule_BR_17_Dual_Mode_Mutation_Auto_Overwrite_Guardrail|Rule: BR-17 Dual-Mode Mutation & Auto-Overwrite Guardrail]] — Forces human-reviewed BR-17 change_proposals whenever approval_mode=review OR a bulk overwrite exceeds AUTO_OVERWRITE_MAX_NODES (5 in Server Mode, configurable 20 in Local Mode).
- [[Rule_Migration_006_Directed_vs_Undirected_Edge_Uniqueness|Rule: Migration 006 Directed vs Undirected Edge Uniqueness]] — Undirected edges default to relation_type='related' with symmetric deduplication; directed edges preserve from->to direction and support multiple labeled relations per pair.
- [[Rule_Key_X_Scope_Enforcement_Credential_Redirect_Guard|Rule: Key X Scope Enforcement & Credential Redirect Guard]] — Enforces repository binding + granular scopes on /mcp and blocks HTTP redirects in CLI stdio bridge via _NoRedirects so Bearer tokens never leak.
- [[Rule_Zero_innerHTML_Frontend_Audit_Secret_Redaction|Rule: Zero-innerHTML Frontend & Audit Secret Redaction]] — Frontend renders all Markdown/UI strictly via DOM APIs (zero innerHTML, sanitized external URLs); backend redacts sensitive keys in audit_logs and local TOML API responses.
- [[Rule_MCP_Compact_Profile_Default_No_structuredContent_Bloat|Rule: MCP Compact Profile Default & No structuredContent Bloat]] — Defaults /mcp to profile=compact (6 core tools, ~600 schema tokens) and omits duplicate structuredContent JSON unless full/structured is explicitly requested.
