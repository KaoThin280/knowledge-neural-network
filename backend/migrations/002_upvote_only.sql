-- Switch community voting to upvote-only: each repository stores and aggregates only upvotes.

DELETE FROM repository_votes WHERE value <> 1;

ALTER TABLE repository_votes
    DROP CONSTRAINT IF EXISTS repository_votes_value_check,
    ALTER COLUMN value SET DEFAULT 1,
    ADD CONSTRAINT repository_votes_value_check CHECK (value = 1);

ALTER TABLE admin_statistics
    DROP COLUMN IF EXISTS downvote_count;

CREATE OR REPLACE FUNCTION refresh_admin_statistics() RETURNS void
LANGUAGE sql
AS $$
    INSERT INTO admin_statistics (
        bucket_date, sampled_at, user_count, repository_count, public_repository_count,
        sample_repository_count, node_count, edge_count, upvote_count,
        failed_import_count, open_report_count
    )
    SELECT (statement_timestamp() AT TIME ZONE 'UTC')::date, statement_timestamp(),
           (SELECT count(*) FROM users),
           repos.total, repos.public_count, repos.sample_count,
           (SELECT count(*) FROM nodes), (SELECT count(*) FROM edges),
           (SELECT count(*) FROM repository_votes WHERE value = 1),
           (SELECT count(*) FROM import_jobs WHERE status = 'failed'),
           (SELECT count(*) FROM reports WHERE status = 'open')
    FROM (
        SELECT count(*) AS total, count(*) FILTER (WHERE visibility = 'public') AS public_count,
               count(*) FILTER (WHERE is_sample) AS sample_count FROM repositories
    ) AS repos
    ON CONFLICT (bucket_date) DO UPDATE
    SET sampled_at = excluded.sampled_at,
        user_count = excluded.user_count,
        repository_count = excluded.repository_count,
        public_repository_count = excluded.public_repository_count,
        sample_repository_count = excluded.sample_repository_count,
        node_count = excluded.node_count,
        edge_count = excluded.edge_count,
        upvote_count = excluded.upvote_count,
        failed_import_count = excluded.failed_import_count,
        open_report_count = excluded.open_report_count
    WHERE admin_statistics.sampled_at <= excluded.sampled_at;
$$;
