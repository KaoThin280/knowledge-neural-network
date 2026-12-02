---
title: "Domain Error Hierarchy"
category: "Module"
aliases: ["errors.py", "AppError"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Domain Error Hierarchy

**Brief:** Unified structured domain exception AppError(status, code, message) translated cleanly into HTTP JSON errors and MCP JSON-RPC errors.
**Files:** `backend/src/knn/core/errors.py`
**Symbols:** `AppError`

## Description
Provides `AppError` in `backend/src/knn/core/errors.py` carrying HTTP status code, machine-readable error code (`validation_error`, `forbidden`, `not_found`, `conflict`), and human-readable message across all modules.

## Implementation & Invariants
Caught by `api_v1.py` middleware to emit structured REST error bodies and by MCP RPC error handling.

## Links
- Incoming `depends_on` <- [[Local_TOML_Configuration_Engine|Local TOML Configuration Engine]]
- Incoming `depends_on` <- [[Text_Normalization_UUID_Guard|Text Normalization & UUID Guard]]
- Incoming `depends_on` <- [[Crypto_JWT_Secret_Hashing|Crypto, JWT & Secret Hashing]]
- Index: [[INDEX]]
