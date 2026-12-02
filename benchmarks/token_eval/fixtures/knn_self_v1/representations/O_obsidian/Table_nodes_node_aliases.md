---
title: "Table: nodes & node_aliases"
category: "Data Model"
aliases: ["nodes", "node_aliases"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Table: nodes & node_aliases

**Brief:** Core knowledge graph vertices with normalized_name, brief, description, optimistic version, JSONB code-anchor metadata (files/symbols/endpoints/file_hashes), and alias table.
**Files:** `backend/migrations/001_baseline.sql`, `backend/migrations/005_project_graph_code_anchors.sql`
**Symbols:** `nodes`, `node_aliases`

## Description
Defined in `001_baseline.sql` and extended in `005_project_graph_code_anchors.sql` with GIN-indexed JSONB `metadata` holding verified code anchors (`node_type`, `files`, `symbols`, `endpoints`, `commit_sha`, `file_hashes`, `last_synced_at`).

## Implementation & Invariants
Indexed for PostgreSQL weighted FTS + `pg_trgm` similarity search without external vector stores.

## Links
- Incoming `writes_to` <- [[Knowledge_Graph_Node_CRUD|Knowledge Graph Node CRUD]]
- Incoming `reads_from` <- [[Knowledge_Graph_Node_Resolution_Auto_Link|Knowledge Graph Node Resolution & Auto-Link]]
- Incoming `reads_from` <- [[Knowledge_Graph_Weighted_Search_Engine|Knowledge Graph Weighted Search Engine]]
- Incoming `reads_from` <- [[Knowledge_Graph_Traversal_Impact_Engine|Knowledge Graph Traversal & Impact Engine]]
- Incoming `writes_to` <- [[Graph_Import_Blueprint_Merge_Service|Graph Import & Blueprint Merge Service]]
- Index: [[INDEX]]
