---
title: "MCP JSON-RPC 2.0 Server & Profile Router"
category: "API & Contract"
aliases: ["mcp/server.py", "handle_mcp_rpc", "TOOL_DEFINITIONS"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# MCP JSON-RPC 2.0 Server & Profile Router

**Brief:** MCP JSON-RPC 2.0 dispatcher supporting 24 handlers, compact (6-tool default, 4 read-only) vs full profiles, scope/repo guards, and built-in Project P prompts.
**Files:** `backend/src/knn/interfaces/mcp/server.py`
**Symbols:** `handle_mcp_rpc`, `TOOL_DEFINITIONS`, `PROMPT_DEFINITIONS`, `AUTO_OVERWRITE_MAX_NODES`, `_effective_auto_overwrite_max_nodes`, `_enforce_repo_scope`, `_check_tool_scope`

## Description
Implements `handle_mcp_rpc`, `TOOL_DEFINITIONS`, `PROMPT_DEFINITIONS`, `_enforce_repo_scope`, `_check_tool_scope`, and `_dispatch_mutation` in `backend/src/knn/interfaces/mcp/server.py`. Defaults to `compact` profile (6 core tools, ~600 schema tokens, omitting `structuredContent`) while keeping all 24 handlers callable via `tools/call` and stripping internal `requiredScope` keys from `tools/list`.

## Implementation & Invariants
Audits every tool invocation via `core/audit.py:write_audit`.

## Links
- Outgoing `orchestrates` -> [[MCP_Discovery_Retrieval_Tools|MCP Discovery & Retrieval Tools]]
- Outgoing `orchestrates` -> [[MCP_Impact_Path_Tools|MCP Impact & Path Tools]]
- Outgoing `orchestrates` -> [[MCP_Mutation_Project_Sync_Tools|MCP Mutation & Project Sync Tools]]
- Outgoing `calls` -> [[Audit_Trail_Sanitizer|Audit Trail Sanitizer]]
- Outgoing `depends_on` -> [[Local_TOML_Configuration_Engine|Local TOML Configuration Engine]]
- Outgoing `implements` -> [[3_Tier_L0_L1_L2_MCP_Wire_Format|3-Tier L0/L1/L2 MCP Wire Format]]
- Outgoing `implements` -> [[Dual_Mode_Mutation_Router|Dual-Mode Mutation Router]]
- Outgoing `enforces` -> [[Rule_BR_17_Dual_Mode_Mutation_Auto_Overwrite_Guardrail|Rule: BR-17 Dual-Mode Mutation & Auto-Overwrite Guardrail]]
- Outgoing `enforces` -> [[Rule_MCP_Compact_Profile_Default_No_structuredContent_Bloat|Rule: MCP Compact Profile Default & No structuredContent Bloat]]
- Outgoing `enforces` -> [[Rule_Key_X_Scope_Enforcement_Credential_Redirect_Guard|Rule: Key X Scope Enforcement & Credential Redirect Guard]]
- Incoming `serves` <- [[KNN_System_Overview|KNN System Overview]]
- Incoming `calls` <- [[CLI_Stdio_Bridge_Zero_LLM_Scanner|CLI Stdio Bridge & Zero-LLM Scanner]]
- Incoming `calls` <- [[HTTP_API_v1_Router_Body_Guardrails|HTTP API v1 Router & Body Guardrails]]
- Incoming `calls` <- [[Workflow_External_Key_X_Authorization_Auto_Binding|Workflow: External Key X Authorization & Auto-Binding]]
- Incoming `calls` <- [[Token_Evaluation_Benchmark_Suite|Token Evaluation Benchmark Suite]]
- Index: [[INDEX]]
