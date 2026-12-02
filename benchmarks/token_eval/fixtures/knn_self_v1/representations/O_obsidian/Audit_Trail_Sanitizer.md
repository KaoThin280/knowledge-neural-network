---
title: "Audit Trail Sanitizer"
category: "Module"
aliases: ["audit.py", "write_audit"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Audit Trail Sanitizer

**Brief:** Writes structured audit_logs entries while recursively redacting sensitive keys (tokens, secrets, passwords, authorization headers).
**Files:** `backend/src/knn/core/audit.py`
**Symbols:** `write_audit`, `_is_sensitive_key`, `_sanitize_value`, `_optional_uuid`

## Description
Provides `write_audit` in `backend/src/knn/core/audit.py` with `_is_sensitive_key`, `_sanitize_value`, and `_optional_uuid` so REST, MCP tool calls, imports, and community actions are auditable without leaking credentials.

## Implementation & Invariants
Every MCP `tools/call` writes an `audit_logs` record tagged with `source='mcp'`, `authorization_id`, `client_id`, and `approval_mode`.

## Links
- Outgoing `writes_to` -> [[Table_audit_logs_import_jobs_reports|Table: audit_logs, import_jobs & reports]]
- Incoming `calls` <- [[Graph_Import_Blueprint_Merge_Service|Graph Import & Blueprint Merge Service]]
- Incoming `calls` <- [[Community_Voting_Reviews_Preferences|Community Voting, Reviews & Preferences]]
- Incoming `calls` <- [[MCP_JSON_RPC_2_0_Server_Profile_Router|MCP JSON-RPC 2.0 Server & Profile Router]]
- Index: [[INDEX]]
