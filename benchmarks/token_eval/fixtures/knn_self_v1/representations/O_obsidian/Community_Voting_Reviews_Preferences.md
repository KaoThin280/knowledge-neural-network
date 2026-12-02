---
title: "Community Voting, Reviews & Preferences"
category: "Module"
aliases: ["community/service.py", "vote_repository", "upsert_app_review"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Community Voting, Reviews & Preferences

**Brief:** Public repository upvote-only voting, application reviews, moderation reports, and per-user graph view preferences.
**Files:** `backend/src/knn/modules/community/service.py`
**Symbols:** `vote_repository`, `remove_vote`, `upsert_app_review`, `create_report`, `get_view_preferences`, `update_view_preferences`

## Description
Implements `vote_repository`, `remove_vote`, `get_repo_votes`, `upsert_app_review`, `delete_app_review`, `list_app_reviews`, `create_report`, `get_view_preferences`, and `update_view_preferences` in `backend/src/knn/modules/community/service.py`.

## Implementation & Invariants
Writes audit records for reports and respects Migration 002 upvote-only semantics.

## Links
- Outgoing `calls` -> [[Repository_Lifecycle_Quota_Service|Repository Lifecycle & Quota Service]]
- Outgoing `calls` -> [[Audit_Trail_Sanitizer|Audit Trail Sanitizer]]
- Outgoing `calls` -> [[Redis_Cache_Repo_Invalidation|Redis Cache & Repo Invalidation]]
- Outgoing `writes_to` -> [[Table_repository_votes_app_reviews_user_view_preferences|Table: repository_votes, app_reviews & user_view_preferences]]
- Outgoing `writes_to` -> [[Table_audit_logs_import_jobs_reports|Table: audit_logs, import_jobs & reports]]
- Incoming `calls` <- [[HTTP_API_v1_Router_Body_Guardrails|HTTP API v1 Router & Body Guardrails]]
- Index: [[INDEX]]
