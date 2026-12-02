# Knowledge Graph Engine, Search, Impact, Delta Sync & Import/Export

## Repository Lifecycle & Quota Service
- **Category:** Module
- **Brief:** Repository CRUD, visibility access guards (get_repo_for_read/write), Server vs Local quota enforcement, and view/vote decoration.
- **Files:** `backend/src/knn/modules/repositories/service.py` | **Symbols:** `create_repo`, `get_repo_for_read`, `get_repo_for_write`, `_effective_repo_quota`, `list_my_repos`, `list_public_repos`
- **Description:** Implements `create_repo`, `update_repo`, `delete_repo`, `get_repo_for_read`, `get_repo_for_write`, `list_my_repos`, `list_public_repos`, and `_effective_repo_quota` in `backend/src/knn/modules/repositories/service.py`.
- **Implementation & Invariants:** Calls `cache.invalidate_repo` on repository mutations and enforces optimistic concurrency via `_check_version`.
- **Outgoing:** -> [depends_on] Core Settings & Secret Loader; -> [calls] Text Normalization & UUID Guard; -> [calls] Redis Cache & Repo Invalidation; -> [writes_to] Table: repositories; -> [reads_from] Table: repository_votes, app_reviews & user_view_preferences
- **Incoming:** <- [calls] Knowledge Graph Node CRUD; <- [calls] Knowledge Graph Hybrid Directed Edges; <- [calls] Knowledge Graph Weighted Search Engine; <- [calls] Knowledge Graph Traversal & Impact Engine; <- [calls] Graph Import & Blueprint Merge Service; <- [calls] AI Assistant & Proposal Workflow Service; <- [calls] MCP Access & Key X Authorization Service; <- [calls] Community Voting, Reviews & Preferences; <- [calls] Admin Governance & Analytics Service; <- [calls] Seed Data & Community Bootstrapper; <- [calls] HTTP API v1 Router & Body Guardrails

## Knowledge Graph Node CRUD
- **Category:** Module
- **Brief:** Transactional node creation, optimistic-locked updates, section patching, deletion with neighbor reconnection, and full graph snapshot loading.
- **Files:** `backend/src/knn/modules/knowledge_graph/service.py` | **Symbols:** `create_node`, `update_node`, `delete_node`, `patch_node_section`, `get_node`, `get_snapshot`
- **Description:** Implements `create_node`, `update_node`, `delete_node`, `patch_node_section`, `get_node`, and `get_snapshot` in `backend/src/knn/modules/knowledge_graph/service.py`. Enforces node quotas (`<= 500` in Server Mode), bumps repository version, and invalidates Redis cache via `cache.invalidate_repo`.
- **Implementation & Invariants:** Processes inline `[[Node]]` references on create/update and caches snapshots in Redis.
- **Outgoing:** -> [calls] Repository Lifecycle & Quota Service; -> [calls] Text Normalization & UUID Guard; -> [calls] Redis Cache & Repo Invalidation; -> [calls] Knowledge Graph Hybrid Directed Edges; -> [writes_to] Table: nodes & node_aliases; -> [writes_to] Table: node_sections; -> [writes_to] Table: categories & node_categories; -> [writes_to] Table: repositories
- **Incoming:** <- [calls] Knowledge Graph Project Digest & Delta Sync; <- [calls] Graph Import & Blueprint Merge Service; <- [calls] AI Assistant & Proposal Workflow Service; <- [calls] HTTP API v1 Router & Body Guardrails; <- [calls] MCP Discovery & Retrieval Tools; <- [calls] MCP Mutation & Project Sync Tools

## Knowledge Graph Node Resolution & Auto-Link
- **Category:** Module
- **Brief:** Resolves UUIDs, exact normalized names, or unique aliases to nodes, matches code anchors (files/symbols), and scans descriptions for auto-linking.
- **Files:** `backend/src/knn/modules/knowledge_graph/service.py` | **Symbols:** `resolve_node_ref`, `auto_link_node`, `lookup_nodes_by_code_anchor`
- **Description:** Implements `resolve_node_ref`, `auto_link_node`, and `lookup_nodes_by_code_anchor` in `backend/src/knn/modules/knowledge_graph/service.py`. `resolve_node_ref` raises 409 conflict on ambiguous aliases and 404 when missing.
- **Implementation & Invariants:** Called directly by `interfaces/mcp/server.py`, `modules/ai/service.py`, and internal graph operations (`create_edge`, `find_shortest_path`, `analyze_change_impact`, `sync_project_delta`).
- **Outgoing:** -> [calls] Text Normalization & UUID Guard; -> [reads_from] Table: nodes & node_aliases; -> [calls] Knowledge Graph Hybrid Directed Edges
- **Incoming:** <- [calls] Knowledge Graph Hybrid Directed Edges; <- [calls] Knowledge Graph Traversal & Impact Engine; <- [calls] Knowledge Graph Project Digest & Delta Sync; <- [calls] AI Assistant & Proposal Workflow Service; <- [calls] MCP Discovery & Retrieval Tools; <- [calls] MCP Impact & Path Tools; <- [calls] MCP Mutation & Project Sync Tools

