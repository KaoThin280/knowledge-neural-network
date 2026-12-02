---
title: "CI/CD & Architecture Quality Gates"
category: "Architecture"
aliases: ["GitHub Actions", "check_architecture.py", "check_docs.py"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# CI/CD & Architecture Quality Gates

**Brief:** Automated GitHub Actions workflows plus repository-local architecture boundary and Markdown documentation link validators.
**Files:** `.github/workflows/backend-ci.yml`, `.github/workflows/frontend-ci.yml`, `.github/workflows/security.yml`, `.github/workflows/deploy.yml`, `scripts/check_architecture.py`, `scripts/check_docs.py`
**Symbols:** `check_architecture`, `check_docs`

## Description
Enforces module boundary rules, Markdown link integrity, unit/integration tests, frontend HTTP smoke checks, and security checks across `.github/workflows/` and `scripts/`.

## Implementation & Invariants
Runs `scripts/check_docs.py` across Markdown files and skill headers, and `scripts/check_architecture.py` to enforce clean hexagonal layering (`interfaces -> modules -> infrastructure/core`).

## Links
- Incoming `depends_on` <- [[KNN_System_Overview|KNN System Overview]]
- Index: [[INDEX]]
