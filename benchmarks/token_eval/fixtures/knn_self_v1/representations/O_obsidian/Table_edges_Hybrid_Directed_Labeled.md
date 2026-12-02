---
title: "Table: edges (Hybrid Directed & Labeled)"
category: "Data Model"
aliases: ["edges", "edges_undirected_uniq", "edges_directed_uniq", "Migration 006"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Table: edges (Hybrid Directed & Labeled)

**Brief:** Hybrid undirected and directed labeled graph edges with partial unique indexes edges_undirected_uniq and edges_directed_uniq and no self-loops.
**Files:** `backend/migrations/001_baseline.sql`, `backend/migrations/006_directed_labeled_edges.sql`
**Symbols:** `edges`, `edges_undirected_uniq`, `edges_directed_uniq`

## Description
Defined in `001_baseline.sql` and upgraded in `006_directed_labeled_edges.sql` with `is_directed BOOLEAN` and `relation_type VARCHAR(64)`. Partial unique index `edges_undirected_uniq` deduplicates `(repository_id, least(node_a_id,node_b_id), greatest(node_a_id,node_b_id), lower(btrim(relation_type))) WHERE NOT is_directed`, while `edges_directed_uniq` deduplicates `(repository_id, node_a_id, node_b_id, lower(btrim(relation_type))) WHERE is_directed`.

## Implementation & Invariants
Allows distinct directed relation types (`calls`, `depends_on`, `reads_from`, `writes_to`) between the same pair of nodes while forbidding duplicates and self-loops.

## Links
- Incoming `writes_to` <- [[Knowledge_Graph_Hybrid_Directed_Edges|Knowledge Graph Hybrid Directed Edges]]
- Incoming `reads_from` <- [[Knowledge_Graph_Traversal_Impact_Engine|Knowledge Graph Traversal & Impact Engine]]
- Incoming `writes_to` <- [[Graph_Import_Blueprint_Merge_Service|Graph Import & Blueprint Merge Service]]
- Incoming `reads_from` <- [[Frontend_Interactive_Graph_Engine|Frontend Interactive Graph Engine]]
- Index: [[INDEX]]
