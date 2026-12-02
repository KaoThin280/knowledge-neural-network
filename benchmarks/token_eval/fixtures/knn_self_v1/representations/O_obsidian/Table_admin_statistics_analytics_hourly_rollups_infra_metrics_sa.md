---
title: "Table: admin_statistics, analytics_hourly_rollups & infra_metrics_samples"
category: "Data Model"
aliases: ["admin_statistics", "analytics_hourly_rollups", "infra_metrics_samples"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Table: admin_statistics, analytics_hourly_rollups & infra_metrics_samples

**Brief:** Platform-wide counters, hourly search/usage rollups, and periodic VPS container/Postgres resource samples.
**Files:** `backend/migrations/001_baseline.sql`, `backend/migrations/004_merge_revisions_search_telemetry.sql`
**Symbols:** `admin_statistics`, `analytics_hourly_rollups`, `infra_metrics_samples`

## Description
Defined in `001_baseline.sql` and `004_merge_revisions_search_telemetry.sql` to support admin dashboards and VPS capacity alerts without heavy APM infrastructure.

## Implementation & Invariants
Populated by `modules/administration/monitoring.py` and queried by `modules/administration/service.py`.

## Links
- Incoming `reads_from` <- [[Admin_Governance_Analytics_Service|Admin Governance & Analytics Service]]
- Incoming `writes_to` <- [[Infrastructure_Container_Monitoring|Infrastructure & Container Monitoring]]
- Index: [[INDEX]]
