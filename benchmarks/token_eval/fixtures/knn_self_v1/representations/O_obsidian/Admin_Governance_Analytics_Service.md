---
title: "Admin Governance & Analytics Service"
category: "Module"
aliases: ["administration/service.py", "_require_admin", "get_live_overview"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Admin Governance & Analytics Service

**Brief:** Admin-gated user management, statistics rollups, moderation reports, audit log inspection, sample repo creation, and Prometheus metrics export.
**Files:** `backend/src/knn/modules/administration/service.py`
**Symbols:** `_require_admin`, `get_statistics`, `list_users`, `update_user`, `list_audit_logs`, `get_live_overview`, `get_prometheus_metrics`

## Description
Implements `_require_admin`, `get_statistics`, `refresh_statistics`, `list_users`, `update_user`, `create_sample_repo`, `list_reports`, `update_report`, `list_audit_logs`, `get_live_overview`, `get_analytics`, `get_infrastructure_history`, and `get_prometheus_metrics` in `backend/src/knn/modules/administration/service.py`.

## Implementation & Invariants
Calls `cache.invalidate_repo` when modifying repositories/samples and delegates telemetry collection to `monitoring.py`.

## Links
- Outgoing `calls` -> [[Repository_Lifecycle_Quota_Service|Repository Lifecycle & Quota Service]]
- Outgoing `calls` -> [[Infrastructure_Container_Monitoring|Infrastructure & Container Monitoring]]
- Outgoing `calls` -> [[Redis_Cache_Repo_Invalidation|Redis Cache & Repo Invalidation]]
- Outgoing `writes_to` -> [[Table_users_user_profiles|Table: users & user_profiles]]
- Outgoing `reads_from` -> [[Table_audit_logs_import_jobs_reports|Table: audit_logs, import_jobs & reports]]
- Outgoing `reads_from` -> [[Table_admin_statistics_analytics_hourly_rollups_infra_metrics_sa|Table: admin_statistics, analytics_hourly_rollups & infra_metrics_samples]]
- Incoming `calls` <- [[HTTP_API_v1_Router_Body_Guardrails|HTTP API v1 Router & Body Guardrails]]
- Index: [[INDEX]]
