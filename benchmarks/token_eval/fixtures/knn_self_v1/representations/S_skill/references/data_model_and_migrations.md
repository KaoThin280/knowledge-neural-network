# PostgreSQL 16 Tables & Migrations 001–006

## Table: users & user_profiles
- **Category:** Data Model
- **Brief:** Core account credentials, role flags, and public profile metadata with case-insensitive unique email and username indexes.
- **Files:** `backend/migrations/001_baseline.sql` | **Symbols:** `users`, `user_profiles`, `users_email_key`, `user_profiles_username_key`
- **Description:** Defined in `backend/migrations/001_baseline.sql`. `users` stores account state, password hash, and admin role; `user_profiles` stores display name and username indexed by `users_email_key` and `user_profiles_username_key`.
- **Implementation & Invariants:** Referenced by `auth_sessions`, `repositories`, `mcp_authorizations`, `change_proposals`, and `audit_logs`.
- **Incoming:** <- [writes_to] Identity & Auth Service; <- [writes_to] Admin Governance & Analytics Service

## Table: auth_sessions & email_otps
- **Category:** Data Model
- **Brief:** Hashed refresh-token session records and time-limited email OTP verification challenges.
- **Files:** `backend/migrations/001_baseline.sql` | **Symbols:** `auth_sessions`, `email_otps`
- **Description:** Defined in `backend/migrations/001_baseline.sql`. Supports revocable refresh sessions and hashed one-time verification codes.
- **Implementation & Invariants:** Managed exclusively by `modules/identity/service.py`.
- **Incoming:** <- [writes_to] Identity & Auth Service

## Table: repositories
- **Category:** Data Model
- **Brief:** Knowledge repository container storing owner, visibility, optimistic version, home_node_id, and JSONB project metadata (tech_stack, last_synced_commit).
- **Files:** `backend/migrations/001_baseline.sql`, `backend/migrations/005_project_graph_code_anchors.sql` | **Symbols:** `repositories`
- **Description:** Defined in `001_baseline.sql` and extended in `005_project_graph_code_anchors.sql` with JSONB `metadata` for Project P sync state (`project_root_name`, `tech_stack`, `last_synced_commit`, `last_synced_at`).
- **Implementation & Invariants:** Parent foreign-key scope for `nodes`, `categories`, `edges`, `node_revisions`, `change_proposals`, and `mcp_authorizations`.
- **Incoming:** <- [writes_to] Repository Lifecycle & Quota Service; <- [writes_to] Knowledge Graph Node CRUD; <- [writes_to] Knowledge Graph Project Digest & Delta Sync

## Table: nodes & node_aliases
- **Category:** Data Model
- **Brief:** Core knowledge graph vertices with normalized_name, brief, description, optimistic version, JSONB code-anchor metadata (files/symbols/endpoints/file_hashes), and alias table.
- **Files:** `backend/migrations/001_baseline.sql`, `backend/migrations/005_project_graph_code_anchors.sql` | **Symbols:** `nodes`, `node_aliases`
- **Description:** Defined in `001_baseline.sql` and extended in `005_project_graph_code_anchors.sql` with GIN-indexed JSONB `metadata` holding verified code anchors (`node_type`, `files`, `symbols`, `endpoints`, `commit_sha`, `file_hashes`, `last_synced_at`).
- **Implementation & Invariants:** Indexed for PostgreSQL weighted FTS + `pg_trgm` similarity search without external vector stores.
- **Incoming:** <- [writes_to] Knowledge Graph Node CRUD; <- [reads_from] Knowledge Graph Node Resolution & Auto-Link; <- [reads_from] Knowledge Graph Weighted Search Engine; <- [reads_from] Knowledge Graph Traversal & Impact Engine; <- [writes_to] Graph Import & Blueprint Merge Service

