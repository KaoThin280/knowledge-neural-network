---
title: "MCP Discovery & Retrieval Tools"
category: "API & Contract"
aliases: ["get_project_digest", "search_nodes", "get_node", "query_context"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# MCP Discovery & Retrieval Tools

**Brief:** Core read-side MCP tools returning bounded L0/L1/L2 Markdown with code anchors, symbols, and incident edges.
**Files:** `backend/src/knn/interfaces/mcp/server.py`
**Symbols:** `_tool_get_project_digest`, `_tool_search_nodes`, `_tool_get_node`, `_tool_query_context`, `_tool_get_knowledge_map`

## Description
Implements `_tool_get_project_digest`, `_tool_search_nodes`, `_tool_get_node`, `_tool_query_context`, `_tool_get_knowledge_map`, and `_tool_list_repositories` in `backend/src/knn/interfaces/mcp/server.py`. `get_project_digest`, `search_nodes`, and `get_node` form the 3 read tools of the `compact` profile.

## Implementation & Invariants
Calls `knowledge_graph/service.py` search, snapshot, digest, and node resolution routines.

## Links
- Outgoing `calls` -> [[Knowledge_Graph_Weighted_Search_Engine|Knowledge Graph Weighted Search Engine]]
- Outgoing `calls` -> [[Knowledge_Graph_Node_CRUD|Knowledge Graph Node CRUD]]
- Outgoing `calls` -> [[Knowledge_Graph_Node_Resolution_Auto_Link|Knowledge Graph Node Resolution & Auto-Link]]
- Outgoing `calls` -> [[Knowledge_Graph_Project_Digest_Delta_Sync|Knowledge Graph Project Digest & Delta Sync]]
- Incoming `orchestrates` <- [[MCP_JSON_RPC_2_0_Server_Profile_Router|MCP JSON-RPC 2.0 Server & Profile Router]]
- Index: [[INDEX]]
