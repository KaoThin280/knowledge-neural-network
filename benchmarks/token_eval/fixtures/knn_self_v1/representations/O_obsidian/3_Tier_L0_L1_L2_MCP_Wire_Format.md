---
title: "3-Tier L0/L1/L2 MCP Wire Format"
category: "Architecture"
aliases: ["L0 L1 L2", "Compact Markdown Wire", "Token Budget Trimming"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# 3-Tier L0/L1/L2 MCP Wire Format

**Brief:** Progressive Markdown serialization (L0 knowledge map, L1 context/search, L2 node card) with [[Node Name]] links, token-budget trimming, and compact profile omitting structuredContent.
**Files:** `backend/src/knn/interfaces/mcp/server.py`
**Symbols:** `format_knowledge_map_l0`, `format_context_l1`, `format_node_l2`, `_trim_to_token_budget`

## Description
Eliminates raw UUID and duplicate JSON bloat on MCP wire responses by formatting tool outputs into bounded Markdown tiers (`format_knowledge_map_l0`, `format_context_l1`, `format_node_l2`) trimmed via `_trim_to_token_budget`. In the default `compact` profile, `structuredContent` is omitted so LLM clients only pay for compact Markdown text.

## Implementation & Invariants
Callers needing legacy JSON envelopes can opt in via `?profile=full` or `?structured=true` / `X-KNN-MCP-Structured: true`.

## Links
- Incoming `enforces` <- [[KNN_System_Overview|KNN System Overview]]
- Incoming `implements` <- [[MCP_JSON_RPC_2_0_Server_Profile_Router|MCP JSON-RPC 2.0 Server & Profile Router]]
- Index: [[INDEX]]