## Table: node_sections
- **Category:** Data Model
- **Brief:** Ordered titled Markdown sub-sections attached to a node for surgical L2 section reads and incremental delta patches.
- **Files:** `backend/migrations/001_baseline.sql` | **Symbols:** `node_sections`
- **Description:** Defined in `backend/migrations/001_baseline.sql`. Stores `(node_id, position, title, content)` so MCP `get_node(section_title=...)` and `patch_node_section` avoid loading or rewriting entire node descriptions.
- **Implementation & Invariants:** Indexed and searched by `knowledge_graph/service.py:search_nodes`.
- **Incoming:** <- [writes_to] Knowledge Graph Node CRUD; <- [reads_from] Knowledge Graph Weighted Search Engine

## Table: categories & node_categories
- **Category:** Data Model
- **Brief:** Repository-scoped categories (7 canonical Project P categories) and node-category junction with partial unique primary-category index.
- **Files:** `backend/migrations/001_baseline.sql` | **Symbols:** `categories`, `node_categories`, `node_categories_primary_key`
- **Description:** Defined in `backend/migrations/001_baseline.sql`. Enforces at most one `is_primary=true` category per node via `node_categories_primary_key`.
- **Implementation & Invariants:** Drives L0 knowledge map grouping and Project Digest category counts.
- **Incoming:** <- [writes_to] Knowledge Graph Node CRUD; <- [reads_from] Knowledge Graph Weighted Search Engine

## Table: edges (Hybrid Directed & Labeled)
- **Category:** Data Model
- **Brief:** Hybrid undirected and directed labeled graph edges with partial unique indexes edges_undirected_uniq and edges_directed_uniq and no self-loops.
- **Files:** `backend/migrations/001_baseline.sql`, `backend/migrations/006_directed_labeled_edges.sql` | **Symbols:** `edges`, `edges_undirected_uniq`, `edges_directed_uniq`
- **Description:** Defined in `001_baseline.sql` and upgraded in `006_directed_labeled_edges.sql` with `is_directed BOOLEAN` and `relation_type VARCHAR(64)`. Partial unique index `edges_undirected_uniq` deduplicates `(repository_id, least(node_a_id,node_b_id), greatest(node_a_id,node_b_id), lower(btrim(relation_type))) WHERE NOT is_directed`, while `edges_directed_uniq` deduplicates `(repository_id, node_a_id, node_b_id, lower(btrim(relation_type))) WHERE is_directed`.
- **Implementation & Invariants:** Allows distinct directed relation types (`calls`, `depends_on`, `reads_from`, `writes_to`) between the same pair of nodes while forbidding duplicates and self-loops.
- **Incoming:** <- [writes_to] Knowledge Graph Hybrid Directed Edges; <- [reads_from] Knowledge Graph Traversal & Impact Engine; <- [writes_to] Graph Import & Blueprint Merge Service; <- [reads_from] Frontend Interactive Graph Engine

## Table: node_revisions
- **Category:** Data Model
- **Brief:** Immutable before/after JSONB snapshots of every auto-applied MCP or REST node/delta mutation enabling 1-click undo auditability.
- **Files:** `backend/migrations/004_merge_revisions_search_telemetry.sql` | **Symbols:** `node_revisions`
- **Description:** Defined in `backend/migrations/004_merge_revisions_search_telemetry.sql`. Stores `repository_id`, `node_id`, `actor_id`, `authorization_id`, `source`, `operation`, `before_snapshot`, `after_snapshot`, and `reverted_at`.
- **Implementation & Invariants:** Written automatically by `_dispatch_mutation` and `sync_project_delta` when `approval_mode='auto'`.
- **Incoming:** <- [writes_to] Knowledge Graph Project Digest & Delta Sync

## Table: mcp_authorizations
- **Category:** Data Model
- **Brief:** External Key X MCP credentials with hashed token, nullable repository_id (account-level auto-bind), scopes array, approval_mode, and expiry/revocation.
- **Files:** `backend/migrations/001_baseline.sql`, `backend/migrations/005_project_graph_code_anchors.sql` | **Symbols:** `mcp_authorizations`
- **Description:** Defined in `001_baseline.sql` and updated in `005_project_graph_code_anchors.sql` to make `repository_id` nullable so an account-level Key X binds automatically on first `ingest_project_blueprint` or `create_or_update_repository`.
- **Implementation & Invariants:** Queried on every authenticated `/mcp` request by `mcp_access/service.py:resolve_mcp_context`.
- **Incoming:** <- [writes_to] MCP Access & Key X Authorization Service

