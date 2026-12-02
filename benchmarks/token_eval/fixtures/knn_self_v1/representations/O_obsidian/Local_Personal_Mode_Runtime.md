---
title: "Local Personal Mode Runtime"
category: "Architecture"
aliases: ["KNN_MODE=local", "compose.local.yaml", "knn-local"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Local Personal Mode Runtime

**Brief:** Single-user local Docker stack bound to 127.0.0.1 with auto-authenticated local@knn.local account, unlimited local quotas, Ollama support, and knn.local.toml overrides.
**Files:** `infra/compose.local.yaml`, `knn.local.toml.example`, `backend/src/knn/core/local_config.py`
**Symbols:** `KNN_MODE`, `COMPOSE_PROJECT`, `DEFAULT_LOCAL_CONFIG_TOML`

## Description
Enables privacy-first local execution without third-party cloud dependencies (`KNN_MODE=local`). Binds HTTP and database ports strictly to 127.0.0.1, auto-authenticates `local@knn.local`, reads live configuration from `.knn/knn.local.toml`, and supports `auth_mode='none'` or `'token'` for local MCP clients.

## Implementation & Invariants
Local quotas default to `max_repositories=0` and `max_nodes_per_repo=0` (unlimited), while MCP defaults to `default_profile='compact'` and `include_structured_content=false`.

## Links
- Outgoing `depends_on` -> [[Local_TOML_Configuration_Engine|Local TOML Configuration Engine]]
- Outgoing `orchestrates` -> [[CLI_Docker_Stack_Local_Config_Controller|CLI Docker Stack & Local Config Controller]]
- Outgoing `orchestrates` -> [[HTTP_API_v1_Router_Body_Guardrails|HTTP API v1 Router & Body Guardrails]]
- Incoming `orchestrates` <- [[KNN_System_Overview|KNN System Overview]]
- Incoming `implements` <- [[CLI_Docker_Stack_Local_Config_Controller|CLI Docker Stack & Local Config Controller]]
- Index: [[INDEX]]
