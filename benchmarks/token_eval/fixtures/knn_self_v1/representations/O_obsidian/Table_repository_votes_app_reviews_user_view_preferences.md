---
title: "Table: repository_votes, app_reviews & user_view_preferences"
category: "Data Model"
aliases: ["repository_votes", "app_reviews", "user_view_preferences"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Table: repository_votes, app_reviews & user_view_preferences

**Brief:** Upvote-only public repository votes (Migration 002), user app reviews, and saved graph layout preferences.
**Files:** `backend/migrations/001_baseline.sql`, `backend/migrations/002_upvote_only.sql`
**Symbols:** `repository_votes`, `app_reviews`, `user_view_preferences`

## Description
Defined in `001_baseline.sql` and refined in `002_upvote_only.sql` to enforce upvote-only repository voting.

## Implementation & Invariants
Managed by `modules/community/service.py`.

## Links
- Incoming `reads_from` <- [[Repository_Lifecycle_Quota_Service|Repository Lifecycle & Quota Service]]
- Incoming `writes_to` <- [[Community_Voting_Reviews_Preferences|Community Voting, Reviews & Preferences]]
- Index: [[INDEX]]
