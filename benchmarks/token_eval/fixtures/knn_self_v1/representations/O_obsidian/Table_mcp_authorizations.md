---
title: "Table: mcp_authorizations"
category: "Data Model"
aliases: ["mcp_authorizations"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Table: mcp_authorizations

**Brief:** External Key X MCP credentials with hashed token, nullable repository_id (account-level auto-bind), scopes array, approval_mode, and expiry/revocation.
**Files:** `backend/migrations/001_baseline.sql`, `backend/migrations/005_project_graph_code_anchors.sql`
**Symbols:** `mcp_authorizations`

## Description
Defined in `001_baseline.sql` and updated in `005_project_graph_code_anchors.sql` to make `repository_id` nullable so an account-level Key X binds automatically on first `ingest_project_blueprint` or `create_or_update_repository`.

## Implementation & Invariants
Queried on every authenticated `/mcp` request by `mcp_access/service.py:resolve_mcp_context`.

## Links
- Incoming `writes_to` <- [[MCP_Access_Key_X_Authorization_Service|MCP Access & Key X Authorization Service]]
- Index: [[INDEX]]
