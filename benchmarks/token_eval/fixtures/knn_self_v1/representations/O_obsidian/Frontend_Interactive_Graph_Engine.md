---
title: "Frontend Interactive Graph Engine"
category: "API & Contract"
aliases: ["frontend/app/graph.js", "KnowledgeGraphEngine"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Frontend Interactive Graph Engine

**Brief:** Interactive canvas/force graph renderer supporting directed edge arrows, relation labels, category colors, and impact highlighting.
**Files:** `frontend/app/graph.js`
**Symbols:** `KnowledgeGraphEngine`, `NODE_SIZE_PERCENT`

## Description
Implements `KnowledgeGraphEngine` and `NODE_SIZE_PERCENT` in `frontend/app/graph.js` to visualize undirected and Migration-006 directed labeled edges.

## Implementation & Invariants
Consumes graph snapshots and edge directionality metadata from `api.js`.

## Links
- Outgoing `calls` -> [[Frontend_HTTP_API_Client|Frontend HTTP API Client]]
- Outgoing `reads_from` -> [[Table_edges_Hybrid_Directed_Labeled|Table: edges (Hybrid Directed & Labeled)]]
- Incoming `orchestrates` <- [[Frontend_Application_Shell|Frontend Application Shell]]
- Index: [[INDEX]]
