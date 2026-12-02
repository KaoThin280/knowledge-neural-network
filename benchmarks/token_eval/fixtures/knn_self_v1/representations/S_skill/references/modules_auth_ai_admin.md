# Identity, AI Proposals, MCP Access (Key X), Community, Admin & Monitoring

## Identity & Auth Service
- **Category:** Module
- **Brief:** User registration, email OTP verification, password login, refresh token rotation, and admin bootstrap.
- **Files:** `backend/src/knn/modules/identity/service.py` | **Symbols:** `register_user`, `verify_email`, `login_user`, `refresh_session`, `bootstrap_admin`, `_issue_otp`, `_verify_otp`
- **Description:** Implements `register_user`, `verify_email`, `login_user`, `refresh_session`, and `bootstrap_admin` in `backend/src/knn/modules/identity/service.py`, storing sessions in `auth_sessions` and OTPs in `email_otps`.
- **Implementation & Invariants:** Uses `core/security.py` for JWT/hashing and `infrastructure/email/smtp_mailer.py` for OTP emails.
- **Outgoing:** -> [depends_on] Core Settings & Secret Loader; -> [calls] Crypto, JWT & Secret Hashing; -> [calls] Text Normalization & UUID Guard; -> [calls] Redis Cache & Repo Invalidation; -> [calls] SMTP OTP Mailer; -> [writes_to] Table: users & user_profiles; -> [writes_to] Table: auth_sessions & email_otps
- **Incoming:** <- [calls] HTTP API v1 Router & Body Guardrails

## AI Assistant & Proposal Workflow Service
- **Category:** Module
- **Brief:** In-app graph-grounded AI chat tool loop (MAX_TOOL_ROUNDS=4) and BR-17 change_proposals lifecycle (PROPOSAL_TTL_MINUTES=30).
- **Files:** `backend/src/knn/modules/ai/service.py` | **Symbols:** `SUPPORTED_PROPOSAL_OPS`, `PROPOSAL_TTL_MINUTES`, `MAX_TOOL_ROUNDS`, `create_proposal`, `list_proposals`
- **Description:** Implements conversation persistence (`ai_conversations`, `ai_messages`), daily quota tracking (`ai_daily_usage`), bounded tool rounds (`MAX_TOOL_ROUNDS = 4`), and BR-17 change proposals (`SUPPORTED_PROPOSAL_OPS`, `PROPOSAL_TTL_MINUTES = 30`, `create_proposal`, `list_proposals`, approve/reject) in `backend/src/knn/modules/ai/service.py`.
- **Implementation & Invariants:** Calls `graph_service.resolve_node_ref` and `cache.invalidate_repo` when approving proposals into live graph state.
- **Outgoing:** -> [depends_on] Core Settings & Secret Loader; -> [depends_on] Local TOML Configuration Engine; -> [calls] Repository Lifecycle & Quota Service; -> [calls] Knowledge Graph Node Resolution & Auto-Link; -> [calls] Knowledge Graph Node CRUD; -> [calls] Knowledge Graph Weighted Search Engine; -> [calls] Redis Cache & Repo Invalidation; -> [writes_to] Table: change_proposals; -> [writes_to] Table: ai_conversations, ai_messages & ai_daily_usage
- **Incoming:** <- [calls] HTTP API v1 Router & Body Guardrails; <- [calls] MCP Mutation & Project Sync Tools

