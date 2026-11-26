$ErrorActionPreference = 'Stop'
Push-Location (Join-Path $PSScriptRoot '..')
try {
    $compose = @('compose', '-f', 'infra/compose.yaml', '-f', 'infra/compose.workbench.yaml')
    $infra = (Resolve-Path 'infra').Path
    foreach ($name in '.db-password', '.workbench-password') {
        $file = Join-Path $infra $name
        if (!(Test-Path -LiteralPath $file)) {
            $bytes = New-Object byte[] 32
            $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
            try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
            [IO.File]::WriteAllText($file, [Convert]::ToBase64String($bytes))
        }
    }
    & docker @compose up -d --wait db
    if ($LASTEXITCODE) { throw 'PostgreSQL startup failed' }
    & docker @compose exec -T db sh /knn/migrations/apply.sh
    if ($LASTEXITCODE) { throw 'Database migration failed' }

    $password = [IO.File]::ReadAllText((Join-Path $infra '.workbench-password')).Trim()
    if ($password -notmatch '^[A-Za-z0-9+/]{43}=$') { throw 'Invalid workbench password file' }
    $setup = @"
BEGIN;
SELECT pg_advisory_xact_lock(8091, 3);
DO `$role`$ BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='knn_workbench') THEN
        CREATE ROLE knn_workbench LOGIN;
    END IF;
END `$role`$;
ALTER ROLE knn_workbench PASSWORD '$password';
GRANT CONNECT ON DATABASE knn TO knn_workbench;
GRANT USAGE ON SCHEMA public TO knn_workbench;
GRANT SELECT, INSERT ON users TO knn_workbench;
GRANT UPDATE (id) ON users TO knn_workbench;
GRANT SELECT, INSERT, UPDATE, DELETE ON repositories, nodes, node_aliases, node_sections, categories, edges, node_categories TO knn_workbench;
COMMIT;
"@
    $setup | docker @compose exec -T db psql -X -U postgres -d knn -v ON_ERROR_STOP=1
    if ($LASTEXITCODE) { throw 'Workbench role setup failed' }
    & docker @compose up -d --build workbench
    if ($LASTEXITCODE) { throw 'Workbench startup failed' }
} finally { Pop-Location }
