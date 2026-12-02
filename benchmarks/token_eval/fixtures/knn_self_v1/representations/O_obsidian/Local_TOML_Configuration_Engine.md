---
title: "Local TOML Configuration Engine"
category: "Module"
aliases: ["local_config.py", "knn.local.toml"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Local TOML Configuration Engine

**Brief:** Atomic TOML reader/writer and validator for Local Personal Mode settings, MCP profile/auth mode, LLM keys (masked on read), and local limits.
**Files:** `backend/src/knn/core/local_config.py`, `knn.local.toml.example`
**Symbols:** `MASKED_SECRET`, `VALID_MCP_AUTH_MODES`, `VALID_APPROVAL_MODES`, `VALID_MCP_PROFILES`, `get_local_config_path`, `_normalize_config`, `_write_toml_atomic`

## Description
Manages `.knn/knn.local.toml` in `backend/src/knn/core/local_config.py` with atomic file writes (`_write_toml_atomic`), secret masking (`MASKED_SECRET`), and strict validation against `VALID_MCP_AUTH_MODES`, `VALID_APPROVAL_MODES`, and `VALID_MCP_PROFILES` (`compact`, `full`).

## Implementation & Invariants
Provides `limits.auto_overwrite_max_nodes` (default 20), `mcp.default_profile` (`compact`), and `mcp.include_structured_content` (`false`) for Local Mode.

## Links
- Outgoing `depends_on` -> [[Core_Settings_Secret_Loader|Core Settings & Secret Loader]]
- Outgoing `depends_on` -> [[Domain_Error_Hierarchy|Domain Error Hierarchy]]
- Incoming `depends_on` <- [[Local_Personal_Mode_Runtime|Local Personal Mode Runtime]]
- Incoming `depends_on` <- [[CLI_Docker_Stack_Local_Config_Controller|CLI Docker Stack & Local Config Controller]]
- Incoming `depends_on` <- [[AI_Assistant_Proposal_Workflow_Service|AI Assistant & Proposal Workflow Service]]
- Incoming `depends_on` <- [[HTTP_API_v1_Router_Body_Guardrails|HTTP API v1 Router & Body Guardrails]]
- Incoming `depends_on` <- [[MCP_JSON_RPC_2_0_Server_Profile_Router|MCP JSON-RPC 2.0 Server & Profile Router]]
- Index: [[INDEX]]
