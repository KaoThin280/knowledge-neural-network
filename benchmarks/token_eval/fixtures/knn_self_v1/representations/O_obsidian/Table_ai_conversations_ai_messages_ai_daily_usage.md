---
title: "Table: ai_conversations, ai_messages & ai_daily_usage"
category: "Data Model"
aliases: ["ai_conversations", "ai_messages", "ai_daily_usage"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Table: ai_conversations, ai_messages & ai_daily_usage

**Brief:** In-app AI chat history and per-user daily token/request usage counters.
**Files:** `backend/migrations/001_baseline.sql`, `backend/migrations/003_ai_agent_sessions_usage.sql`
**Symbols:** `ai_conversations`, `ai_messages`, `ai_daily_usage`

## Description
Defined in `001_baseline.sql` and `003_ai_agent_sessions_usage.sql`. Tracks conversation threads, messages with tool citations, and daily quota usage.

## Implementation & Invariants
Managed by `modules/ai/service.py`.

## Links
- Incoming `writes_to` <- [[AI_Assistant_Proposal_Workflow_Service|AI Assistant & Proposal Workflow Service]]
- Index: [[INDEX]]
