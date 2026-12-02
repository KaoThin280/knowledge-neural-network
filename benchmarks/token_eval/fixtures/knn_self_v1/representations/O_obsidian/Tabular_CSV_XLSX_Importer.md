---
title: "Tabular CSV & XLSX Importer"
category: "Module"
aliases: ["import_repository_csv", "import_repository_xlsx", "_validate_xlsx_zip_guard"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Tabular CSV & XLSX Importer

**Brief:** Delimiter-sniffed CSV and zip-bomb-guarded multi-sheet XLSX graph importers writing import_jobs records.
**Files:** `backend/src/knn/modules/import_export/service.py`
**Symbols:** `import_repository_csv`, `import_repository_xlsx`, `_detect_csv_delimiter`, `_validate_xlsx_zip_guard`, `_parse_multisheet_xlsx`

## Description
Implements `import_repository_csv`, `import_repository_xlsx`, `_detect_csv_delimiter`, `_validate_xlsx_zip_guard`, and `_parse_multisheet_xlsx` in `backend/src/knn/modules/import_export/service.py`.

## Implementation & Invariants
Guards against oversized/malicious ZIP entries before parsing workbook sheets into graph batches.

## Links
- Outgoing `calls` -> [[Graph_Import_Blueprint_Merge_Service|Graph Import & Blueprint Merge Service]]
- Outgoing `writes_to` -> [[Table_audit_logs_import_jobs_reports|Table: audit_logs, import_jobs & reports]]
- Incoming `calls` <- [[HTTP_API_v1_Router_Body_Guardrails|HTTP API v1 Router & Body Guardrails]]
- Index: [[INDEX]]
