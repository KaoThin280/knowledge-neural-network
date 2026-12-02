-- Migration 005: Project P Knowledge Graph Code Anchors & Account-Level Key X
ALTER TABLE mcp_authorizations ALTER COLUMN repository_id DROP NOT NULL;

ALTER TABLE repositories
    ADD COLUMN IF NOT EXISTS metadata jsonb NOT NULL DEFAULT '{}'::jsonb;

ALTER TABLE nodes
    ADD COLUMN IF NOT EXISTS metadata jsonb NOT NULL DEFAULT '{}'::jsonb;

CREATE INDEX IF NOT EXISTS nodes_metadata_gin_idx
    ON nodes USING gin (metadata jsonb_path_ops);
