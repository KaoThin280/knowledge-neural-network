-- Migration 006: Hybrid Directed & Labeled Edges
-- Adds optional edge directionality (is_directed) and semantic relation labels (relation_type).
-- Keeps node_a_id (source / endpoint A) and node_b_id (target / endpoint B).

ALTER TABLE edges
    ADD COLUMN IF NOT EXISTS is_directed boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS relation_type text NOT NULL DEFAULT 'related';

-- Drop legacy undirected-only ordering check and pair uniqueness constraint.
ALTER TABLE edges DROP CONSTRAINT IF EXISTS edges_check;
ALTER TABLE edges DROP CONSTRAINT IF EXISTS edges_repository_id_node_a_id_node_b_id_key;

-- Idempotently add self-loop guard and relation_type length check.
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'edges_no_self_loop_chk'
          AND conrelid = 'edges'::regclass
    ) THEN
        ALTER TABLE edges
            ADD CONSTRAINT edges_no_self_loop_chk CHECK (node_a_id <> node_b_id);
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'edges_relation_type_len_chk'
          AND conrelid = 'edges'::regclass
    ) THEN
        ALTER TABLE edges
            ADD CONSTRAINT edges_relation_type_len_chk
            CHECK (char_length(btrim(relation_type)) BETWEEN 1 AND 64);
    END IF;
END
$$;

-- Partial unique indexes:
-- 1) Undirected edges deduplicate regardless of endpoint order, case-insensitively on relation_type.
CREATE UNIQUE INDEX IF NOT EXISTS edges_undirected_uniq
    ON edges (
        repository_id,
        least(node_a_id, node_b_id),
        greatest(node_a_id, node_b_id),
        lower(btrim(relation_type))
    )
    WHERE NOT is_directed;

-- 2) Directed edges allow A->B and B->A simultaneously, deduplicating exact (source, target, relation_type).
CREATE UNIQUE INDEX IF NOT EXISTS edges_directed_uniq
    ON edges (
        repository_id,
        node_a_id,
        node_b_id,
        lower(btrim(relation_type))
    )
    WHERE is_directed;

-- Indexes for fast upstream/downstream traversal.
CREATE INDEX IF NOT EXISTS edges_source_dir_idx
    ON edges (repository_id, node_a_id, is_directed);

CREATE INDEX IF NOT EXISTS edges_target_dir_idx
    ON edges (repository_id, node_b_id, is_directed);

-- Grant table privileges to the runtime application role when migrations run standalone.
DO $$
BEGIN
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'knn_app') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE edges TO knn_app;
    END IF;
END
$$;
