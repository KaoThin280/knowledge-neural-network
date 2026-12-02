---
title: "Frontend AI Chat & Proposal Panel"
category: "API & Contract"
aliases: ["frontend/app/ai_panel.js", "createAiPanel"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Frontend AI Chat & Proposal Panel

**Brief:** In-app AI chat interface with graph-grounded citations and 1-click BR-17 change proposal approval/rejection.
**Files:** `frontend/app/ai_panel.js`
**Symbols:** `createAiPanel`

## Description
Implements `createAiPanel` in `frontend/app/ai_panel.js`, rendering grounded responses via `markdown_renderer.js` and managing pending `change_proposals`.

## Implementation & Invariants
Communicates with `/api/v1/repositories/{id}/ai/*` and proposal endpoints via `api.js`.

## Links
- Outgoing `calls` -> [[Frontend_HTTP_API_Client|Frontend HTTP API Client]]
- Outgoing `calls` -> [[Frontend_Account_IO_MCP_Quick_Connect|Frontend Account, IO & MCP Quick-Connect]]
- Incoming `orchestrates` <- [[Frontend_Application_Shell|Frontend Application Shell]]
- Index: [[INDEX]]
