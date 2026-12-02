# PostgreSQL Migrations & Verification Runbook

All migrations in `backend/migrations/` are **idempotent** and applied in numeric order:

1. `001_baseline.sql` — Core tables, constraints, and `refresh_admin_statistics()`.
2. `002_upvote_only.sql` — Upvote-only repository endorsements.
3. `003_ai_agent_sessions_usage.sql` — AI conversations, messages, token/credit accounting, and `ai_daily_usage`.
4. `004_merge_revisions_search_telemetry.sql` — `pg_trgm`/`unaccent` (`knn_unaccent`) GIN indexes, FTS, `node_revisions`, `approval_mode`, and telemetry rollups.
5. `005_project_graph_code_anchors.sql` — Account-level Key X (`mcp_authorizations.repository_id` nullable) and GIN `jsonb_path_ops` code anchors.
6. `006_directed_labeled_edges.sql` — Hybrid Directed & Labeled Edges (`is_directed`, `relation_type`, partial unique indexes `edges_undirected_uniq` & `edges_directed_uniq`, and directional indexes).

## Local / VPS Setup

Create git-ignored password files before starting PostgreSQL:
- `infra/.db-password` (superuser `postgres` password)
- `infra/.app-db-password` (least-privilege runtime role `knn_app` password)

Start the PostgreSQL container:
```bash
docker compose -f infra/compose.yaml up -d
```

## Applying a Specific Migration

```bash
# Linux / macOS (Bash)
docker exec -i knn-local-db-1 psql -U postgres -d knn < backend/migrations/006_directed_labeled_edges.sql

# Windows (PowerShell)
Get-Content backend\migrations\006_directed_labeled_edges.sql -Raw | docker exec -i knn-local-db-1 psql -U postgres -d knn
```

## Running Idempotent Database Integration Tests

The test script creates a disposable database, applies migrations `001`–`006` twice to verify idempotency, runs all SQL constraint assertions in [`backend/tests/integration/database.sql`](../tests/integration/database.sql), and drops the temporary database:

```bash
docker compose -f infra/compose.yaml exec -T db sh /knn/tests/test-db.sh
```
