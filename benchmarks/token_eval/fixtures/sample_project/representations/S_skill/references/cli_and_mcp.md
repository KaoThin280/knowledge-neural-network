# CLI Entrypoint, MCP Bridge & Local Docker Controller

## CLI Entrypoint (`cli/knn_cli/main.py`)
- `_build_parser()` registers subcommands: `init`, `start`, `stop`, `status`, `logs`, `config`, `mcp`, and `scan`.
- Delegates `mcp` to `run_mcp_stdio` and `scan` to `scan_directory` in `cli/knn_cli/bridge.py`.
- Delegates stack lifecycle and `.knn/knn.local.toml` updates to `cli/knn_cli/docker_ctl.py`.

## MCP Stdio Bridge (`cli/knn_cli/bridge.py`)
- `DEFAULT_MCP_URL = "http://127.0.0.1:8000/mcp"`.
- `_NoRedirects` subclasses `HTTPRedirectHandler` and returns `None` from `redirect_request` to keep Bearer credentials bound strictly to the configured MCP endpoint.
- `_send_rpc` validates JSON-RPC 2.0 requests and forwards them over HTTP without following redirects.

## Local Docker & TOML Controller (`cli/knn_cli/docker_ctl.py`)
- `COMPOSE_PROJECT = "knn-local"`.
- `DEFAULT_LOCAL_CONFIG_TOML` sets personal local defaults: `max_repositories = 0`, `max_nodes_per_repo = 0`, `max_json_body_mb = 10`.
- Exposes `init_workspace`, `start_stack`, `stop_stack`, `load_local_config`, and `set_config_key`.
