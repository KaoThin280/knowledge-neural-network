---
title: "CLI Stdio Bridge & Zero-LLM Scanner"
category: "Module"
aliases: ["bridge.py", "knn scan", "knn mcp", "_NoRedirects"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# CLI Stdio Bridge & Zero-LLM Scanner

**Brief:** Stdio-to-HTTP JSON-RPC 2.0 MCP bridge with _NoRedirects credential guard and Python-stdlib zero-LLM repository scanner generating symbols, directed dependency edges, and CRLF-normalized file hashes.
**Files:** `cli/knn_cli/bridge.py`
**Symbols:** `DEFAULT_MCP_URL`, `_NoRedirects`, `_send_rpc`, `build_mcp_headers`, `run_mcp_stdio`, `scan_directory`, `analyze_python_file`, `compute_file_hash`, `detect_git_commit`

## Description
Defines `DEFAULT_MCP_URL = 'http://127.0.0.1:8000/mcp'`, `_NoRedirects` (an `HTTPRedirectHandler` returning `None` so Bearer credentials never leak across HTTP redirects), `_send_rpc`, `build_mcp_headers` (`X-KNN-MCP-Profile`, `X-KNN-MCP-Structured`), and `run_mcp_stdio` in `cli/knn_cli/bridge.py`. Also implements `scan_directory(root, include_edges=True, include_hashes=True)` using Python stdlib only: Python AST imports (`analyze_python_file`), JS/TS imports + tsconfig paths, SQL FK/view/DML cross-language refs (`depends_on`, `reads_from`, `writes_to`), `detect_git_commit`, and 16-char CRLF-normalized SHA-256 `compute_file_hash`.

## Implementation & Invariants
Produces an `ingest_project_blueprint`-compatible JSON payload at 0 LLM tokens, warning on stderr if `len(nodes) > 500`.

## Links
- Outgoing `calls` -> [[HTTP_API_v1_Router_Body_Guardrails|HTTP API v1 Router & Body Guardrails]]
- Outgoing `calls` -> [[MCP_JSON_RPC_2_0_Server_Profile_Router|MCP JSON-RPC 2.0 Server & Profile Router]]
- Outgoing `enforces` -> [[Rule_Key_X_Scope_Enforcement_Credential_Redirect_Guard|Rule: Key X Scope Enforcement & Credential Redirect Guard]]
- Incoming `calls` <- [[CLI_Entrypoint_Subcommands|CLI Entrypoint & Subcommands]]
- Incoming `calls` <- [[Legacy_Bridge_Compatibility_Shim|Legacy Bridge Compatibility Shim]]
- Incoming `calls` <- [[Workflow_Project_P_Ingest_Blueprint_Bootstrap|Workflow: Project P Ingest & Blueprint Bootstrap]]
- Incoming `calls` <- [[Token_Evaluation_Benchmark_Suite|Token Evaluation Benchmark Suite]]
- Index: [[INDEX]]
