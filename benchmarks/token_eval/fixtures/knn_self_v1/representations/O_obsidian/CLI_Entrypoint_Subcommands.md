---
title: "CLI Entrypoint & Subcommands"
category: "Module"
aliases: ["knn CLI", "cli/knn_cli/main.py", "_build_parser"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# CLI Entrypoint & Subcommands

**Brief:** Argparse CLI exposing init, start, stop, status, logs, config, mcp (--profile, --structured), and scan (--compact, --no-edges, --no-hashes).
**Files:** `cli/knn_cli/main.py`
**Symbols:** `_build_parser`, `main`

## Description
Defines `_build_parser` and `main` in `cli/knn_cli/main.py`, routing Docker workspace commands to `docker_ctl.py` and MCP stdio / project scanning commands to `bridge.py`.

## Implementation & Invariants
Entry point for local open-source developers managing the Docker stack or connecting IDE Coding Agents.

## Links
- Outgoing `calls` -> [[CLI_Stdio_Bridge_Zero_LLM_Scanner|CLI Stdio Bridge & Zero-LLM Scanner]]
- Outgoing `calls` -> [[CLI_Docker_Stack_Local_Config_Controller|CLI Docker Stack & Local Config Controller]]
- Incoming `serves` <- [[KNN_System_Overview|KNN System Overview]]
- Index: [[INDEX]]
