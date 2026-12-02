---
title: CLI Entrypoint
tags: [cli, entrypoint]
files: [cli/knn_cli/main.py]
---

# CLI Entrypoint (`cli/knn_cli/main.py`)

`_build_parser()` builds the `argparse.ArgumentParser` for the `knn` CLI (`init`, `start`, `stop`, `status`, `logs`, `config`, `mcp`, `scan`).

- Delegates MCP stdio transport and project scanning to [[mcp_stdio_bridge]] (`run_mcp_stdio`, `scan_directory`).
- Delegates Docker Compose lifecycle and TOML settings to [[local_docker_config]] (`init_workspace`, `start_stack`, `stop_stack`, `load_local_config`, `set_config_key`).
