---
title: "Knowledge Graph Node Resolution & Auto-Link"
category: "Module"
aliases: ["resolve_node_ref", "auto_link_node", "lookup_nodes_by_code_anchor"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Knowledge Graph Node Resolution & Auto-Link

**Brief:** Resolves UUIDs, exact normalized names, or unique aliases to nodes, matches code anchors (files/symbols), and scans descriptions for auto-linking.
**Files:** `backend/src/knn/modules/knowledge_graph/service.py`
**Symbols:** `resolve_node_ref`, `auto_link_node`, `lookup_nodes_by_code_anchor`

## Description
Implements `resolve_node_ref`, `auto_link_node`, and `lookup_nodes_by_code_anchor` in `backend/src/knn/modules/knowledge_graph/service.py`. `resolve_node_ref` raises 409 conflict on ambiguous aliases and 404 when missing.

## Implementation & Invariants
Called directly by `interfaces/mcp/server.py`, `modules/ai/service.py`, and internal graph operations (`create_edge`, `find_shortest_path`, `analyze_change_impact`, `sync_project_delta`).

## Links
- Outgoing `calls` -> [[Text_Normalization_UUID_Guard|Text Normalization & UUID Guard]]
- Outgoing `reads_from` -> [[Table_nodes_node_aliases|Table: nodes & node_aliases]]
- Outgoing `calls` -> [[Knowledge_Graph_Hybrid_Directed_Edges|Knowledge Graph Hybrid Directed Edges]]
- Incoming `calls` <- [[Knowledge_Graph_Hybrid_Directed_Edges|Knowledge Graph Hybrid Directed Edges]]
- Incoming `calls` <- [[Knowledge_Graph_Traversal_Impact_Engine|Knowledge Graph Traversal & Impact Engine]]
- Incoming `calls` <- [[Knowledge_Graph_Project_Digest_Delta_Sync|Knowledge Graph Project Digest & Delta Sync]]
- Incoming `calls` <- [[AI_Assistant_Proposal_Workflow_Service|AI Assistant & Proposal Workflow Service]]
- Incoming `calls` <- [[MCP_Discovery_Retrieval_Tools|MCP Discovery & Retrieval Tools]]
- Incoming `calls` <- [[MCP_Impact_Path_Tools|MCP Impact & Path Tools]]
- Incoming `calls` <- [[MCP_Mutation_Project_Sync_Tools|MCP Mutation & Project Sync Tools]]
- Index: [[INDEX]]
