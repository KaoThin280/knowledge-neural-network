---
title: "MCP Access & Key X Authorization Service"
category: "Module"
aliases: ["mcp_access/service.py", "Key X", "resolve_mcp_context"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# MCP Access & Key X Authorization Service

**Brief:** Manages account-scoped or repo-bound Key X tokens, validates scopes (VALID_SCOPES/WRITE_SCOPES) and approval_mode, and resolves MCP request context.
**Files:** `backend/src/knn/modules/mcp_access/service.py`
**Symbols:** `VALID_SCOPES`, `WRITE_SCOPES`, `VALID_APPROVAL_MODES`, `create_authorization`, `bind_authorization_repository`, `revoke_authorization`, `resolve_mcp_context`

## Description
Implements `create_authorization`, `list_authorizations`, `bind_authorization_repository`, `update_authorization`, `revoke_authorization`, and `resolve_mcp_context` in `backend/src/knn/modules/mcp_access/service.py`. Stores hashed secrets in `mcp_authorizations` with nullable `repository_id` (Migration 005) for first-blueprint auto-binding.

## Implementation & Invariants
Called by `interfaces/http/api_v1.py` on every `/mcp` request and by `import_export/service.py` on auto-bind.

## Links
- Outgoing `calls` -> [[Crypto_JWT_Secret_Hashing|Crypto, JWT & Secret Hashing]]
- Outgoing `calls` -> [[Repository_Lifecycle_Quota_Service|Repository Lifecycle & Quota Service]]
- Outgoing `writes_to` -> [[Table_mcp_authorizations|Table: mcp_authorizations]]
- Outgoing `enforces` -> [[Rule_Key_X_Scope_Enforcement_Credential_Redirect_Guard|Rule: Key X Scope Enforcement & Credential Redirect Guard]]
- Incoming `calls` <- [[Graph_Import_Blueprint_Merge_Service|Graph Import & Blueprint Merge Service]]
- Incoming `calls` <- [[HTTP_API_v1_Router_Body_Guardrails|HTTP API v1 Router & Body Guardrails]]
- Incoming `calls` <- [[Workflow_External_Key_X_Authorization_Auto_Binding|Workflow: External Key X Authorization & Auto-Binding]]
- Index: [[INDEX]]