## MCP Access & Key X Authorization Service
- **Category:** Module
- **Brief:** Manages account-scoped or repo-bound Key X tokens, validates scopes (VALID_SCOPES/WRITE_SCOPES) and approval_mode, and resolves MCP request context.
- **Files:** `backend/src/knn/modules/mcp_access/service.py` | **Symbols:** `VALID_SCOPES`, `WRITE_SCOPES`, `VALID_APPROVAL_MODES`, `create_authorization`, `bind_authorization_repository`, `revoke_authorization`, `resolve_mcp_context`
- **Description:** Implements `create_authorization`, `list_authorizations`, `bind_authorization_repository`, `update_authorization`, `revoke_authorization`, and `resolve_mcp_context` in `backend/src/knn/modules/mcp_access/service.py`. Stores hashed secrets in `mcp_authorizations` with nullable `repository_id` (Migration 005) for first-blueprint auto-binding.
- **Implementation & Invariants:** Called by `interfaces/http/api_v1.py` on every `/mcp` request and by `import_export/service.py` on auto-bind.
- **Outgoing:** -> [calls] Crypto, JWT & Secret Hashing; -> [calls] Repository Lifecycle & Quota Service; -> [writes_to] Table: mcp_authorizations; -> [enforces] Rule: Key X Scope Enforcement & Credential Redirect Guard
- **Incoming:** <- [calls] Graph Import & Blueprint Merge Service; <- [calls] HTTP API v1 Router & Body Guardrails; <- [calls] Workflow: External Key X Authorization & Auto-Binding

## Community Voting, Reviews & Preferences
- **Category:** Module
- **Brief:** Public repository upvote-only voting, application reviews, moderation reports, and per-user graph view preferences.
- **Files:** `backend/src/knn/modules/community/service.py` | **Symbols:** `vote_repository`, `remove_vote`, `upsert_app_review`, `create_report`, `get_view_preferences`, `update_view_preferences`
- **Description:** Implements `vote_repository`, `remove_vote`, `get_repo_votes`, `upsert_app_review`, `delete_app_review`, `list_app_reviews`, `create_report`, `get_view_preferences`, and `update_view_preferences` in `backend/src/knn/modules/community/service.py`.
- **Implementation & Invariants:** Writes audit records for reports and respects Migration 002 upvote-only semantics.
- **Outgoing:** -> [calls] Repository Lifecycle & Quota Service; -> [calls] Audit Trail Sanitizer; -> [calls] Redis Cache & Repo Invalidation; -> [writes_to] Table: repository_votes, app_reviews & user_view_preferences; -> [writes_to] Table: audit_logs, import_jobs & reports
- **Incoming:** <- [calls] HTTP API v1 Router & Body Guardrails

## Admin Governance & Analytics Service
- **Category:** Module
- **Brief:** Admin-gated user management, statistics rollups, moderation reports, audit log inspection, sample repo creation, and Prometheus metrics export.
- **Files:** `backend/src/knn/modules/administration/service.py` | **Symbols:** `_require_admin`, `get_statistics`, `list_users`, `update_user`, `list_audit_logs`, `get_live_overview`, `get_prometheus_metrics`
- **Description:** Implements `_require_admin`, `get_statistics`, `refresh_statistics`, `list_users`, `update_user`, `create_sample_repo`, `list_reports`, `update_report`, `list_audit_logs`, `get_live_overview`, `get_analytics`, `get_infrastructure_history`, and `get_prometheus_metrics` in `backend/src/knn/modules/administration/service.py`.
- **Implementation & Invariants:** Calls `cache.invalidate_repo` when modifying repositories/samples and delegates telemetry collection to `monitoring.py`.
- **Outgoing:** -> [calls] Repository Lifecycle & Quota Service; -> [calls] Infrastructure & Container Monitoring; -> [calls] Redis Cache & Repo Invalidation; -> [writes_to] Table: users & user_profiles; -> [reads_from] Table: audit_logs, import_jobs & reports; -> [reads_from] Table: admin_statistics, analytics_hourly_rollups & infra_metrics_samples
- **Incoming:** <- [calls] HTTP API v1 Router & Body Guardrails

