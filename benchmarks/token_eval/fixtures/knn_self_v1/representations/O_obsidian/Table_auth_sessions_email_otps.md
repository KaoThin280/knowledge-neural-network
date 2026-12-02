---
title: "Table: auth_sessions & email_otps"
category: "Data Model"
aliases: ["auth_sessions", "email_otps"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Table: auth_sessions & email_otps

**Brief:** Hashed refresh-token session records and time-limited email OTP verification challenges.
**Files:** `backend/migrations/001_baseline.sql`
**Symbols:** `auth_sessions`, `email_otps`

## Description
Defined in `backend/migrations/001_baseline.sql`. Supports revocable refresh sessions and hashed one-time verification codes.

## Implementation & Invariants
Managed exclusively by `modules/identity/service.py`.

## Links
- Incoming `writes_to` <- [[Identity_Auth_Service|Identity & Auth Service]]
- Index: [[INDEX]]