## Knowledge Graph Hybrid Directed Edges
- **Category:** Module
- **Brief:** Creates, updates, flips, and deletes undirected or directed labeled edges honoring Migration 006 partial unique indexes.
- **Files:** `backend/src/knn/modules/knowledge_graph/service.py` | **Symbols:** `upsert_edge`, `create_edge`, `update_edge`, `delete_edge`, `unlink_edges`, `normalize_relation_type`
- **Description:** Implements `upsert_edge`, `create_edge`, `update_edge`, `delete_edge`, `unlink_edges`, and `normalize_relation_type` in `backend/src/knn/modules/knowledge_graph/service.py`. Canonicalizes undirected pairs (`least`/`greatest`) and preserves direction (`node_a_id -> node_b_id`) for directed edges with 1..64 char `relation_type`.
- **Implementation & Invariants:** Directly called by `modules/import_export/service.py` and `interfaces/mcp/server.py` (`_tool_manage_edges`, `_tool_sync_project_delta`).
- **Outgoing:** -> [calls] Repository Lifecycle & Quota Service; -> [calls] Knowledge Graph Node Resolution & Auto-Link; -> [calls] Redis Cache & Repo Invalidation; -> [writes_to] Table: edges (Hybrid Directed & Labeled); -> [enforces] Rule: Migration 006 Directed vs Undirected Edge Uniqueness
- **Incoming:** <- [calls] Knowledge Graph Node CRUD; <- [calls] Knowledge Graph Node Resolution & Auto-Link; <- [calls] Knowledge Graph Project Digest & Delta Sync; <- [calls] Graph Import & Blueprint Merge Service; <- [calls] HTTP API v1 Router & Body Guardrails; <- [calls] MCP Mutation & Project Sync Tools

## Knowledge Graph Weighted Search Engine
- **Category:** Module
- **Brief:** PostgreSQL weighted full-text + pg_trgm trigram search across node names, aliases, briefs, descriptions, sections, and code anchors (files, symbols, endpoints) with LIKE fallback.
- **Files:** `backend/src/knn/modules/knowledge_graph/service.py` | **Symbols:** `search_nodes`, `_search_nodes_like_fallback`, `_build_snippet`
- **Description:** Implements `search_nodes`, `_search_nodes_like_fallback`, and `_build_snippet` in `backend/src/knn/modules/knowledge_graph/service.py`. Ranks matches using PostgreSQL `ts_rank_cd` + `similarity()` + exact/prefix bonuses across names, aliases, briefs, descriptions, `node_sections`, and JSONB `metadata` code anchors (`files`, `symbols`, `endpoints`) — requiring zero vector DBs.
- **Implementation & Invariants:** Designed to stay fast and low-RAM on a 2 vCPU / 4 GB RAM VPS at <= 500 nodes per repository.
- **Outgoing:** -> [calls] Repository Lifecycle & Quota Service; -> [calls] Text Normalization & UUID Guard; -> [reads_from] Table: nodes & node_aliases; -> [reads_from] Table: node_sections; -> [reads_from] Table: categories & node_categories
- **Incoming:** <- [calls] AI Assistant & Proposal Workflow Service; <- [calls] HTTP API v1 Router & Body Guardrails; <- [calls] MCP Discovery & Retrieval Tools

## Knowledge Graph Traversal & Impact Engine
- **Category:** Module
- **Brief:** Directional 1-2 hop recursive CTE impact analysis (upstream callers vs downstream dependencies) and bounded BFS shortest-path queries.
- **Files:** `backend/src/knn/modules/knowledge_graph/service.py` | **Symbols:** `get_neighbors`, `find_shortest_path`, `traverse_impact_graph`, `analyze_change_impact`
- **Description:** Implements `get_neighbors`, `find_shortest_path`, `traverse_impact_graph`, and `analyze_change_impact` in `backend/src/knn/modules/knowledge_graph/service.py`. Resolves seed nodes from target names, file paths, or symbol names and walks directed edges strictly without zig-zagging (`upstream` vs `downstream`).
- **Implementation & Invariants:** Powers one-shot 2-hop blast-radius discovery in MCP `analyze_change_impact` and REST impact endpoints.
- **Outgoing:** -> [calls] Repository Lifecycle & Quota Service; -> [calls] Knowledge Graph Node Resolution & Auto-Link; -> [reads_from] Table: nodes & node_aliases; -> [reads_from] Table: edges (Hybrid Directed & Labeled)
- **Incoming:** <- [calls] HTTP API v1 Router & Body Guardrails; <- [calls] MCP Impact & Path Tools; <- [calls] Workflow: Pre-Edit Impact Analysis

