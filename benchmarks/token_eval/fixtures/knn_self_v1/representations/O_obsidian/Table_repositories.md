---
title: "Table: repositories"
category: "Data Model"
aliases: ["repositories", "home_node_id"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Table: repositories

**Brief:** Knowledge repository container storing owner, visibility, optimistic version, home_node_id, and JSONB project metadata (tech_stack, last_synced_commit).
**Files:** `backend/migrations/001_baseline.sql`, `backend/migrations/005_project_graph_code_anchors.sql`
**Symbols:** `repositories`

## Description
Defined in `001_baseline.sql` and extended in `005_project_graph_code_anchors.sql` with JSONB `metadata` for Project P sync state (`project_root_name`, `tech_stack`, `last_synced_commit`, `last_synced_at`).

## Implementation & Invariants
Parent foreign-key scope for `nodes`, `categories`, `edges`, `node_revisions`, `change_proposals`, and `mcp_authorizations`.

## Links
- Incoming `writes_to` <- [[Repository_Lifecycle_Quota_Service|Repository Lifecycle & Quota Service]]
- Incoming `writes_to` <- [[Knowledge_Graph_Node_CRUD|Knowledge Graph Node CRUD]]
- Incoming `writes_to` <- [[Knowledge_Graph_Project_Digest_Delta_Sync|Knowledge Graph Project Digest & Delta Sync]]
- Index: [[INDEX]]
