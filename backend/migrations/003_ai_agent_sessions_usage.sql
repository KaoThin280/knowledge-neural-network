-- Upgrade AI chat tables for multi-session management, model/thinking controls, token/credit accounting, and daily per-model quotas.

ALTER TABLE ai_conversations
    ADD COLUMN IF NOT EXISTS title text NOT NULL DEFAULT 'Cuộc hội thoại mới',
    ADD COLUMN IF NOT EXISTS model_key text NOT NULL DEFAULT 'deepseek',
    ADD COLUMN IF NOT EXISTS thinking_level text NOT NULL DEFAULT 'none',
    ADD COLUMN IF NOT EXISTS updated_at timestamptz;

-- Backfill existing conversations from created_at before enforcing NOT NULL and default.
UPDATE ai_conversations
SET updated_at = created_at
WHERE updated_at IS NULL;

ALTER TABLE ai_conversations
    ALTER COLUMN updated_at SET DEFAULT now(),
    ALTER COLUMN updated_at SET NOT NULL;

CREATE INDEX IF NOT EXISTS ai_conversations_repo_user_updated_idx
    ON ai_conversations (repository_id, user_id, updated_at DESC, id DESC);

ALTER TABLE ai_messages
    ADD COLUMN IF NOT EXISTS model_id text,
    ADD COLUMN IF NOT EXISTS thinking_level text,
    ADD COLUMN IF NOT EXISTS prompt_tokens integer NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS completion_tokens integer NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS reasoning_tokens integer NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS total_tokens integer NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS cost_credits numeric(18, 8) NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS tool_calls jsonb NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS referenced_nodes jsonb NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS proposals jsonb NOT NULL DEFAULT '[]'::jsonb;

CREATE TABLE IF NOT EXISTS ai_daily_usage (
    user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    usage_date date NOT NULL,
    model_key text NOT NULL,
    question_count integer NOT NULL DEFAULT 0 CHECK (question_count >= 0),
    total_tokens bigint NOT NULL DEFAULT 0 CHECK (total_tokens >= 0),
    total_cost_credits numeric(18, 8) NOT NULL DEFAULT 0 CHECK (total_cost_credits >= 0),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, usage_date, model_key)
);

CREATE INDEX IF NOT EXISTS ai_daily_usage_date_idx ON ai_daily_usage (usage_date, model_key);

-- Grant table privileges to the runtime application role when migrations run standalone.
DO $$
BEGIN
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'knn_app') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE ai_conversations, ai_messages, ai_daily_usage TO knn_app;
    END IF;
END
$$;
