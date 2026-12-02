---
title: "Dual-Mode Mutation Router"
category: "Architecture"
aliases: ["_dispatch_mutation", "auto vs review", "BR-17 Router"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Dual-Mode Mutation Router

**Brief:** Routes MCP write tools either directly to PostgreSQL + node_revisions in approval_mode=auto or to BR-17 change_proposals in review mode, with an auto-overwrite safety cap.
**Files:** `backend/src/knn/interfaces/mcp/server.py`, `backend/src/knn/modules/ai/service.py`
**Symbols:** `_dispatch_mutation`, `AUTO_OVERWRITE_MAX_NODES`, `_effective_auto_overwrite_max_nodes`, `create_proposal`

## Description
Centralizes mutation safety in `server.py:_dispatch_mutation`. When `approval_mode == 'auto'` and `graph:write` is granted (and `force_review` is False), mutations apply immediately and record a 1-click undo snapshot in `node_revisions`. Otherwise (or when a batch overwrite exceeds `_effective_auto_overwrite_max_nodes()`), the router emits a pending BR-17 `change_proposals` record.

## Implementation & Invariants
Server Mode enforces `AUTO_OVERWRITE_MAX_NODES = 5`; Local Mode reads `limits.auto_overwrite_max_nodes` (default 20) from `knn.local.toml`.

## Links
- Incoming `enforces` <- [[KNN_System_Overview|KNN System Overview]]
- Incoming `implements` <- [[MCP_JSON_RPC_2_0_Server_Profile_Router|MCP JSON-RPC 2.0 Server & Profile Router]]
- Index: [[INDEX]]
