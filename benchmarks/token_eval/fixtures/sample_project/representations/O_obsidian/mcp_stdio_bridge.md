---
title: MCP Stdio Bridge
tags: [mcp, security, cli]
files: [cli/knn_cli/bridge.py]
---

# MCP Stdio Bridge (`cli/knn_cli/bridge.py`)

- `DEFAULT_MCP_URL` is `"http://127.0.0.1:8000/mcp"`.
- `_NoRedirects(HTTPRedirectHandler)` overrides `redirect_request` to return `None`, preventing Bearer tokens from leaking across HTTP redirects.
- `_send_rpc` validates JSON-RPC 2.0 requests and posts them to the configured HTTP endpoint using the non-redirecting opener.
- Invoked by [[cli_entrypoint]] via `run_mcp_stdio`.
