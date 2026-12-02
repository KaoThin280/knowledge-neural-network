---
title: "Table: node_revisions"
category: "Data Model"
aliases: ["node_revisions", "1-Click Undo"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Table: node_revisions

**Brief:** Immutable before/after JSONB snapshots of every auto-applied MCP or REST node/delta mutation enabling 1-click undo auditability.
**Files:** `backend/migrations/004_merge_revisions_search_telemetry.sql`
**Symbols:** `node_revisions`

## Description
Defined in `backend/migrations/004_merge_revisions_search_telemetry.sql`. Stores `repository_id`, `node_id`, `actor_id`, `authorization_id`, `source`, `operation`, `before_snapshot`, `after_snapshot`, and `reverted_at`.

## Implementation & Invariants
Written automatically by `_dispatch_mutation` and `sync_project_delta` when `approval_mode='auto'`.

## Links
- Incoming `writes_to` <- [[Knowledge_Graph_Project_Digest_Delta_Sync|Knowledge Graph Project Digest & Delta Sync]]
- Index: [[INDEX]]
