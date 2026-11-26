CREATE TABLE users (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    email text NOT NULL,
    password_hash text NOT NULL,
    role text NOT NULL DEFAULT 'user',
    status text NOT NULL DEFAULT 'pending',
    email_verified_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX users_email_key ON users (lower(btrim(email)));

CREATE TABLE user_profiles (
    user_id uuid PRIMARY KEY REFERENCES users ON DELETE CASCADE,
    username text NOT NULL,
    gender text,
    bio text,
    gender_public boolean NOT NULL DEFAULT false
);
CREATE UNIQUE INDEX user_profiles_username_key ON user_profiles (lower(btrim(username)));

CREATE TABLE auth_sessions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    token_hash text NOT NULL UNIQUE,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    revoked_at timestamptz
);
CREATE INDEX auth_sessions_user_idx ON auth_sessions (user_id);

CREATE TABLE email_otps (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    purpose text NOT NULL,
    code_hash text NOT NULL,
    attempts integer NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    consumed_at timestamptz
);
CREATE INDEX email_otps_lookup_idx ON email_otps (user_id, purpose, created_at DESC);

CREATE TABLE repositories (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    name text NOT NULL,
    description text NOT NULL DEFAULT '',
    visibility text NOT NULL DEFAULT 'private',
    is_sample boolean NOT NULL DEFAULT false,
    home_node_id uuid,
    version bigint NOT NULL DEFAULT 1,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX repositories_owner_idx ON repositories (owner_id);
CREATE INDEX repositories_public_idx ON repositories (created_at DESC, id)
    WHERE visibility = 'public';

CREATE TABLE nodes (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    repository_id uuid NOT NULL REFERENCES repositories ON DELETE CASCADE,
    name text NOT NULL,
    normalized_name text NOT NULL,
    brief text,
    description text NOT NULL DEFAULT '',
    version bigint NOT NULL DEFAULT 1,
    created_by uuid REFERENCES users ON DELETE SET NULL,
    updated_by uuid REFERENCES users ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (repository_id, id),
    UNIQUE (repository_id, normalized_name)
);

-- Clear only the pointer when its node is deleted; the repository keeps its ID.
ALTER TABLE repositories ADD CONSTRAINT repositories_home_node_fk
    FOREIGN KEY (id, home_node_id) REFERENCES nodes (repository_id, id)
    ON DELETE SET NULL (home_node_id);

CREATE TABLE node_aliases (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    node_id uuid NOT NULL REFERENCES nodes ON DELETE CASCADE,
    alias text NOT NULL,
    normalized_alias text NOT NULL,
    UNIQUE (node_id, normalized_alias)
);
CREATE INDEX node_aliases_lookup_idx ON node_aliases (normalized_alias, node_id);

CREATE TABLE node_sections (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    node_id uuid NOT NULL REFERENCES nodes ON DELETE CASCADE,
    position integer NOT NULL,
    title text,
    content text NOT NULL DEFAULT '',
    UNIQUE (node_id, position) DEFERRABLE INITIALLY IMMEDIATE
);

CREATE TABLE categories (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    repository_id uuid NOT NULL REFERENCES repositories ON DELETE CASCADE,
    name text NOT NULL,
    normalized_name text NOT NULL,
    color text,
    UNIQUE (repository_id, id),
    UNIQUE (repository_id, normalized_name)
);

CREATE TABLE node_categories (
    repository_id uuid NOT NULL,
    node_id uuid NOT NULL,
    category_id uuid NOT NULL,
    is_primary boolean NOT NULL DEFAULT false,
    PRIMARY KEY (node_id, category_id),
    FOREIGN KEY (repository_id, node_id) REFERENCES nodes (repository_id, id) ON DELETE CASCADE,
    FOREIGN KEY (repository_id, category_id) REFERENCES categories (repository_id, id) ON DELETE CASCADE
);
CREATE UNIQUE INDEX node_categories_primary_key ON node_categories (node_id) WHERE is_primary;
CREATE INDEX node_categories_category_idx ON node_categories (category_id, node_id);

CREATE TABLE edges (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    repository_id uuid NOT NULL,
    node_a_id uuid NOT NULL,
    node_b_id uuid NOT NULL,
    source text NOT NULL DEFAULT 'manual',
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (node_a_id < node_b_id),
    UNIQUE (repository_id, node_a_id, node_b_id),
    FOREIGN KEY (repository_id, node_a_id) REFERENCES nodes (repository_id, id) ON DELETE CASCADE,
    FOREIGN KEY (repository_id, node_b_id) REFERENCES nodes (repository_id, id) ON DELETE CASCADE
);
CREATE INDEX edges_second_endpoint_idx ON edges (repository_id, node_b_id);

CREATE TABLE repository_votes (
    user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    repository_id uuid NOT NULL REFERENCES repositories ON DELETE CASCADE,
    value smallint NOT NULL CHECK (value IN (-1, 1)),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, repository_id)
);
CREATE INDEX repository_votes_repo_idx ON repository_votes (repository_id);

