---
title: "CLI Docker Stack & Local Config Controller"
category: "Module"
aliases: ["docker_ctl.py", "init_workspace", "start_stack"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# CLI Docker Stack & Local Config Controller

**Brief:** Manages the knn-local Docker Compose stack and bootstraps/edits .knn/knn.local.toml with unlimited local defaults and compact MCP profile.
**Files:** `cli/knn_cli/docker_ctl.py`
**Symbols:** `COMPOSE_PROJECT`, `DEFAULT_LOCAL_CONFIG_TOML`, `init_workspace`, `start_stack`, `load_local_config`, `set_config_key`

## Description
Defines `COMPOSE_PROJECT = 'knn-local'` and `DEFAULT_LOCAL_CONFIG_TOML` (`max_repositories = 0`, `max_nodes_per_repo = 0`, `auto_overwrite_max_nodes = 20`, `default_profile = 'compact'`, `include_structured_content = false`) in `cli/knn_cli/docker_ctl.py`, exposing `init_workspace`, `start_stack`, `load_local_config`, and `set_config_key`.

## Implementation & Invariants
Orchestrates `infra/compose.yaml` + `infra/compose.local.yaml` without requiring cloud accounts.

## Links
- Outgoing `implements` -> [[Local_Personal_Mode_Runtime|Local Personal Mode Runtime]]
- Outgoing `depends_on` -> [[Local_TOML_Configuration_Engine|Local TOML Configuration Engine]]
- Incoming `orchestrates` <- [[Local_Personal_Mode_Runtime|Local Personal Mode Runtime]]
- Incoming `calls` <- [[CLI_Entrypoint_Subcommands|CLI Entrypoint & Subcommands]]
- Index: [[INDEX]]
