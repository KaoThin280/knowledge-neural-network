---
title: "Frontend HTTP API Client"
category: "API & Contract"
aliases: ["frontend/app/api.js", "API_BASE"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Frontend HTTP API Client

**Brief:** Zero-build ES Module REST client resolving API_BASE from meta/window config with JWT bearer headers and token refresh.
**Files:** `frontend/app/api.js`
**Symbols:** `API_BASE`, `api`, `getAccessToken`, `getRefreshToken`, `setTokens`, `clearTokens`, `consumeOAuthFragment`

## Description
Implements `API_BASE`, `api`, `getAccessToken`, `getRefreshToken`, `setTokens`, `clearTokens`, and `consumeOAuthFragment` in `frontend/app/api.js` for the Vercel-hosted static frontend.

## Implementation & Invariants
Connects the Vercel static UI to the AWS VPS FastAPI `/api/v1/*` endpoints.

## Links
- Outgoing `calls` -> [[HTTP_API_v1_Router_Body_Guardrails|HTTP API v1 Router & Body Guardrails]]
- Incoming `calls` <- [[Frontend_Application_Shell|Frontend Application Shell]]
- Incoming `calls` <- [[Frontend_Interactive_Graph_Engine|Frontend Interactive Graph Engine]]
- Incoming `calls` <- [[Frontend_AI_Chat_Proposal_Panel|Frontend AI Chat & Proposal Panel]]
- Incoming `calls` <- [[Frontend_Account_IO_MCP_Quick_Connect|Frontend Account, IO & MCP Quick-Connect]]
- Index: [[INDEX]]
