---
title: "Table: node_sections"
category: "Data Model"
aliases: ["node_sections"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Table: node_sections

**Brief:** Ordered titled Markdown sub-sections attached to a node for surgical L2 section reads and incremental delta patches.
**Files:** `backend/migrations/001_baseline.sql`
**Symbols:** `node_sections`

## Description
Defined in `backend/migrations/001_baseline.sql`. Stores `(node_id, position, title, content)` so MCP `get_node(section_title=...)` and `patch_node_section` avoid loading or rewriting entire node descriptions.

## Implementation & Invariants
Indexed and searched by `knowledge_graph/service.py:search_nodes`.

## Links
- Incoming `writes_to` <- [[Knowledge_Graph_Node_CRUD|Knowledge Graph Node CRUD]]
- Incoming `reads_from` <- [[Knowledge_Graph_Weighted_Search_Engine|Knowledge Graph Weighted Search Engine]]
- Index: [[INDEX]]
