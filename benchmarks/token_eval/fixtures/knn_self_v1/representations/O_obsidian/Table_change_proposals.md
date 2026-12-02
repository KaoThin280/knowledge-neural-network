---
title: "Table: change_proposals"
category: "Data Model"
aliases: ["change_proposals", "BR-17"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Table: change_proposals

**Brief:** Pending/approved/rejected BR-17 graph change proposals created by AI chat or MCP review-mode mutations.
**Files:** `backend/migrations/001_baseline.sql`
**Symbols:** `change_proposals`

## Description
Defined in `backend/migrations/001_baseline.sql`. Stores structured mutation `payload` (`create_node`, `update_node`, `delete_node`, `create_edge`, `remove_edge`, `batch_merge_graph`), `status`, `source`, and `expires_at` (`PROPOSAL_TTL_MINUTES=30`).

## Implementation & Invariants
Reviewed and approved/rejected by repository owners in the web UI or REST API.

## Links
- Incoming `writes_to` <- [[AI_Assistant_Proposal_Workflow_Service|AI Assistant & Proposal Workflow Service]]
- Index: [[INDEX]]
