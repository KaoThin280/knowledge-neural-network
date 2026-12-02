---
title: "Rule: Key X Scope Enforcement & Credential Redirect Guard"
category: "Decision & Rule"
aliases: ["Key X Security Rule", "_NoRedirects Rule"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Rule: Key X Scope Enforcement & Credential Redirect Guard

**Brief:** Enforces repository binding + granular scopes on /mcp and blocks HTTP redirects in CLI stdio bridge via _NoRedirects so Bearer tokens never leak.
**Files:** `backend/src/knn/modules/mcp_access/service.py`, `backend/src/knn/interfaces/mcp/server.py`, `cli/knn_cli/bridge.py`
**Symbols:** `VALID_SCOPES`, `WRITE_SCOPES`, `_enforce_repo_scope`, `_check_tool_scope`, `_NoRedirects`, `_send_rpc`

## Description
Combines server-side Key X verification (`mcp_access/service.py:resolve_mcp_context`, `server.py:_enforce_repo_scope`, `_check_tool_scope` against `VALID_SCOPES`/`WRITE_SCOPES`) with client-side `_NoRedirects` (`HTTPRedirectHandler` returning `None`) in `cli/knn_cli/bridge.py:_send_rpc`.

## Implementation & Invariants
Guarantees a repo-bound Key X receives 403 Forbidden if attempting to access another repository UUID.

## Links
- Incoming `enforces` <- [[CLI_Stdio_Bridge_Zero_LLM_Scanner|CLI Stdio Bridge & Zero-LLM Scanner]]
- Incoming `enforces` <- [[MCP_Access_Key_X_Authorization_Service|MCP Access & Key X Authorization Service]]
- Incoming `enforces` <- [[MCP_JSON_RPC_2_0_Server_Profile_Router|MCP JSON-RPC 2.0 Server & Profile Router]]
- Index: [[INDEX]]
