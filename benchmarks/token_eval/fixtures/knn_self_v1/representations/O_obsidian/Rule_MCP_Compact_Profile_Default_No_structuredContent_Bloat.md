---
title: "Rule: MCP Compact Profile Default & No structuredContent Bloat"
category: "Decision & Rule"
aliases: ["Compact Profile Rule", "MCP Schema Tax Rule"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Rule: MCP Compact Profile Default & No structuredContent Bloat

**Brief:** Defaults /mcp to profile=compact (6 core tools, ~600 schema tokens) and omits duplicate structuredContent JSON unless full/structured is explicitly requested.
**Files:** `backend/src/knn/interfaces/mcp/server.py`, `backend/src/knn/core/config.py`, `backend/src/knn/interfaces/http/api_v1.py`
**Symbols:** `TOOL_DEFINITIONS`, `handle_mcp_rpc`, `KNN_MCP_DEFAULT_PROFILE`

## Description
Reduces per-turn MCP tool schema tax by ~80% compared to exposing all 24 tools (~3,800+ tokens) and eliminates ~50% wire duplication from `structuredContent`. Resolved via `?profile` > `X-KNN-MCP-Profile` > `KNN_MCP_DEFAULT_PROFILE` (`compact` in both Server and Local Mode), while `tools/call` remains 100% backward-compatible for all 24 handlers.

## Implementation & Invariants
Raw `file_hashes` drift maps are never leaked into `format_node_l2` Markdown output.

## Links
- Incoming `enforces` <- [[HTTP_API_v1_Router_Body_Guardrails|HTTP API v1 Router & Body Guardrails]]
- Incoming `enforces` <- [[MCP_JSON_RPC_2_0_Server_Profile_Router|MCP JSON-RPC 2.0 Server & Profile Router]]
- Index: [[INDEX]]
