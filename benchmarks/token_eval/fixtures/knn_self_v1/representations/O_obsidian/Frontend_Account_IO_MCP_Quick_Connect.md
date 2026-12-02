---
title: "Frontend Account, IO & MCP Quick-Connect"
category: "API & Contract"
aliases: ["frontend/app/account_io.js", "frontend/app/markdown_renderer.js", "renderRichMarkdown"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Frontend Account, IO & MCP Quick-Connect

**Brief:** Import/export modals, Key X MCP Quick-Connect snippets (/mcp?profile=compact), Local Settings modal, and zero-innerHTML safe Markdown renderer.
**Files:** `frontend/app/account_io.js`, `frontend/app/markdown_renderer.js`
**Symbols:** `createImportExportController`, `createAccountModalController`, `createLocalSettingsModalController`, `renderRichMarkdown`, `sanitizeExternalUrl`

## Description
Combines `createImportExportController`, `createAccountModalController`, and `createLocalSettingsModalController` in `frontend/app/account_io.js` with `renderRichMarkdown`, `sanitizeExternalUrl`, and `buildLexiconMatcher` in `frontend/app/markdown_renderer.js`.

## Implementation & Invariants
Strict zero-`innerHTML` DOM construction prevents XSS on Vercel under strict CSP; MCP Quick-Connect defaults to compact profile.

## Links
- Outgoing `calls` -> [[Frontend_HTTP_API_Client|Frontend HTTP API Client]]
- Outgoing `enforces` -> [[Rule_Zero_innerHTML_Frontend_Audit_Secret_Redaction|Rule: Zero-innerHTML Frontend & Audit Secret Redaction]]
- Incoming `orchestrates` <- [[Frontend_Application_Shell|Frontend Application Shell]]
- Incoming `calls` <- [[Frontend_AI_Chat_Proposal_Panel|Frontend AI Chat & Proposal Panel]]
- Incoming `calls` <- [[Workflow_External_Key_X_Authorization_Auto_Binding|Workflow: External Key X Authorization & Auto-Binding]]
- Index: [[INDEX]]