## Table: change_proposals
- **Category:** Data Model
- **Brief:** Pending/approved/rejected BR-17 graph change proposals created by AI chat or MCP review-mode mutations.
- **Files:** `backend/migrations/001_baseline.sql` | **Symbols:** `change_proposals`
- **Description:** Defined in `backend/migrations/001_baseline.sql`. Stores structured mutation `payload` (`create_node`, `update_node`, `delete_node`, `create_edge`, `remove_edge`, `batch_merge_graph`), `status`, `source`, and `expires_at` (`PROPOSAL_TTL_MINUTES=30`).
- **Implementation & Invariants:** Reviewed and approved/rejected by repository owners in the web UI or REST API.
- **Incoming:** <- [writes_to] AI Assistant & Proposal Workflow Service

## Table: ai_conversations, ai_messages & ai_daily_usage
- **Category:** Data Model
- **Brief:** In-app AI chat history and per-user daily token/request usage counters.
- **Files:** `backend/migrations/001_baseline.sql`, `backend/migrations/003_ai_agent_sessions_usage.sql` | **Symbols:** `ai_conversations`, `ai_messages`, `ai_daily_usage`
- **Description:** Defined in `001_baseline.sql` and `003_ai_agent_sessions_usage.sql`. Tracks conversation threads, messages with tool citations, and daily quota usage.
- **Implementation & Invariants:** Managed by `modules/ai/service.py`.
- **Incoming:** <- [writes_to] AI Assistant & Proposal Workflow Service

## Table: repository_votes, app_reviews & user_view_preferences
- **Category:** Data Model
- **Brief:** Upvote-only public repository votes (Migration 002), user app reviews, and saved graph layout preferences.
- **Files:** `backend/migrations/001_baseline.sql`, `backend/migrations/002_upvote_only.sql` | **Symbols:** `repository_votes`, `app_reviews`, `user_view_preferences`
- **Description:** Defined in `001_baseline.sql` and refined in `002_upvote_only.sql` to enforce upvote-only repository voting.
- **Implementation & Invariants:** Managed by `modules/community/service.py`.
- **Incoming:** <- [reads_from] Repository Lifecycle & Quota Service; <- [writes_to] Community Voting, Reviews & Preferences

## Table: audit_logs, import_jobs & reports
- **Category:** Data Model
- **Brief:** Sanitized security/MCP audit trail, bulk import job records, and community abuse reports.
- **Files:** `backend/migrations/001_baseline.sql` | **Symbols:** `audit_logs`, `import_jobs`, `reports`
- **Description:** Defined in `backend/migrations/001_baseline.sql`. `audit_logs` records actor, action, source (`rest`/`mcp`), result, request_id, and redacted metadata.
- **Implementation & Invariants:** Written via `core/audit.py:write_audit` and queried by `modules/administration/service.py`.
- **Incoming:** <- [writes_to] Audit Trail Sanitizer; <- [writes_to] Tabular CSV & XLSX Importer; <- [writes_to] Community Voting, Reviews & Preferences; <- [reads_from] Admin Governance & Analytics Service

## Table: admin_statistics, analytics_hourly_rollups & infra_metrics_samples
- **Category:** Data Model
- **Brief:** Platform-wide counters, hourly search/usage rollups, and periodic VPS container/Postgres resource samples.
- **Files:** `backend/migrations/001_baseline.sql`, `backend/migrations/004_merge_revisions_search_telemetry.sql` | **Symbols:** `admin_statistics`, `analytics_hourly_rollups`, `infra_metrics_samples`
- **Description:** Defined in `001_baseline.sql` and `004_merge_revisions_search_telemetry.sql` to support admin dashboards and VPS capacity alerts without heavy APM infrastructure.
- **Implementation & Invariants:** Populated by `modules/administration/monitoring.py` and queried by `modules/administration/service.py`.
- **Incoming:** <- [reads_from] Admin Governance & Analytics Service; <- [writes_to] Infrastructure & Container Monitoring
