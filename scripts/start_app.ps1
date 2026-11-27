$ErrorActionPreference = 'Stop'
Push-Location (Join-Path $PSScriptRoot '..')
try {
    $compose = @('compose', '-f', 'infra/compose.yaml', '-f', 'infra/compose.app.yaml')
    $infra = (Resolve-Path 'infra').Path

    foreach ($name in '.db-password', '.app-db-password') {
        $file = Join-Path $infra $name
        if (!(Test-Path -LiteralPath $file)) {
            $bytes = New-Object byte[] 32
            $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
            try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
            [IO.File]::WriteAllText($file, [Convert]::ToBase64String($bytes))
        }
    }

    # Bootstrap local .env from .env.example with a fresh random JWT secret if absent.
    if (!(Test-Path -LiteralPath '.env')) {
        $secretBytes = New-Object byte[] 48
        $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
        try { $rng.GetBytes($secretBytes) } finally { $rng.Dispose() }
        $jwtSecret = [Convert]::ToBase64String($secretBytes)
        $rootPath = (Get-Location).Path
        $template = [IO.File]::ReadAllText((Join-Path $rootPath '.env.example'))
        $populated = $template -replace 'KNN_JWT_SECRET=.*', "KNN_JWT_SECRET=$jwtSecret"
        [IO.File]::WriteAllText((Join-Path $rootPath '.env'), $populated)
        Write-Output 'Created local .env from .env.example with a generated JWT secret.'
    }

    & docker @compose up -d --wait db redis
    if ($LASTEXITCODE) { throw 'PostgreSQL or Redis startup failed' }

    & docker @compose exec -T db sh /knn/migrations/apply.sh
    if ($LASTEXITCODE) { throw 'Database migration failed' }

    $password = [IO.File]::ReadAllText((Join-Path $infra '.app-db-password')).Trim()
    if ($password -notmatch '^[A-Za-z0-9+/]{43}=$') { throw 'Invalid app DB password file' }
    $setup = @"
BEGIN;
SELECT pg_advisory_xact_lock(8091, 4);
DO `$role`$ BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='knn_app') THEN
        CREATE ROLE knn_app LOGIN;
    END IF;
END `$role`$;
ALTER ROLE knn_app PASSWORD '$password';
GRANT CONNECT ON DATABASE knn TO knn_app;
GRANT USAGE ON SCHEMA public TO knn_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO knn_app;
GRANT EXECUTE ON FUNCTION refresh_admin_statistics() TO knn_app;
COMMIT;
"@
    $setup | docker @compose exec -T db psql -X -U postgres -d knn -v ON_ERROR_STOP=1
    if ($LASTEXITCODE) { throw 'App DB role setup failed' }

    & docker @compose up -d --build --wait api frontend
    if ($LASTEXITCODE) { throw 'API or Frontend container startup failed' }
    Write-Output 'KNN Frontend (Caddy) is ready at http://127.0.0.1:3000'
    Write-Output 'KNN Backend API is ready at http://127.0.0.1:8000 (Swagger docs: http://127.0.0.1:8000/docs)'
} finally { Pop-Location }
