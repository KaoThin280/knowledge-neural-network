---
title: "Workflow: External Key X Authorization & Auto-Binding"
category: "Workflow"
aliases: ["Key X Workflow", "MCP Onboarding"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Workflow: External Key X Authorization & Auto-Binding

**Brief:** Issues hashed account-level or repo-bound Key X tokens via UI/REST, validates scopes on /mcp, and auto-binds unbound tokens on first blueprint ingest.
**Files:** `backend/src/knn/modules/mcp_access/service.py`, `backend/src/knn/interfaces/mcp/server.py`, `frontend/app/account_io.js`
**Symbols:** `create_authorization`, `resolve_mcp_context`, `bind_authorization_repository`, `_enforce_repo_scope`

## Description
End-to-end external MCP auth flow across `frontend/app/account_io.js` -> `api_v1.py` -> `mcp_access/service.py` -> `mcp/server.py`.

## Implementation & Invariants
Read-only Key X tokens automatically see a 4-tool read-only compact schema on `tools/list`.

## Links
- Outgoing `calls` -> [[MCP_Access_Key_X_Authorization_Service|MCP Access & Key X Authorization Service]]
- Outgoing `calls` -> [[MCP_JSON_RPC_2_0_Server_Profile_Router|MCP JSON-RPC 2.0 Server & Profile Router]]
- Outgoing `calls` -> [[Frontend_Account_IO_MCP_Quick_Connect|Frontend Account, IO & MCP Quick-Connect]]
- Index: [[INDEX]]
