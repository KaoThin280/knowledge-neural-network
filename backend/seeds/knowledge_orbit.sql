BEGIN;
SELECT pg_advisory_xact_lock(8091, 2);
\set sample 'efef4b75-64fe-4c99-a1f0-f8902910c522'
\set owner 'd71e3572-2152-4f55-aaec-bbfe7991c531'
CREATE TEMP TABLE source_graph ON COMMIT DROP AS
SELECT convert_from(decode(:'prototype', 'base64'), 'UTF8')::jsonb AS data;

CREATE TEMP TABLE seed_nodes ON COMMIT DROP AS
SELECT n.*, gen_random_uuid() AS db_id, data->'colors'->>category AS color
FROM source_graph CROSS JOIN LATERAL jsonb_to_recordset(data->'nodes')
    AS n(id integer, tag text, category text, brief text, description text);
ALTER TABLE seed_nodes ADD PRIMARY KEY (id);

SELECT EXISTS (SELECT FROM repositories WHERE id = :'sample') AS installed \gset
\if :installed
\echo Sample already exists. Checking its contents.
\else
INSERT INTO users (id, email, password_hash, role, status)
VALUES (:'owner', 'knowledge-orbit@system.invalid', '!', 'system_admin', 'disabled')
ON CONFLICT (id) DO NOTHING;
INSERT INTO repositories (id, owner_id, name, description, visibility, is_sample)
VALUES (:'sample', :'owner', 'Knowledge Orbit', 'Đồ thị mẫu từ prototype Knowledge Orbit.', 'public', true);
INSERT INTO nodes (id, repository_id, name, normalized_name, brief, description)
SELECT db_id, :'sample', tag, lower(trim(tag)), brief, description FROM seed_nodes;
INSERT INTO categories (repository_id, name, normalized_name, color)
SELECT DISTINCT :'sample'::uuid, category, lower(trim(category)), color FROM seed_nodes;
INSERT INTO node_categories (repository_id, node_id, category_id, is_primary)
SELECT c.repository_id, s.db_id, c.id, true FROM seed_nodes s
JOIN categories c ON c.repository_id = :'sample' AND c.name = s.category;
INSERT INTO edges (repository_id, node_a_id, node_b_id)
SELECT :'sample', least(a.db_id,b.db_id), greatest(a.db_id,b.db_id)
FROM source_graph CROSS JOIN LATERAL jsonb_array_elements(data->'edges') AS e(pair)
JOIN seed_nodes a ON a.id = (pair->>0)::integer
JOIN seed_nodes b ON b.id = (pair->>1)::integer;
UPDATE repositories SET home_node_id = (SELECT db_id FROM seed_nodes WHERE id = 0) WHERE id = :'sample';
\endif

-- Compare the complete imported content and edge set before committing.
CREATE TEMP VIEW actual_nodes AS
SELECT n.name, n.brief, n.description, c.name AS category, c.color
FROM nodes n LEFT JOIN node_categories nc ON nc.node_id = n.id
LEFT JOIN categories c ON c.id = nc.category_id
WHERE n.repository_id = :'sample';
CREATE TEMP VIEW actual_edges AS
SELECT least(a.name,b.name) AS x, greatest(a.name,b.name) AS y
FROM edges e JOIN nodes a ON a.id = e.node_a_id JOIN nodes b ON b.id = e.node_b_id
WHERE e.repository_id = :'sample';
CREATE TEMP VIEW expected_edges AS
SELECT least(a.tag,b.tag) AS x, greatest(a.tag,b.tag) AS y
FROM source_graph CROSS JOIN LATERAL jsonb_array_elements(data->'edges') AS e(pair)
JOIN seed_nodes a ON a.id = (pair->>0)::integer
JOIN seed_nodes b ON b.id = (pair->>1)::integer;
SELECT (
    EXISTS (SELECT FROM repositories r JOIN users u ON u.id = r.owner_id JOIN nodes n ON n.id = r.home_node_id
            WHERE r.id = :'sample' AND r.is_sample AND r.visibility = 'public' AND u.id = :'owner'
              AND u.role = 'system_admin' AND n.name = (SELECT tag FROM seed_nodes WHERE id = 0))
    AND (SELECT count(*) FROM actual_nodes) = (SELECT count(*) FROM seed_nodes)
    AND NOT EXISTS (SELECT tag, brief, description, category, color FROM seed_nodes EXCEPT ALL SELECT * FROM actual_nodes)
    AND (SELECT count(*) FROM actual_edges) = (SELECT jsonb_array_length(data->'edges') FROM source_graph)
    AND NOT EXISTS (SELECT * FROM expected_edges EXCEPT ALL SELECT * FROM actual_edges)
) AS verified \gset
\if :verified
SELECT refresh_admin_statistics();
SELECT (SELECT count(*) FROM actual_nodes) AS nodes, (SELECT count(*) FROM actual_edges) AS edges,
       (SELECT count(DISTINCT category) FROM actual_nodes) AS categories;
COMMIT;
\else
DO $$ BEGIN RAISE EXCEPTION 'Seed differs from the HTML. Existing data has been preserved.'; END $$;
\endif
