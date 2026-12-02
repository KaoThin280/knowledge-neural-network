---
title: Local Docker & TOML Config
tags: [docker, config, cli]
files: [cli/knn_cli/docker_ctl.py]
---

# Local Docker & TOML Config (`cli/knn_cli/docker_ctl.py`)

- `COMPOSE_PROJECT = "knn-local"`.
- `DEFAULT_LOCAL_CONFIG_TOML` defines default `.knn/knn.local.toml` limits: `max_repositories = 0`, `max_nodes_per_repo = 0`, `max_json_body_mb = 10`.
- Managed via `init_workspace`, `start_stack`, `stop_stack`, `load_local_config`, and `set_config_key`.
- Called by [[cli_entrypoint]] and complements [[backend_core_config]].
