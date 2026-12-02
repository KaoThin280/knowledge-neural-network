# Backend Core Configuration (`backend/src/knn/core/config.py`)

- `Settings` is a frozen dataclass storing runtime environment settings: `env`, `enable_docs`, JWT parameters, quotas (`user_repo_quota`, `node_quota`), Redis rate-limiting settings, PostgreSQL connection settings, OAuth2, SMTP, and OpenRouter LLM configuration.
- `_bool_env(name, default=False)` normalizes `"1"`, `"true"`, `"yes"`, `"on"` to `True`.
- `_read_db_password()` checks `KNN_DB_PASSWORD_FILE` (defaulting to `/run/secrets/app_db_password`). If the file exists, it reads and strips the secret; otherwise it falls back to `os.environ.get("PGPASSWORD", "")`.
