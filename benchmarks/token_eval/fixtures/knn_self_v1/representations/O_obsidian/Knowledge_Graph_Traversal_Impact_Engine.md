---
title: "Knowledge Graph Traversal & Impact Engine"
category: "Module"
aliases: ["analyze_change_impact", "traverse_impact_graph", "find_shortest_path", "get_neighbors"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Knowledge Graph Traversal & Impact Engine

**Brief:** Directional 1-2 hop recursive CTE impact analysis (upstream callers vs downstream dependencies) and bounded BFS shortest-path queries.
**Files:** `backend/src/knn/modules/knowledge_graph/service.py`
**Symbols:** `get_neighbors`, `find_shortest_path`, `traverse_impact_graph`, `analyze_change_impact`

## Description
Implements `get_neighbors`, `find_shortest_path`, `traverse_impact_graph`, and `analyze_change_impact` in `backend/src/knn/modules/knowledge_graph/service.py`. Resolves seed nodes from target names, file paths, or symbol names and walks directed edges strictly without zig-zagging (`upstream` vs `downstream`).

## Implementation & Invariants
Powers one-shot 2-hop blast-radius discovery in MCP `analyze_change_impact` and REST impact endpoints.

## Links
- Outgoing `calls` -> [[Repository_Lifecycle_Quota_Service|Repository Lifecycle & Quota Service]]
- Outgoing `calls` -> [[Knowledge_Graph_Node_Resolution_Auto_Link|Knowledge Graph Node Resolution & Auto-Link]]
- Outgoing `reads_from` -> [[Table_nodes_node_aliases|Table: nodes & node_aliases]]
- Outgoing `reads_from` -> [[Table_edges_Hybrid_Directed_Labeled|Table: edges (Hybrid Directed & Labeled)]]
- Incoming `calls` <- [[HTTP_API_v1_Router_Body_Guardrails|HTTP API v1 Router & Body Guardrails]]
- Incoming `calls` <- [[MCP_Impact_Path_Tools|MCP Impact & Path Tools]]
- Incoming `calls` <- [[Workflow_Pre_Edit_Impact_Analysis|Workflow: Pre-Edit Impact Analysis]]
- Index: [[INDEX]]
