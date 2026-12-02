---
title: "Workflow: Pre-Edit Impact Analysis"
category: "Workflow"
aliases: ["impact-analysis", "Pre-Edit Blast Radius"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Workflow: Pre-Edit Impact Analysis

**Brief:** Resolves target files/symbols/nodes and returns 1-2 hop directional upstream callers and downstream dependencies before modifying code.
**Files:** `backend/src/knn/interfaces/mcp/server.py`, `backend/src/knn/modules/knowledge_graph/service.py`
**Symbols:** `_tool_analyze_change_impact`, `analyze_change_impact`, `traverse_impact_graph`

## Description
Executes MCP `analyze_change_impact` -> `knowledge_graph/service.py:analyze_change_impact` -> `traverse_impact_graph` so coding agents inspect impacted rules, APIs, and callers in a single bounded call before editing.

## Implementation & Invariants
Avoids multi-turn recursive grep loops across large codebases.

## Links
- Outgoing `calls` -> [[MCP_Impact_Path_Tools|MCP Impact & Path Tools]]
- Outgoing `calls` -> [[Knowledge_Graph_Traversal_Impact_Engine|Knowledge Graph Traversal & Impact Engine]]
- Index: [[INDEX]]
