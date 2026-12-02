# Sample Project Architecture Map (Knowledge Neural Network CLI & Core Config)

This static RepoMap summarizes the local CLI orchestration, stdio-to-HTTP MCP bridge, and backend configuration loader in `knowledge-neural-network`.

## 1. CLI Entrypoint (`cli/knn_cli/main.py`)
- `_build_parser()` defines the `knn` CLI subcommands: `init`, `start`, `stop`, `status`, `logs`, `config` (`show`, `path`, `set`), `mcp`, and `scan`.
- Delegates `knn mcp` to `run_mcp_stdio` and `knn scan` to `scan_directory` from `cli/knn_cli/bridge.py`.
- Delegates Docker stack and TOML management (`init_workspace`, `start_stack`, `stop_stack`, `load_local_config`, `set_config_key`) to `cli/knn_cli/docker_ctl.py`.

## 2. MCP Stdio Bridge (`cli/knn_cli/bridge.py`)
- `DEFAULT_MCP_URL = "http://127.0.0.1:8000/mcp"`.
- `_NoRedirects(HTTPRedirectHandler)` overrides `redirect_request` to return `None` so Bearer tokens are never leaked to redirect targets.
- `_send_rpc(...)` validates JSON-RPC 2.0 payloads and posts them to the configured MCP HTTP endpoint using an opener configured with `_NoRedirects`.

## 3. Local Docker & Config Controller (`cli/knn_cli/docker_ctl.py`)
- `COMPOSE_PROJECT = "knn-local"`.
- `DEFAULT_LOCAL_CONFIG_TOML` initializes `.knn/knn.local.toml` with unlimited personal defaults (`max_repositories = 0`, `max_nodes_per_repo = 0`, `max_json_body_mb = 10`).
- Provides `init_workspace`, `start_stack`, `stop_stack`, `status_stack`, `logs_stack`, `load_local_config`, and `set_config_key`.

## 4. Backend Runtime Configuration (`backend/src/knn/core/config.py`)
- `Settings` is a frozen dataclass holding centralized runtime settings loaded from environment variables (JWT, quotas, Redis rate limits, PostgreSQL, SMTP, OpenRouter).
- `_bool_env(name, default)` parses boolean environment flags.
- `_read_db_password()` reads the database password from `KNN_DB_PASSWORD_FILE` (default `/run/secrets/app_db_password`) and falls back to `PGPASSWORD` when the secret file does not exist.
