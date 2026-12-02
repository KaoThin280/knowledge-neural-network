---
title: "Infrastructure & Container Monitoring"
category: "Module"
aliases: ["monitoring.py", "collect_system_metrics", "assess_capacity"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Infrastructure & Container Monitoring

**Brief:** Collects host cgroup v2 CPU/RAM, Docker container stats (via read-only docker-proxy), PostgreSQL metrics, capacity assessments, and webhook/email alerts.
**Files:** `backend/src/knn/modules/administration/monitoring.py`
**Symbols:** `collect_docker_containers`, `collect_system_metrics`, `assess_capacity`, `evaluate_alerts`, `persist_infra_sample`

## Description
Implements `collect_docker_containers`, `collect_system_metrics`, `assess_capacity`, `evaluate_alerts`, `dispatch_alerts_if_needed`, and `persist_infra_sample` in `backend/src/knn/modules/administration/monitoring.py`.

## Implementation & Invariants
Persists periodic telemetry into `infra_metrics_samples` to monitor AWS VPS 2 vCPU / 4 GB RAM headroom.

## Links
- Outgoing `calls` -> [[PostgreSQL_Connection_Pool|PostgreSQL Connection Pool]]
- Outgoing `calls` -> [[Redis_Cache_Repo_Invalidation|Redis Cache & Repo Invalidation]]
- Outgoing `writes_to` -> [[Table_admin_statistics_analytics_hourly_rollups_infra_metrics_sa|Table: admin_statistics, analytics_hourly_rollups & infra_metrics_samples]]
- Incoming `calls` <- [[Admin_Governance_Analytics_Service|Admin Governance & Analytics Service]]
- Index: [[INDEX]]
