---
title: "SMTP OTP Mailer"
category: "Module"
aliases: ["smtp_mailer.py", "send_otp_email"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# SMTP OTP Mailer

**Brief:** Transactional SMTP email sender for registration verification and password-reset OTP codes.
**Files:** `backend/src/knn/infrastructure/email/smtp_mailer.py`
**Symbols:** `send_otp_email`

## Description
Implements `send_otp_email` in `backend/src/knn/infrastructure/email/smtp_mailer.py` using SMTP configuration from `Settings`.

## Implementation & Invariants
Called exclusively by `modules/identity/service.py` when issuing email OTPs.

## Links
- Outgoing `depends_on` -> [[Core_Settings_Secret_Loader|Core Settings & Secret Loader]]
- Incoming `calls` <- [[Identity_Auth_Service|Identity & Auth Service]]
- Index: [[INDEX]]
