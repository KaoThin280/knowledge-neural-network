\set ON_ERROR_STOP on
BEGIN;
SET LOCAL plpgsql.check_asserts = on;

DO $test$
DECLARE
    admin_id uuid := gen_random_uuid();
    reader_id uuid := gen_random_uuid();
    sample_id uuid := gen_random_uuid();
    other_id uuid := gen_random_uuid();
    left_id uuid := '00000000-0000-4000-8000-000000000001';
    right_id uuid := '00000000-0000-4000-8000-000000000002';
    foreign_id uuid := '00000000-0000-4000-8000-000000000003';
    category_id_1 uuid := gen_random_uuid();
    category_id_2 uuid := gen_random_uuid();
    foreign_category_id uuid := gen_random_uuid();
    conv_id uuid := gen_random_uuid();
    user_msg_id uuid := gen_random_uuid();
    assistant_msg_id uuid := gen_random_uuid();
    utc_day date := (statement_timestamp() AT TIME ZONE 'UTC')::date;
    conv_row ai_conversations%ROWTYPE;
    user_msg_row ai_messages%ROWTYPE;
    assistant_msg_row ai_messages%ROWTYPE;
    usage_row ai_daily_usage%ROWTYPE;
    original_stats admin_statistics%ROWTYPE;
    updated_stats admin_statistics%ROWTYPE;
