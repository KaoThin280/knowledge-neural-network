---
title: "Graph Import & Blueprint Merge Service"
category: "Module"
aliases: ["import_export/service.py", "merge_graph_batch", "ingest_project_blueprint"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Graph Import & Blueprint Merge Service

**Brief:** JSON v1.0 export/import, bulk graph merging (fail/skip/merge_append/overwrite), and Project P blueprint ingestion with auto-repo creation.
**Files:** `backend/src/knn/modules/import_export/service.py`
**Symbols:** `export_repository_json`, `import_repository_json`, `merge_graph_batch`, `ingest_project_blueprint`

## Description
Implements `export_repository_json`, `import_repository_json`, `merge_graph_batch`, and `ingest_project_blueprint` in `backend/src/knn/modules/import_export/service.py`. Supports `dry_run` preview, directed edge normalization, auto-binding unbound Key X authorizations, and `cache.invalidate_repo`.

## Implementation & Invariants
Respects `KNN_MAX_IMPORT_BODY_BYTES` (10 MB) and node quotas (`<= 500` in Server Mode).

## Links
- Outgoing `calls` -> [[Repository_Lifecycle_Quota_Service|Repository Lifecycle & Quota Service]]
- Outgoing `calls` -> [[Knowledge_Graph_Node_CRUD|Knowledge Graph Node CRUD]]
- Outgoing `calls` -> [[Knowledge_Graph_Hybrid_Directed_Edges|Knowledge Graph Hybrid Directed Edges]]
- Outgoing `calls` -> [[MCP_Access_Key_X_Authorization_Service|MCP Access & Key X Authorization Service]]
- Outgoing `calls` -> [[Redis_Cache_Repo_Invalidation|Redis Cache & Repo Invalidation]]
- Outgoing `calls` -> [[Audit_Trail_Sanitizer|Audit Trail Sanitizer]]
- Outgoing `writes_to` -> [[Table_nodes_node_aliases|Table: nodes & node_aliases]]
- Outgoing `writes_to` -> [[Table_edges_Hybrid_Directed_Labeled|Table: edges (Hybrid Directed & Labeled)]]
- Incoming `calls` <- [[Tabular_CSV_XLSX_Importer|Tabular CSV & XLSX Importer]]
- Incoming `calls` <- [[Seed_Data_Community_Bootstrapper|Seed Data & Community Bootstrapper]]
- Incoming `calls` <- [[HTTP_API_v1_Router_Body_Guardrails|HTTP API v1 Router & Body Guardrails]]
- Incoming `calls` <- [[MCP_Mutation_Project_Sync_Tools|MCP Mutation & Project Sync Tools]]
- Incoming `calls` <- [[Workflow_Project_P_Ingest_Blueprint_Bootstrap|Workflow: Project P Ingest & Blueprint Bootstrap]]
- Index: [[INDEX]]
