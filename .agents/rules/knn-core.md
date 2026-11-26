---
trigger: always_on
description: Core working rules for Knowledge Neural Network across all tasks.
---

# Knowledge Neural Network — Core Rules

1. **Language:** Always chat with the user and write project documentation in Vietnamese. Write code identifiers and code comments in English, commenting **only** critical logic (concurrency locks, invariants, non-obvious edge cases) or configurable values.
2. **Source of truth:** Read `docs/development/CURRENT_STATE.md` and relevant sections of `docs/product/sources/knowledge_neural_network_specification.md` before changing code or contracts.
3. **Pragmatic security:** Enforce server-side ownership, private/public isolation, parameterized SQL, Markdown sanitization, AI/MCP proposal approval, and no secrets in Git/logs. Do not add heavy compliance or unnecessary local-dev security friction.
4. **Modular Monolith:** HTTP and MCP adapters must call shared application services; never duplicate business rules or quota logic in route/tool handlers.
5. **Usage-limit resilience:** For multi-step tasks, create/update `docs/development/handoffs/<task-id>.md` using `.agents/skills/resume-task/SKILL.md` before major edits and after each verified milestone.
6. **Mandatory closure:** After completing any meaningful task, update `docs/development/CURRENT_STATE.md` and `docs/development/CHANGELOG.md`, run relevant verification commands, and report concisely in Vietnamese with testing instructions.