## Infrastructure & Container Monitoring
- **Category:** Module
- **Brief:** Collects host cgroup v2 CPU/RAM, Docker container stats (via read-only docker-proxy), PostgreSQL metrics, capacity assessments, and webhook/email alerts.
- **Files:** `backend/src/knn/modules/administration/monitoring.py` | **Symbols:** `collect_docker_containers`, `collect_system_metrics`, `assess_capacity`, `evaluate_alerts`, `persist_infra_sample`
- **Description:** Implements `collect_docker_containers`, `collect_system_metrics`, `assess_capacity`, `evaluate_alerts`, `dispatch_alerts_if_needed`, and `persist_infra_sample` in `backend/src/knn/modules/administration/monitoring.py`.
- **Implementation & Invariants:** Persists periodic telemetry into `infra_metrics_samples` to monitor AWS VPS 2 vCPU / 4 GB RAM headroom.
- **Outgoing:** -> [calls] PostgreSQL Connection Pool; -> [calls] Redis Cache & Repo Invalidation; -> [writes_to] Table: admin_statistics, analytics_hourly_rollups & infra_metrics_samples
- **Incoming:** <- [calls] Admin Governance & Analytics Service

## Seed Data & Community Bootstrapper
- **Category:** Module
- **Brief:** Sample Knowledge Orbit graph seed and CLI script for bootstrapping public demo repositories.
- **Files:** `backend/seeds/knowledge_orbit.py`, `backend/seeds/knowledge_orbit.sql`, `scripts/seed_community_repos.py` | **Symbols:** `knowledge_orbit`, `seed_community_repos`
- **Description:** Provides sample repository data in `backend/seeds/knowledge_orbit.py` and `backend/seeds/knowledge_orbit.sql`, plus `scripts/seed_community_repos.py` for seeding public demo graphs.
- **Implementation & Invariants:** Used during fresh local or staging setup to populate an example knowledge graph.
- **Outgoing:** -> [calls] Repository Lifecycle & Quota Service; -> [calls] Graph Import & Blueprint Merge Service

## Legacy Bridge Compatibility Shim
- **Category:** Module
- **Brief:** Thin backward-compatible script shims delegating stdio MCP bridging and scanning to cli/knn_cli/bridge.py.
- **Files:** `scripts/knn_agent_bridge.py`, `scripts/knn_mcp_stdio.py` | **Symbols:** `run_mcp_stdio`, `scan_directory`
- **Description:** Preserves existing invocations of `scripts/knn_agent_bridge.py` and `scripts/knn_mcp_stdio.py` by delegating `run_mcp_stdio` and `scan_directory` to `cli/knn_cli/bridge.py` without duplicating scanner logic.
- **Implementation & Invariants:** Keeps legacy IDE MCP configs working while consolidating all logic in `cli/knn_cli/bridge.py`.
- **Outgoing:** -> [calls] CLI Stdio Bridge & Zero-LLM Scanner

## Token Evaluation Benchmark Suite
- **Category:** Module
- **Brief:** 5-arm (R/M/S/O/K) multi-turn LLM evaluation harness with symmetric prompts, deterministic grader, task-clustered paired bootstrap, Effective USD accounting, and Phase B setup cost tracker.
- **Files:** `benchmarks/token_eval/runner/harness.py`, `benchmarks/token_eval/runner/arm_adapters.py`, `benchmarks/token_eval/runner/openrouter_client.py`, `benchmarks/token_eval/runner/setup_cost.py`, `benchmarks/token_eval/grader/scoring.py`, `benchmarks/token_eval/grader/report.py` | **Symbols:** `run_benchmark`, `build_arm_adapter`, `grade_trace`, `cluster_paired_bootstrap_savings`, `measure_setup_costs`
- **Description:** Evaluates KNN MCP against Raw Repo (R), Static RepoMap (M), Progressive Skill (S), and Obsidian MCP (O) across T1-T6 tasks in `benchmarks/token_eval/` without modifying target repositories on disk.
- **Implementation & Invariants:** Supports both `--dry-run` ($0) and live OpenRouter + live `--knn-url` execution across `compact` and `full` MCP profiles.
- **Outgoing:** -> [calls] MCP JSON-RPC 2.0 Server & Profile Router; -> [calls] CLI Stdio Bridge & Zero-LLM Scanner
