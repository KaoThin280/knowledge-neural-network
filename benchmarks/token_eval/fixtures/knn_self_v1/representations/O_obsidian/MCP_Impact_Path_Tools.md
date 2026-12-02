---
title: "MCP Impact & Path Tools"
category: "API & Contract"
aliases: ["analyze_change_impact", "get_neighbors", "find_path"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# MCP Impact & Path Tools

**Brief:** Graph traversal MCP tools exposing 1-2 hop directional upstream/downstream blast-radius analysis with files, symbols, and labeled edges.
**Files:** `backend/src/knn/interfaces/mcp/server.py`
**Symbols:** `_tool_analyze_change_impact`, `_tool_get_neighbors`, `_tool_find_path`

## Description
Implements `_tool_analyze_change_impact`, `_tool_get_neighbors`, and `_tool_find_path` in `backend/src/knn/interfaces/mcp/server.py`. `analyze_change_impact` is included in the 6-tool `compact` profile with a neutral, scientific tool description.

## Implementation & Invariants
Renders upstream callers, downstream dependencies, code-anchor files/symbols, and directed edge arrows in one bounded call.

## Links
- Outgoing `calls` -> [[Knowledge_Graph_Traversal_Impact_Engine|Knowledge Graph Traversal & Impact Engine]]
- Outgoing `calls` -> [[Knowledge_Graph_Node_Resolution_Auto_Link|Knowledge Graph Node Resolution & Auto-Link]]
- Incoming `orchestrates` <- [[MCP_JSON_RPC_2_0_Server_Profile_Router|MCP JSON-RPC 2.0 Server & Profile Router]]
- Incoming `calls` <- [[Workflow_Pre_Edit_Impact_Analysis|Workflow: Pre-Edit Impact Analysis]]
- Index: [[INDEX]]
