---
title: Backend Core Config
tags: [backend, config, security]
files: [backend/src/knn/core/config.py]
---

# Backend Core Config (`backend/src/knn/core/config.py`)

- `Settings` is a frozen dataclass loaded from environment variables (runtime env, JWT, quotas, Redis rate limiting, PostgreSQL, OAuth2, SMTP, OpenRouter).
- `_bool_env(name, default=False)` parses boolean flags.
- `_read_db_password()` reads the PostgreSQL secret from `KNN_DB_PASSWORD_FILE` (default `/run/secrets/app_db_password`) and falls back to `PGPASSWORD` when the file is absent.
- Complements [[local_docker_config]].
