#!/bin/sh
set -eu
db="${1:-knn}"
for file in /knn/migrations/[0-9][0-9][0-9]_*.sql; do
    test -f "$file"
    revision=$(basename "$file" .sql)
    digest=$(sha256sum "$file" | cut -d ' ' -f 1)
    psql -X -v ON_ERROR_STOP=1 -U postgres -d "$db" \
        -v revision="$revision" -v digest="$digest" -v migration="$file" <<'SQL'
BEGIN;
SELECT pg_advisory_xact_lock(8091, 1);
CREATE TABLE IF NOT EXISTS public.schema_migrations (
    revision text PRIMARY KEY,
    sha256 text NOT NULL,
    applied_at timestamptz NOT NULL DEFAULT now()
);
SELECT EXISTS (SELECT FROM public.schema_migrations WHERE revision = :'revision') AS applied,
       EXISTS (SELECT FROM public.schema_migrations WHERE revision = :'revision' AND sha256 <> :'digest') AS drift
\gset
\if :drift
DO $$ BEGIN RAISE EXCEPTION 'Applied migration checksum mismatch'; END $$;
\endif
\if :applied
\echo Already applied :revision
\else
\i :migration
INSERT INTO public.schema_migrations (revision, sha256) VALUES (:'revision', :'digest');
\endif
COMMIT;
SQL
done
