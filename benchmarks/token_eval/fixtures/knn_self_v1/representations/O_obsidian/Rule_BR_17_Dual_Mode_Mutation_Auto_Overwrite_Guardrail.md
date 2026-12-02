---
title: "Rule: BR-17 Dual-Mode Mutation & Auto-Overwrite Guardrail"
category: "Decision & Rule"
aliases: ["BR-17", "Auto-Overwrite Guardrail"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Rule: BR-17 Dual-Mode Mutation & Auto-Overwrite Guardrail

**Brief:** Forces human-reviewed BR-17 change_proposals whenever approval_mode=review OR a bulk overwrite exceeds AUTO_OVERWRITE_MAX_NODES (5 in Server Mode, configurable 20 in Local Mode).
**Files:** `backend/src/knn/interfaces/mcp/server.py`, `backend/src/knn/core/local_config.py`, `backend/src/knn/modules/ai/service.py`
**Symbols:** `AUTO_OVERWRITE_MAX_NODES`, `_effective_auto_overwrite_max_nodes`, `PROPOSAL_TTL_MINUTES`, `_dispatch_mutation`

## Description
Prevents runaway automated agents from silently overwriting an entire knowledge graph. Even when `approval_mode='auto'` and `graph:write` is granted, `batch_merge_graph` with `conflict_strategy='overwrite'` forces `review` mode if `to_merge > _effective_auto_overwrite_max_nodes()` (`AUTO_OVERWRITE_MAX_NODES = 5` in Server Mode, `limits.auto_overwrite_max_nodes` in Local Mode). Proposals expire after `PROPOSAL_TTL_MINUTES = 30`.

## Implementation & Invariants
All direct auto-mode writes record reversible `node_revisions` snapshots.

## Links
- Incoming `enforces` <- [[MCP_JSON_RPC_2_0_Server_Profile_Router|MCP JSON-RPC 2.0 Server & Profile Router]]
- Index: [[INDEX]]
