---
title: "Table: audit_logs, import_jobs & reports"
category: "Data Model"
aliases: ["audit_logs", "import_jobs", "reports"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Table: audit_logs, import_jobs & reports

**Brief:** Sanitized security/MCP audit trail, bulk import job records, and community abuse reports.
**Files:** `backend/migrations/001_baseline.sql`
**Symbols:** `audit_logs`, `import_jobs`, `reports`

## Description
Defined in `backend/migrations/001_baseline.sql`. `audit_logs` records actor, action, source (`rest`/`mcp`), result, request_id, and redacted metadata.

## Implementation & Invariants
Written via `core/audit.py:write_audit` and queried by `modules/administration/service.py`.

## Links
- Incoming `writes_to` <- [[Audit_Trail_Sanitizer|Audit Trail Sanitizer]]
- Incoming `writes_to` <- [[Tabular_CSV_XLSX_Importer|Tabular CSV & XLSX Importer]]
- Incoming `writes_to` <- [[Community_Voting_Reviews_Preferences|Community Voting, Reviews & Preferences]]
- Incoming `reads_from` <- [[Admin_Governance_Analytics_Service|Admin Governance & Analytics Service]]
- Index: [[INDEX]]
