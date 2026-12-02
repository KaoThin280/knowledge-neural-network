---
title: "Identity & Auth Service"
category: "Module"
aliases: ["identity/service.py", "login_user", "register_user"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Identity & Auth Service

**Brief:** User registration, email OTP verification, password login, refresh token rotation, and admin bootstrap.
**Files:** `backend/src/knn/modules/identity/service.py`
**Symbols:** `register_user`, `verify_email`, `login_user`, `refresh_session`, `bootstrap_admin`, `_issue_otp`, `_verify_otp`

## Description
Implements `register_user`, `verify_email`, `login_user`, `refresh_session`, and `bootstrap_admin` in `backend/src/knn/modules/identity/service.py`, storing sessions in `auth_sessions` and OTPs in `email_otps`.

## Implementation & Invariants
Uses `core/security.py` for JWT/hashing and `infrastructure/email/smtp_mailer.py` for OTP emails.

## Links
- Outgoing `depends_on` -> [[Core_Settings_Secret_Loader|Core Settings & Secret Loader]]
- Outgoing `calls` -> [[Crypto_JWT_Secret_Hashing|Crypto, JWT & Secret Hashing]]
- Outgoing `calls` -> [[Text_Normalization_UUID_Guard|Text Normalization & UUID Guard]]
- Outgoing `calls` -> [[Redis_Cache_Repo_Invalidation|Redis Cache & Repo Invalidation]]
- Outgoing `calls` -> [[SMTP_OTP_Mailer|SMTP OTP Mailer]]
- Outgoing `writes_to` -> [[Table_users_user_profiles|Table: users & user_profiles]]
- Outgoing `writes_to` -> [[Table_auth_sessions_email_otps|Table: auth_sessions & email_otps]]
- Incoming `calls` <- [[HTTP_API_v1_Router_Body_Guardrails|HTTP API v1 Router & Body Guardrails]]
- Index: [[INDEX]]
