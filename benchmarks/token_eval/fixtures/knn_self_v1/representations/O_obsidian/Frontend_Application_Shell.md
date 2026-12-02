---
title: "Frontend Application Shell"
category: "API & Contract"
aliases: ["frontend/app/app.js", "SPA Shell"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Frontend Application Shell

**Brief:** Main zero-build ES Module SPA coordinator wiring repository selection, node inspection, graph canvas, AI panel, and account modals.
**Files:** `frontend/app/app.js`
**Symbols:** `app`

## Description
Coordinates workspace state, navigation, search, node editing, and modal controllers in `frontend/app/app.js` without any bundler or framework runtime.

## Implementation & Invariants
Imports `api.js`, `graph.js`, `ai_panel.js`, `account_io.js`, and `markdown_renderer.js`.

## Links
- Outgoing `calls` -> [[Frontend_HTTP_API_Client|Frontend HTTP API Client]]
- Outgoing `orchestrates` -> [[Frontend_Interactive_Graph_Engine|Frontend Interactive Graph Engine]]
- Outgoing `orchestrates` -> [[Frontend_AI_Chat_Proposal_Panel|Frontend AI Chat & Proposal Panel]]
- Outgoing `orchestrates` -> [[Frontend_Account_IO_MCP_Quick_Connect|Frontend Account, IO & MCP Quick-Connect]]
- Incoming `serves` <- [[KNN_System_Overview|KNN System Overview]]
- Index: [[INDEX]]
