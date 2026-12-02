---
title: Sample Project MOC
aliases: [Sample Project Index, Home]
tags: [moc, sample-project]
commit: sample-public-v1
---

# Sample Project — Map of Content (MOC)

Public benchmark fixture grounded in `knowledge-neural-network`.

## Notes
- [[cli_entrypoint]] — `cli/knn_cli/main.py` (`_build_parser`) subcommands and delegation.
- [[mcp_stdio_bridge]] — `cli/knn_cli/bridge.py` (`DEFAULT_MCP_URL`, `_NoRedirects`, `_send_rpc`, `run_mcp_stdio`).
- [[local_docker_config]] — `cli/knn_cli/docker_ctl.py` (`COMPOSE_PROJECT`, `DEFAULT_LOCAL_CONFIG_TOML`).
- [[backend_core_config]] — `backend/src/knn/core/config.py` (`Settings`, `_bool_env`, `_read_db_password`).
