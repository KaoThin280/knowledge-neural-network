---
title: "Table: users & user_profiles"
category: "Data Model"
aliases: ["users", "user_profiles", "users_email_key"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Table: users & user_profiles

**Brief:** Core account credentials, role flags, and public profile metadata with case-insensitive unique email and username indexes.
**Files:** `backend/migrations/001_baseline.sql`
**Symbols:** `users`, `user_profiles`, `users_email_key`, `user_profiles_username_key`

## Description
Defined in `backend/migrations/001_baseline.sql`. `users` stores account state, password hash, and admin role; `user_profiles` stores display name and username indexed by `users_email_key` and `user_profiles_username_key`.

## Implementation & Invariants
Referenced by `auth_sessions`, `repositories`, `mcp_authorizations`, `change_proposals`, and `audit_logs`.

## Links
- Incoming `writes_to` <- [[Identity_Auth_Service|Identity & Auth Service]]
- Incoming `writes_to` <- [[Admin_Governance_Analytics_Service|Admin Governance & Analytics Service]]
- Index: [[INDEX]]
