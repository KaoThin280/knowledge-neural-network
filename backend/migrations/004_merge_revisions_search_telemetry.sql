-- Phase 1-3 foundation: fuzzy/unaccent search, repository view/clone counters,
-- MCP/AI approval modes, node revision history, hourly analytics rollups, and infra telemetry.

CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS unaccent;

-- Immutable wrapper around unaccent() so it can be used in GIN trigram and FTS expression indexes.
CREATE OR REPLACE FUNCTION knn_unaccent(text)
RETURNS text
LANGUAGE sql
IMMUTABLE
PARALLEL SAFE
STRICT
AS $$
    SELECT public.unaccent('public.unaccent', $1);
$$;

-- GIN trigram & full-text search indexes for nodes and node_aliases.
CREATE INDEX IF NOT EXISTS nodes_name_trgm_idx
    ON nodes USING gin (lower(knn_unaccent(name)) gin_trgm_ops);
CREATE INDEX IF NOT EXISTS nodes_brief_trgm_idx
    ON nodes USING gin (lower(knn_unaccent(coalesce(brief, ''))) gin_trgm_ops);
CREATE INDEX IF NOT EXISTS nodes_description_trgm_idx
    ON nodes USING gin (lower(knn_unaccent(description)) gin_trgm_ops);
CREATE INDEX IF NOT EXISTS nodes_fts_idx
    ON nodes USING gin (
        to_tsvector(
            'simple',
            knn_unaccent(coalesce(name, '') || ' ' || coalesce(brief, '') || ' ' || coalesce(description, ''))
        )
    );

CREATE INDEX IF NOT EXISTS node_aliases_alias_trgm_idx
    ON node_aliases USING gin (lower(knn_unaccent(alias)) gin_trgm_ops);
CREATE INDEX IF NOT EXISTS node_aliases_normalized_alias_trgm_idx
    ON node_aliases USING gin (lower(knn_unaccent(normalized_alias)) gin_trgm_ops);
CREATE INDEX IF NOT EXISTS node_aliases_fts_idx
    ON node_aliases USING gin (
        to_tsvector(
            'simple',
            knn_unaccent(alias || ' ' || normalized_alias)
        )
    );

-- Repository engagement counters.
ALTER TABLE repositories
    ADD COLUMN IF NOT EXISTS view_count bigint NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS clone_count bigint NOT NULL DEFAULT 0;

-- Approval modes for MCP authorizations (keeping repository_id NOT NULL: 1 token = 1 repo) and AI conversations.
ALTER TABLE mcp_authorizations
    ADD COLUMN IF NOT EXISTS approval_mode text NOT NULL DEFAULT 'review'
    CHECK (approval_mode IN ('review', 'auto'));

ALTER TABLE ai_conversations
    ADD COLUMN IF NOT EXISTS approval_mode text NOT NULL DEFAULT 'review'
    CHECK (approval_mode IN ('review', 'auto'));

-- Revision history for node mutations (supports review/auto-apply auditing and revert).
CREATE TABLE IF NOT EXISTS node_revisions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    repository_id uuid NOT NULL REFERENCES repositories ON DELETE CASCADE,
    node_id uuid,
    actor_id uuid REFERENCES users ON DELETE SET NULL,
    authorization_id uuid REFERENCES mcp_authorizations ON DELETE SET NULL,
    source text NOT NULL,
    operation text NOT NULL,
    before_snapshot jsonb,
    after_snapshot jsonb,
    reverted_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS node_revisions_repo_created_idx
    ON node_revisions (repository_id, created_at DESC);

-- Hourly aggregated product & API analytics rollups.
CREATE TABLE IF NOT EXISTS analytics_hourly_rollups (
    bucket_hour timestamptz PRIMARY KEY,
    active_users integer NOT NULL DEFAULT 0,
    active_guests integer NOT NULL DEFAULT 0,
    new_users integer NOT NULL DEFAULT 0,
    verified_users integer NOT NULL DEFAULT 0,
    total_requests bigint NOT NULL DEFAULT 0,
    error_4xx bigint NOT NULL DEFAULT 0,
    error_5xx bigint NOT NULL DEFAULT 0,
    ai_questions integer NOT NULL DEFAULT 0,
    ai_tokens bigint NOT NULL DEFAULT 0,
    mcp_calls integer NOT NULL DEFAULT 0,
    repo_views bigint NOT NULL DEFAULT 0,
    updated_at timestamptz NOT NULL DEFAULT now()
);

-- Periodic infrastructure telemetry samples.
CREATE TABLE IF NOT EXISTS infra_metrics_samples (
    sampled_at timestamptz PRIMARY KEY DEFAULT now(),
    cpu_pct real,
    api_cpu_pct real,
    ram_pct real,
    api_ram_mb real,
    disk_pct real,
    net_in_kbps real,
    net_out_kbps real,
    db_pool_size integer,
    db_pool_available integer,
    db_pool_waiting integer,
    db_active_conns integer,
    db_cache_hit_pct real,
    db_size_mb real,
    redis_used_mb real,
    redis_evicted_keys bigint,
    redis_hit_pct real,
    rps real,
    p95_latency_ms real,
    error_5xx_pct real
);

-- Grant table and function privileges to the runtime application role when migrations run standalone.
DO $$
BEGIN
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'knn_app') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE
            node_revisions,
            analytics_hourly_rollups,
            infra_metrics_samples
        TO knn_app;
        GRANT EXECUTE ON FUNCTION knn_unaccent(text) TO knn_app;
    END IF;
END
$$;
