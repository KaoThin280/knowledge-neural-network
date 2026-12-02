---
title: "Legacy Bridge Compatibility Shim"
category: "Module"
aliases: ["knn_agent_bridge.py", "knn_mcp_stdio.py"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Legacy Bridge Compatibility Shim

**Brief:** Thin backward-compatible script shims delegating stdio MCP bridging and scanning to cli/knn_cli/bridge.py.
**Files:** `scripts/knn_agent_bridge.py`, `scripts/knn_mcp_stdio.py`
**Symbols:** `run_mcp_stdio`, `scan_directory`

## Description
Preserves existing invocations of `scripts/knn_agent_bridge.py` and `scripts/knn_mcp_stdio.py` by delegating `run_mcp_stdio` and `scan_directory` to `cli/knn_cli/bridge.py` without duplicating scanner logic.

## Implementation & Invariants
Keeps legacy IDE MCP configs working while consolidating all logic in `cli/knn_cli/bridge.py`.

## Links
- Outgoing `calls` -> [[CLI_Stdio_Bridge_Zero_LLM_Scanner|CLI Stdio Bridge & Zero-LLM Scanner]]
- Index: [[INDEX]]
