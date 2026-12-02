---
title: "Rule: Zero-innerHTML Frontend & Audit Secret Redaction"
category: "Decision & Rule"
aliases: ["Zero-innerHTML Rule", "Secret Redaction Rule"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Rule: Zero-innerHTML Frontend & Audit Secret Redaction

**Brief:** Frontend renders all Markdown/UI strictly via DOM APIs (zero innerHTML, sanitized external URLs); backend redacts sensitive keys in audit_logs and local TOML API responses.
**Files:** `frontend/app/markdown_renderer.js`, `backend/src/knn/core/audit.py`, `backend/src/knn/core/local_config.py`
**Symbols:** `renderRichMarkdown`, `sanitizeExternalUrl`, `_is_sensitive_key`, `_sanitize_value`, `MASKED_SECRET`

## Description
Enforces XSS defense-in-depth in `frontend/app/markdown_renderer.js` (`renderRichMarkdown`, `sanitizeExternalUrl`) and secret hygiene in `backend/src/knn/core/audit.py` (`_is_sensitive_key`, `_sanitize_value`) and `local_config.py` (`MASKED_SECRET`).

## Implementation & Invariants
Prevents token exfiltration via Markdown injection, audit log dumps, or local settings endpoints.

## Links
- Incoming `enforces` <- [[Frontend_Account_IO_MCP_Quick_Connect|Frontend Account, IO & MCP Quick-Connect]]
- Index: [[INDEX]]