BEGIN
    PERFORM refresh_admin_statistics();
    SELECT * INTO STRICT original_stats FROM admin_statistics WHERE bucket_date = utc_day;

    INSERT INTO users (id, email, password_hash, role) VALUES
        (admin_id, admin_id || '@example.invalid', 'test-hash', 'system_admin'),
        (reader_id, reader_id || '@example.invalid', 'test-hash', 'user');
    INSERT INTO repositories (id, owner_id, name, visibility, is_sample) VALUES
        (sample_id, admin_id, 'First sample', 'public', true),
        (other_id, admin_id, 'Second sample', 'public', true);
    INSERT INTO repositories (owner_id, name) VALUES
        (reader_id, 'Private collection'), (reader_id, 'Future quota');
    ASSERT (SELECT bool_and(visibility = 'private') FROM repositories WHERE owner_id = reader_id),
        'New repositories default to private';

    INSERT INTO nodes (id, repository_id, name, normalized_name) VALUES
        (left_id, sample_id, 'Left', 'left'),
        (right_id, sample_id, 'Right', 'right'),
        (foreign_id, other_id, 'Left', 'left');
    INSERT INTO nodes (repository_id, name, normalized_name)
        SELECT sample_id, 'Topic ' || i, 'topic ' || i FROM generate_series(1, 49) AS i;
    ASSERT (SELECT count(*) = 51 FROM nodes WHERE repository_id = sample_id),
        'Repository and node quotas belong to the application';
    BEGIN
        INSERT INTO nodes (repository_id, name, normalized_name) VALUES (sample_id, 'LEFT', 'left');
        RAISE EXCEPTION 'Duplicate normalized node name accepted';
    EXCEPTION WHEN unique_violation THEN NULL;
    END;
    INSERT INTO node_aliases (node_id, alias, normalized_alias) VALUES
        (left_id, 'L', 'l'), (right_id, 'L', 'l');
    INSERT INTO node_sections (node_id, position, content) VALUES (left_id, 1, 'Markdown');
    INSERT INTO categories (id, repository_id, name, normalized_name) VALUES
        (category_id_1, sample_id, 'Science', 'science'),
        (category_id_2, sample_id, 'Math', 'math'),
        (foreign_category_id, other_id, 'Science', 'science');
    INSERT INTO node_categories (repository_id, node_id, category_id, is_primary) VALUES
        (sample_id, left_id, category_id_1, true), (sample_id, left_id, category_id_2, false);
    BEGIN
        UPDATE node_categories SET is_primary = true WHERE category_id = category_id_2 AND node_id = left_id;
        RAISE EXCEPTION 'Second primary category accepted';
    EXCEPTION WHEN unique_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO node_categories (repository_id, node_id, category_id)
            VALUES (sample_id, left_id, foreign_category_id);
        RAISE EXCEPTION 'Cross-repository category accepted';
    EXCEPTION WHEN foreign_key_violation THEN NULL;
    END;

    UPDATE repositories SET home_node_id = left_id WHERE id = sample_id;
    BEGIN
        UPDATE repositories SET home_node_id = foreign_id WHERE id = sample_id;
        RAISE EXCEPTION 'Cross-repository home node accepted';
    EXCEPTION WHEN foreign_key_violation THEN NULL;
    END;
    INSERT INTO edges (repository_id, node_a_id, node_b_id) VALUES (sample_id, left_id, right_id);
    BEGIN
        INSERT INTO edges (repository_id, node_a_id, node_b_id) VALUES (sample_id, left_id, right_id);
        RAISE EXCEPTION 'Duplicate undirected edge accepted';
    EXCEPTION WHEN unique_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO edges (repository_id, node_a_id, node_b_id, is_directed, relation_type)
            VALUES (sample_id, right_id, left_id, false, 'RELATED');
        RAISE EXCEPTION 'Reversed duplicate undirected edge accepted';
    EXCEPTION WHEN unique_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO edges (repository_id, node_a_id, node_b_id) VALUES (sample_id, left_id, left_id);
        RAISE EXCEPTION 'Self edge accepted';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO edges (repository_id, node_a_id, node_b_id, is_directed, relation_type)
            VALUES (sample_id, left_id, right_id, true, '   ');
        RAISE EXCEPTION 'Blank relation_type accepted';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    -- Migration 006: directed A->B and B->A allowed simultaneously; duplicate directed (A->B, same rel) rejected.
    INSERT INTO edges (repository_id, node_a_id, node_b_id, is_directed, relation_type)
        VALUES (sample_id, left_id, right_id, true, 'depends_on');
    INSERT INTO edges (repository_id, node_a_id, node_b_id, is_directed, relation_type)
        VALUES (sample_id, right_id, left_id, true, 'depends_on');
    BEGIN
        INSERT INTO edges (repository_id, node_a_id, node_b_id, is_directed, relation_type)
            VALUES (sample_id, left_id, right_id, true, 'DEPENDS_ON');
        RAISE EXCEPTION 'Duplicate directed edge accepted';
    EXCEPTION WHEN unique_violation THEN NULL;
    END;
    DELETE FROM edges WHERE repository_id = sample_id AND is_directed = true;
    BEGIN
        INSERT INTO nodes (repository_id, name, normalized_name) VALUES (sample_id, 'Batch item', 'batch item');
        INSERT INTO edges (repository_id, node_a_id, node_b_id) VALUES (sample_id, left_id, foreign_id);
        RAISE EXCEPTION 'Cross-repository edge accepted';
    EXCEPTION WHEN foreign_key_violation THEN NULL;
    END;
    ASSERT NOT EXISTS (SELECT FROM nodes WHERE repository_id = sample_id AND normalized_name = 'batch item'),
        'A failed graph batch must roll back its earlier writes';
    INSERT INTO repository_votes (repository_id, user_id, value) VALUES (sample_id, reader_id, 1);
    BEGIN
        INSERT INTO repository_votes (repository_id, user_id, value) VALUES (sample_id, reader_id, 1);
        RAISE EXCEPTION 'Duplicate vote accepted';
    EXCEPTION WHEN unique_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO repository_votes (repository_id, user_id, value) VALUES (other_id, reader_id, -1);
        RAISE EXCEPTION 'Downvote accepted in upvote-only schema';
    EXCEPTION WHEN check_violation THEN NULL;
    END;

    INSERT INTO import_jobs (user_id, repository_id, status) VALUES
        (admin_id, sample_id, 'failed'), (admin_id, sample_id, 'pending');
    INSERT INTO reports (reporter_id, repository_id, reason) VALUES (reader_id, sample_id, 'Example report');
    PERFORM refresh_admin_statistics();
    SELECT * INTO STRICT updated_stats FROM admin_statistics WHERE bucket_date = utc_day;
    ASSERT updated_stats.user_count = original_stats.user_count + 2;
    ASSERT updated_stats.repository_count = original_stats.repository_count + 4;
    ASSERT updated_stats.public_repository_count = original_stats.public_repository_count + 2;
    ASSERT updated_stats.sample_repository_count = original_stats.sample_repository_count + 2;
    ASSERT updated_stats.node_count = original_stats.node_count + 52;
    ASSERT updated_stats.edge_count = original_stats.edge_count + 1;
    ASSERT updated_stats.upvote_count = original_stats.upvote_count + 1;
    ASSERT updated_stats.failed_import_count = original_stats.failed_import_count + 1;
    ASSERT updated_stats.open_report_count = original_stats.open_report_count + 1;

    DELETE FROM nodes WHERE id = left_id;
    ASSERT (SELECT home_node_id IS NULL FROM repositories WHERE id = sample_id);
    ASSERT NOT EXISTS (SELECT FROM edges WHERE node_a_id = left_id OR node_b_id = left_id);
    ASSERT NOT EXISTS (SELECT FROM node_aliases WHERE node_id = left_id);
    ASSERT NOT EXISTS (SELECT FROM node_sections WHERE node_id = left_id);
    ASSERT NOT EXISTS (SELECT FROM node_categories WHERE node_id = left_id);
    ASSERT EXISTS (SELECT FROM nodes WHERE id = right_id);
    DELETE FROM repository_votes WHERE repository_id = sample_id AND user_id = reader_id;
    PERFORM refresh_admin_statistics();
    SELECT * INTO STRICT updated_stats FROM admin_statistics WHERE bucket_date = utc_day;
    ASSERT updated_stats.node_count = original_stats.node_count + 51;
    ASSERT updated_stats.edge_count = original_stats.edge_count;
    ASSERT updated_stats.upvote_count = original_stats.upvote_count;
    INSERT INTO ai_conversations (id, user_id, repository_id)
        VALUES (conv_id, reader_id, sample_id)
        RETURNING * INTO STRICT conv_row;
    ASSERT conv_row.title = 'Cuộc hội thoại mới', 'AI conversation default title mismatch';
    ASSERT conv_row.model_key = 'deepseek', 'AI conversation default model_key mismatch';
    ASSERT conv_row.thinking_level = 'none', 'AI conversation default thinking_level mismatch';
    ASSERT conv_row.updated_at IS NOT NULL, 'AI conversation updated_at must not be null';

    INSERT INTO ai_messages (id, conversation_id, role, content)
        VALUES (user_msg_id, conv_id, 'user', 'Explain Right node')
        RETURNING * INTO STRICT user_msg_row;
    ASSERT user_msg_row.model_id IS NULL AND user_msg_row.thinking_level IS NULL;
    ASSERT user_msg_row.prompt_tokens = 0
        AND user_msg_row.completion_tokens = 0
        AND user_msg_row.reasoning_tokens = 0
        AND user_msg_row.total_tokens = 0;
    ASSERT user_msg_row.cost_credits = 0;
    ASSERT user_msg_row.tool_calls = '[]'::jsonb
        AND user_msg_row.referenced_nodes = '[]'::jsonb
        AND user_msg_row.proposals = '[]'::jsonb;

    INSERT INTO ai_messages (
        id, conversation_id, role, content, model_id, thinking_level,
        prompt_tokens, completion_tokens, reasoning_tokens, total_tokens,
        cost_credits, tool_calls, referenced_nodes, proposals
    ) VALUES (
        assistant_msg_id, conv_id, 'assistant', 'Right is connected in sample repo.',
        'deepseek/deepseek-v4-flash', 'low',
        120, 80, 30, 200,
        0.00041250,
        '[{"name":"get_center_and_neighbors"}]'::jsonb,
        jsonb_build_array(jsonb_build_object('id', right_id, 'name', 'Right')),
        '[{"status":"draft"}]'::jsonb
    ) RETURNING * INTO STRICT assistant_msg_row;
    ASSERT assistant_msg_row.cost_credits = 0.00041250, 'AI message credit precision must preserve 8 decimals';
    ASSERT jsonb_array_length(assistant_msg_row.tool_calls) = 1
        AND jsonb_array_length(assistant_msg_row.referenced_nodes) = 1
        AND jsonb_array_length(assistant_msg_row.proposals) = 1;

    INSERT INTO ai_daily_usage (user_id, usage_date, model_key)
        VALUES (reader_id, utc_day, 'deepseek')
        RETURNING * INTO STRICT usage_row;
    ASSERT usage_row.question_count = 0
        AND usage_row.total_tokens = 0
        AND usage_row.total_cost_credits = 0
        AND usage_row.updated_at IS NOT NULL;

    INSERT INTO ai_daily_usage (user_id, usage_date, model_key, question_count, total_tokens, total_cost_credits)
        VALUES (reader_id, utc_day, 'deepseek', 1, 200, 0.00041250)
        ON CONFLICT (user_id, usage_date, model_key) DO UPDATE
        SET question_count = ai_daily_usage.question_count + excluded.question_count,
            total_tokens = ai_daily_usage.total_tokens + excluded.total_tokens,
            total_cost_credits = ai_daily_usage.total_cost_credits + excluded.total_cost_credits,
            updated_at = now()
        RETURNING * INTO STRICT usage_row;
    ASSERT usage_row.question_count = 1
        AND usage_row.total_tokens = 200
        AND usage_row.total_cost_credits = 0.00041250;

    INSERT INTO ai_daily_usage (user_id, usage_date, model_key, question_count)
        VALUES (reader_id, utc_day, 'gpt6_luna', 2);
    BEGIN
        INSERT INTO ai_daily_usage (user_id, usage_date, model_key)
            VALUES (reader_id, utc_day, 'deepseek');
        RAISE EXCEPTION 'Duplicate ai_daily_usage PK accepted';
    EXCEPTION WHEN unique_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO ai_daily_usage (user_id, usage_date, model_key, question_count)
            VALUES (admin_id, utc_day, 'deepseek', -1);
        RAISE EXCEPTION 'Negative question_count accepted';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO ai_daily_usage (user_id, usage_date, model_key, total_tokens)
            VALUES (admin_id, utc_day, 'deepseek', -1);
        RAISE EXCEPTION 'Negative total_tokens accepted';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO ai_daily_usage (user_id, usage_date, model_key, total_cost_credits)
            VALUES (admin_id, utc_day, 'deepseek', -0.00000001);
        RAISE EXCEPTION 'Negative total_cost_credits accepted';
    EXCEPTION WHEN check_violation THEN NULL;
    END;

    UPDATE repositories SET home_node_id = right_id WHERE id = sample_id;
    DELETE FROM repositories WHERE id = sample_id;
    ASSERT NOT EXISTS (SELECT FROM nodes WHERE repository_id = sample_id);
    ASSERT NOT EXISTS (SELECT FROM categories WHERE repository_id = sample_id);
    ASSERT NOT EXISTS (SELECT FROM import_jobs WHERE repository_id = sample_id);
    ASSERT NOT EXISTS (SELECT FROM repository_votes WHERE repository_id = sample_id);
    ASSERT NOT EXISTS (SELECT FROM ai_conversations WHERE id = conv_id);
    ASSERT NOT EXISTS (SELECT FROM ai_messages WHERE conversation_id = conv_id);
    ASSERT EXISTS (SELECT FROM nodes WHERE id = foreign_id);
    DELETE FROM users WHERE id = reader_id;
    ASSERT NOT EXISTS (SELECT FROM ai_daily_usage WHERE user_id = reader_id);
END;
$test$;
ROLLBACK;
\echo Database integration checks passed; test data rolled back.
