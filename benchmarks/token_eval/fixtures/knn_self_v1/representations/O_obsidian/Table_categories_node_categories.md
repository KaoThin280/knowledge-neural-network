---
title: "Table: categories & node_categories"
category: "Data Model"
aliases: ["categories", "node_categories", "node_categories_primary_key"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Table: categories & node_categories

**Brief:** Repository-scoped categories (7 canonical Project P categories) and node-category junction with partial unique primary-category index.
**Files:** `backend/migrations/001_baseline.sql`
**Symbols:** `categories`, `node_categories`, `node_categories_primary_key`

## Description
Defined in `backend/migrations/001_baseline.sql`. Enforces at most one `is_primary=true` category per node via `node_categories_primary_key`.

## Implementation & Invariants
Drives L0 knowledge map grouping and Project Digest category counts.

## Links
- Incoming `writes_to` <- [[Knowledge_Graph_Node_CRUD|Knowledge Graph Node CRUD]]
- Incoming `reads_from` <- [[Knowledge_Graph_Weighted_Search_Engine|Knowledge Graph Weighted Search Engine]]
- Index: [[INDEX]]
