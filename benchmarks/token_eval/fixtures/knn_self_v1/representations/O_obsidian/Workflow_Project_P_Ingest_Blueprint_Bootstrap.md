---
title: "Workflow: Project P Ingest & Blueprint Bootstrap"
category: "Workflow"
aliases: ["ingest-project", "Project P Ingest"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Workflow: Project P Ingest & Blueprint Bootstrap

**Brief:** Two-stage project onboarding: deterministic `knn scan` (0 LLM tokens) extracts modules, symbols, directed edges, and file hashes, followed by `ingest_project_blueprint`.
**Files:** `cli/knn_cli/bridge.py`, `backend/src/knn/interfaces/mcp/server.py`, `backend/src/knn/modules/import_export/service.py`
**Symbols:** `scan_directory`, `_tool_ingest_project_blueprint`, `ingest_project_blueprint`

## Description
Bootstraps a repository into KNN across `cli/knn_cli/bridge.py:scan_directory` -> MCP `ingest_project_blueprint` -> `import_export/service.py:ingest_project_blueprint`, creating the 7 canonical categories and auto-binding unbound Key X authorizations.

## Implementation & Invariants
Eliminates cold-start LLM crawling cost for structural dependencies while allowing optional targeted LLM enrichment of architectural rules.

## Links
- Outgoing `calls` -> [[CLI_Stdio_Bridge_Zero_LLM_Scanner|CLI Stdio Bridge & Zero-LLM Scanner]]
- Outgoing `calls` -> [[MCP_Mutation_Project_Sync_Tools|MCP Mutation & Project Sync Tools]]
- Outgoing `calls` -> [[Graph_Import_Blueprint_Merge_Service|Graph Import & Blueprint Merge Service]]
- Index: [[INDEX]]