## Knowledge Graph Project Digest & Delta Sync
- **Category:** Module
- **Brief:** Compact repository digest generation, incremental delta synchronization with file_hashes/commit_sha drift metadata, and node_revisions 1-click undo audit history.
- **Files:** `backend/src/knn/modules/knowledge_graph/service.py` | **Symbols:** `get_project_digest`, `sync_project_delta`, `record_revision`, `list_revisions`, `normalize_node_metadata`
- **Description:** Implements `get_project_digest`, `sync_project_delta`, `record_revision`, `list_revisions`, and `normalize_node_metadata` in `backend/src/knn/modules/knowledge_graph/service.py`. Validates code-anchor metadata keys (`node_type`, `files`, `symbols`, `endpoints`, `commit_sha`, `file_hashes`, `last_synced_at`) and records before/after snapshots for rollback.
- **Implementation & Invariants:** Calls `cache.invalidate_repo` after applying delta nodes, sections, and edges.
- **Outgoing:** -> [calls] Knowledge Graph Node CRUD; -> [calls] Knowledge Graph Node Resolution & Auto-Link; -> [calls] Knowledge Graph Hybrid Directed Edges; -> [calls] Redis Cache & Repo Invalidation; -> [writes_to] Table: node_revisions; -> [writes_to] Table: repositories
- **Incoming:** <- [calls] HTTP API v1 Router & Body Guardrails; <- [calls] MCP Discovery & Retrieval Tools; <- [calls] MCP Mutation & Project Sync Tools; <- [calls] Workflow: Post-Task Delta Sync & Drift Detection

## Graph Import & Blueprint Merge Service
- **Category:** Module
- **Brief:** JSON v1.0 export/import, bulk graph merging (fail/skip/merge_append/overwrite), and Project P blueprint ingestion with auto-repo creation.
- **Files:** `backend/src/knn/modules/import_export/service.py` | **Symbols:** `export_repository_json`, `import_repository_json`, `merge_graph_batch`, `ingest_project_blueprint`
- **Description:** Implements `export_repository_json`, `import_repository_json`, `merge_graph_batch`, and `ingest_project_blueprint` in `backend/src/knn/modules/import_export/service.py`. Supports `dry_run` preview, directed edge normalization, auto-binding unbound Key X authorizations, and `cache.invalidate_repo`.
- **Implementation & Invariants:** Respects `KNN_MAX_IMPORT_BODY_BYTES` (10 MB) and node quotas (`<= 500` in Server Mode).
- **Outgoing:** -> [calls] Repository Lifecycle & Quota Service; -> [calls] Knowledge Graph Node CRUD; -> [calls] Knowledge Graph Hybrid Directed Edges; -> [calls] MCP Access & Key X Authorization Service; -> [calls] Redis Cache & Repo Invalidation; -> [calls] Audit Trail Sanitizer; -> [writes_to] Table: nodes & node_aliases; -> [writes_to] Table: edges (Hybrid Directed & Labeled)
- **Incoming:** <- [calls] Tabular CSV & XLSX Importer; <- [calls] Seed Data & Community Bootstrapper; <- [calls] HTTP API v1 Router & Body Guardrails; <- [calls] MCP Mutation & Project Sync Tools; <- [calls] Workflow: Project P Ingest & Blueprint Bootstrap

## Tabular CSV & XLSX Importer
- **Category:** Module
- **Brief:** Delimiter-sniffed CSV and zip-bomb-guarded multi-sheet XLSX graph importers writing import_jobs records.
- **Files:** `backend/src/knn/modules/import_export/service.py` | **Symbols:** `import_repository_csv`, `import_repository_xlsx`, `_detect_csv_delimiter`, `_validate_xlsx_zip_guard`, `_parse_multisheet_xlsx`
- **Description:** Implements `import_repository_csv`, `import_repository_xlsx`, `_detect_csv_delimiter`, `_validate_xlsx_zip_guard`, and `_parse_multisheet_xlsx` in `backend/src/knn/modules/import_export/service.py`.
- **Implementation & Invariants:** Guards against oversized/malicious ZIP entries before parsing workbook sheets into graph batches.
- **Outgoing:** -> [calls] Graph Import & Blueprint Merge Service; -> [writes_to] Table: audit_logs, import_jobs & reports
- **Incoming:** <- [calls] HTTP API v1 Router & Body Guardrails
