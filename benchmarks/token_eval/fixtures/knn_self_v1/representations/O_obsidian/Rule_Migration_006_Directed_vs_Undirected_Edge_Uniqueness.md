---
title: "Rule: Migration 006 Directed vs Undirected Edge Uniqueness"
category: "Decision & Rule"
aliases: ["Edge Uniqueness Rule", "Migration 006 Rule"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Rule: Migration 006 Directed vs Undirected Edge Uniqueness

**Brief:** Undirected edges default to relation_type='related' with symmetric deduplication; directed edges preserve from->to direction and support multiple labeled relations per pair.
**Files:** `backend/migrations/006_directed_labeled_edges.sql`, `backend/src/knn/modules/knowledge_graph/service.py`
**Symbols:** `edges_undirected_uniq`, `edges_directed_uniq`, `upsert_edge`, `normalize_relation_type`

## Description
Enforced at both database level (`edges_undirected_uniq` and `edges_directed_uniq` in `006_directed_labeled_edges.sql`) and service level (`upsert_edge`, `create_edge`, `update_edge`, `normalize_relation_type` in `knowledge_graph/service.py`). Self-loops are always rejected; `relation_type` is trimmed and capped at 64 chars.

## Implementation & Invariants
Enables accurate directional upstream/downstream impact traversal without breaking legacy undirected personal notes.

## Links
- Incoming `enforces` <- [[Knowledge_Graph_Hybrid_Directed_Edges|Knowledge Graph Hybrid Directed Edges]]
- Index: [[INDEX]]