CREATE TABLE app_reviews (
    user_id uuid PRIMARY KEY REFERENCES users ON DELETE CASCADE,
    rating smallint NOT NULL CHECK (rating BETWEEN 1 AND 5),
    comment text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE user_view_preferences (
    user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    repository_id uuid NOT NULL REFERENCES repositories ON DELETE CASCADE,
    view_mode text NOT NULL DEFAULT '3d',
    float_settings jsonb NOT NULL DEFAULT '{}',
    layout_json jsonb NOT NULL DEFAULT '{}',
    PRIMARY KEY (user_id, repository_id)
);
CREATE INDEX user_view_preferences_repo_idx ON user_view_preferences (repository_id);

CREATE TABLE ai_conversations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    repository_id uuid NOT NULL REFERENCES repositories ON DELETE CASCADE,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ai_conversations_user_idx ON ai_conversations (user_id, created_at DESC);
CREATE INDEX ai_conversations_repo_idx ON ai_conversations (repository_id);

CREATE TABLE ai_messages (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id uuid NOT NULL REFERENCES ai_conversations ON DELETE CASCADE,
    role text NOT NULL,
    content text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ai_messages_conversation_idx ON ai_messages (conversation_id, created_at, id);

CREATE TABLE mcp_authorizations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    repository_id uuid NOT NULL REFERENCES repositories ON DELETE CASCADE,
    client_id text NOT NULL,
    scopes text[] NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    revoked_at timestamptz
);
CREATE INDEX mcp_authorizations_user_idx ON mcp_authorizations (user_id, client_id);
CREATE INDEX mcp_authorizations_repo_idx ON mcp_authorizations (repository_id);

CREATE TABLE change_proposals (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    repository_id uuid NOT NULL REFERENCES repositories ON DELETE CASCADE,
    actor_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    authorization_id uuid REFERENCES mcp_authorizations ON DELETE CASCADE,
    status text NOT NULL DEFAULT 'draft',
    payload jsonb NOT NULL,
    base_versions jsonb NOT NULL,
    approved_by uuid REFERENCES users ON DELETE SET NULL,
    approved_at timestamptz,
    expires_at timestamptz,
    applied_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX change_proposals_repo_idx ON change_proposals (repository_id, created_at DESC);

CREATE TABLE audit_logs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    actor_id uuid REFERENCES users ON DELETE SET NULL,
    action text NOT NULL,
    resource_type text NOT NULL,
    resource_id uuid,
    source text NOT NULL,
    result text NOT NULL,
    request_id text NOT NULL,
    metadata jsonb NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX audit_logs_request_idx ON audit_logs (request_id);
CREATE INDEX audit_logs_time_idx ON audit_logs (created_at);

CREATE TABLE import_jobs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    repository_id uuid NOT NULL REFERENCES repositories ON DELETE CASCADE,
    status text NOT NULL DEFAULT 'pending',
    error_summary text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX import_jobs_repository_idx ON import_jobs (repository_id, created_at DESC);

CREATE TABLE reports (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    reporter_id uuid REFERENCES users ON DELETE SET NULL,
    repository_id uuid NOT NULL REFERENCES repositories ON DELETE CASCADE,
    reason text NOT NULL,
    status text NOT NULL DEFAULT 'open',
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX reports_repository_idx ON reports (repository_id);

CREATE TABLE admin_statistics (
    bucket_date date PRIMARY KEY,
    sampled_at timestamptz NOT NULL,
    user_count bigint NOT NULL,
    repository_count bigint NOT NULL,
    public_repository_count bigint NOT NULL,
    sample_repository_count bigint NOT NULL,
    node_count bigint NOT NULL,
    edge_count bigint NOT NULL,
    upvote_count bigint NOT NULL,
    downvote_count bigint NOT NULL,
    failed_import_count bigint NOT NULL,
    open_report_count bigint NOT NULL
);

-- Aggregate on demand in one statement snapshot, outside the graph write path.
CREATE FUNCTION refresh_admin_statistics() RETURNS void
LANGUAGE sql
AS $$
    INSERT INTO admin_statistics (
        bucket_date, sampled_at, user_count, repository_count, public_repository_count,
        sample_repository_count, node_count, edge_count, upvote_count, downvote_count,
        failed_import_count, open_report_count
    )
    SELECT (statement_timestamp() AT TIME ZONE 'UTC')::date, statement_timestamp(),
           (SELECT count(*) FROM users),
           repos.total, repos.public_count, repos.sample_count,
           (SELECT count(*) FROM nodes), (SELECT count(*) FROM edges),
           votes.up_count, votes.down_count,
           (SELECT count(*) FROM import_jobs WHERE status = 'failed'),
           (SELECT count(*) FROM reports WHERE status = 'open')
    FROM (
        SELECT count(*) AS total, count(*) FILTER (WHERE visibility = 'public') AS public_count,
               count(*) FILTER (WHERE is_sample) AS sample_count FROM repositories
    ) AS repos
    CROSS JOIN (
        SELECT count(*) FILTER (WHERE value = 1) AS up_count,
               count(*) FILTER (WHERE value = -1) AS down_count FROM repository_votes
    ) AS votes
    ON CONFLICT (bucket_date) DO UPDATE
    SET sampled_at = excluded.sampled_at,
        user_count = excluded.user_count,
        repository_count = excluded.repository_count,
        public_repository_count = excluded.public_repository_count,
        sample_repository_count = excluded.sample_repository_count,
        node_count = excluded.node_count,
        edge_count = excluded.edge_count,
        upvote_count = excluded.upvote_count,
        downvote_count = excluded.downvote_count,
        failed_import_count = excluded.failed_import_count,
        open_report_count = excluded.open_report_count
    WHERE admin_statistics.sampled_at <= excluded.sampled_at;
$$;
