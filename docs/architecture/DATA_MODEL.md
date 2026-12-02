# PostgreSQL Data Model

The physical schema is defined by idempotent SQL migrations under [`backend/migrations/`](../../backend/migrations/README.md):

- [`001_baseline.sql`](../../backend/migrations/001_baseline.sql): Core identity, repositories, knowledge graph (`nodes`, `node_aliases`, `node_sections`, `categories`, `node_categories`, `edges`), community, AI, MCP authorizations, `change_proposals`, `audit_logs`, `import_jobs`, `reports`, and `admin_statistics`.
- [`002_upvote_only.sql`](../../backend/migrations/002_upvote_only.sql): One-way upvote-only repository endorsements.
- [`003_ai_agent_sessions_usage.sql`](../../backend/migrations/003_ai_agent_sessions_usage.sql): Multi-session AI conversations, per-message token/credit accounting (`numeric(18,8)`), and daily per-model quota tracking (`ai_daily_usage`).
- [`004_merge_revisions_search_telemetry.sql`](../../backend/migrations/004_merge_revisions_search_telemetry.sql): `pg_trgm` + `unaccent` (`knn_unaccent`) GIN indexes, FTS indexes, `view_count`/`clone_count`, flexible `approval_mode` (`review` / `auto`), `node_revisions`, `analytics_hourly_rollups`, and `infra_metrics_samples`.
- [`005_project_graph_code_anchors.sql`](../../backend/migrations/005_project_graph_code_anchors.sql): Account-level Key X (`mcp_authorizations.repository_id` nullable) and GIN `jsonb_path_ops` code-anchor metadata on `repositories` and `nodes`.
- [`006_directed_labeled_edges.sql`](../../backend/migrations/006_directed_labeled_edges.sql): **Hybrid Directed & Labeled Edges** (`is_directed`, `relation_type`), replacing legacy undirected-only uniqueness with two partial unique indexes (`edges_undirected_uniq` and `edges_directed_uniq`) plus directional lookup indexes for `WITH RECURSIVE` impact traversal.

## Module Data Ownership

| Module | Owned Tables & Responsibilities |
| --- | --- |
| `identity` | `users`, `user_profiles`, `auth_sessions`, `email_otps` (hashed tokens/OTPs) |
| `repositories` | `repositories` (owner, visibility, `is_sample`, `home_node_id`, `view_count`, `clone_count`, `metadata`) |
| `knowledge_graph` | `nodes`, `node_aliases`, `node_sections`, `categories`, `node_categories`, `edges`, `node_revisions` |
| `community` | `repository_votes`, `app_reviews`, `user_view_preferences` |
| `ai`, `mcp_access` | `ai_conversations`, `ai_messages`, `ai_daily_usage`, `mcp_authorizations`, `change_proposals` |
| `import_export` | `import_jobs` |
| `administration` | `reports`, `audit_logs`, `admin_statistics`, `analytics_hourly_rollups`, `infra_metrics_samples` |

## Integrity Boundaries & Hybrid Edge Semantics

- **Repository Isolation:** Composite foreign keys `(repository_id, node_a_id)`, `(repository_id, node_b_id)`, `(repository_id, category_id)`, and `(id, home_node_id)` guarantee edges, categories, and home pointers never cross repository boundaries.
- **Hybrid Edges (`Migration 006`):**
  - `node_a_id <> node_b_id` forbids self-loops; `relation_type` is trimmed and constrained to `1–64` characters (default `'related'`).
  - **Undirected (`is_directed = false`):** `edges_undirected_uniq` enforces uniqueness on `(repository_id, LEAST(node_a_id, node_b_id), GREATEST(node_a_id, node_b_id), lower(btrim(relation_type)))` so `A — B` and `B — A` deduplicate cleanly.
  - **Directed (`is_directed = true`):** `edges_directed_uniq` enforces uniqueness on `(repository_id, node_a_id, node_b_id, lower(btrim(relation_type)))` so `A -> B` and `B -> A` (or distinct relation labels) can coexist.
  - **Directional Impact Traversal:** `traverse_impact_graph` executes PostgreSQL `WITH RECURSIVE` queries supporting `upstream` (callers/dependents), `downstream` (dependencies), and `both`.
- **Transactional Quotas:** Repository creation locks the user row (`FOR UPDATE`); node creation and bulk merges lock the repository row. Quotas (`KNN_USER_REPO_QUOTA`, `KNN_NODE_QUOTA`) are configurable via environment variables (Server Mode) or `knn.local.toml` (`0` = unlimited in Local Mode).
