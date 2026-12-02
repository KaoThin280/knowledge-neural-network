---
title: "Crypto, JWT & Secret Hashing"
category: "Module"
aliases: ["security.py", "JWT", "hash_password", "hash_secret"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Crypto, JWT & Secret Hashing

**Brief:** Password hashing/verification, SHA-256 secret hashing for opaque tokens/Key X, OTP generation, and HS256 JWT access token signing/decoding.
**Files:** `backend/src/knn/core/security.py`
**Symbols:** `hash_password`, `verify_password`, `hash_secret`, `generate_otp_code`, `generate_opaque_token`, `create_access_token`, `decode_access_token`

## Description
Implements `hash_password`, `verify_password`, `hash_secret`, `generate_otp_code`, `generate_opaque_token`, `create_access_token`, and `decode_access_token` in `backend/src/knn/core/security.py`.

## Implementation & Invariants
Ensures Key X MCP bearer tokens and refresh tokens are stored only as hashes in PostgreSQL.

## Links
- Outgoing `depends_on` -> [[Core_Settings_Secret_Loader|Core Settings & Secret Loader]]
- Outgoing `depends_on` -> [[Domain_Error_Hierarchy|Domain Error Hierarchy]]
- Incoming `calls` <- [[Identity_Auth_Service|Identity & Auth Service]]
- Incoming `calls` <- [[MCP_Access_Key_X_Authorization_Service|MCP Access & Key X Authorization Service]]
- Index: [[INDEX]]
