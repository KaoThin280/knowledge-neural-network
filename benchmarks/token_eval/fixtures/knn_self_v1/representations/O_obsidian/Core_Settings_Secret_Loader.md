---
title: "Core Settings & Secret Loader"
category: "Module"
aliases: ["config.py", "Settings", "_read_db_password"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Core Settings & Secret Loader

**Brief:** Centralized frozen Settings loaded from environment variables, reading DB password from KNN_DB_PASSWORD_FILE with PGPASSWORD fallback, plus quota and MCP profile defaults.
**Files:** `backend/src/knn/core/config.py`
**Symbols:** `Settings`, `_bool_env`, `_read_db_password`, `load_llm_runtime_config`, `validate_production_settings`, `load_settings`, `settings`

## Description
Defines immutable `Settings` via `load_settings()` in `backend/src/knn/core/config.py`. Reads PostgreSQL secret from `KNN_DB_PASSWORD_FILE` (default `/run/secrets/app_db_password`) falling back to `PGPASSWORD` via `_read_db_password`, parses LLM runtime configs (`load_llm_runtime_config`), validates production invariants (`validate_production_settings`), and sets Server Mode defaults (`KNN_NODE_QUOTA=500`, `KNN_MAX_IMPORT_BODY_BYTES=10485760`, `KNN_MAX_MCP_BODY_BYTES=2097152`, `KNN_MCP_DEFAULT_PROFILE=compact`).

## Implementation & Invariants
Exported singleton `settings` is imported by database, cache, security, MCP server, HTTP API, and all domain services.

## Links
- Incoming `depends_on` <- [[Local_TOML_Configuration_Engine|Local TOML Configuration Engine]]
- Incoming `depends_on` <- [[Crypto_JWT_Secret_Hashing|Crypto, JWT & Secret Hashing]]
- Incoming `depends_on` <- [[PostgreSQL_Connection_Pool|PostgreSQL Connection Pool]]
- Incoming `depends_on` <- [[Redis_Cache_Repo_Invalidation|Redis Cache & Repo Invalidation]]
- Incoming `depends_on` <- [[SMTP_OTP_Mailer|SMTP OTP Mailer]]
- Incoming `depends_on` <- [[Identity_Auth_Service|Identity & Auth Service]]
- Incoming `depends_on` <- [[Repository_Lifecycle_Quota_Service|Repository Lifecycle & Quota Service]]
- Incoming `depends_on` <- [[AI_Assistant_Proposal_Workflow_Service|AI Assistant & Proposal Workflow Service]]
- Incoming `depends_on` <- [[HTTP_API_v1_Router_Body_Guardrails|HTTP API v1 Router & Body Guardrails]]
- Index: [[INDEX]]
