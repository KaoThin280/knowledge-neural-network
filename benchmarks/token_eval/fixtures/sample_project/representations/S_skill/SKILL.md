---
name: sample-project-knn
description: CLI orchestration, MCP stdio-to-HTTP bridge, local Docker TOML defaults, and backend Settings loader for knowledge-neural-network.
---

# Sample Project Skill Guide

Use this skill to locate files and explain configuration and security behavior in the `sample_project` benchmark fixture.

## Reference Index (load on demand via `skill_read_reference`)
- `references/cli_and_mcp.md` — `cli/knn_cli/main.py` (`_build_parser`), `cli/knn_cli/bridge.py` (`DEFAULT_MCP_URL`, `_NoRedirects`, `_send_rpc`, `run_mcp_stdio`), and `cli/knn_cli/docker_ctl.py` (`COMPOSE_PROJECT`, `DEFAULT_LOCAL_CONFIG_TOML`).
- `references/core_config.md` — `backend/src/knn/core/config.py` (`Settings`, `_bool_env`, `_read_db_password`, `KNN_DB_PASSWORD_FILE`, `PGPASSWORD`).
