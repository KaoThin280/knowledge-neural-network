---
title: "KNN System Overview"
category: "Architecture"
aliases: ["Home", "Knowledge Neural Network", "Project Root"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# KNN System Overview

**Brief:** Open-source Knowledge Neural Network (KNN) platform combining FastAPI REST/MCP backend, PostgreSQL 16 + Redis, CLI stdio bridge/scanner, and zero-build ES Module frontend.
**Files:** `README.md`, `pyproject.toml`
**Symbols:** `knn`, `KNN_MODE`

## Description
Root architectural hub for Knowledge Neural Network (KNN), supporting both split cloud deployment (Vercel static frontend + AWS VPS Docker backend) and zero-friction Local Personal Mode (`KNN_MODE=local`). Repositories are capped at <= 500 nodes in Server Mode for predictable low-RAM VPS operation.

## Implementation & Invariants
Connects HTTP API v1, MCP JSON-RPC 2.0 server (compact 6-tool default profile), PostgreSQL 16 weighted FTS/trigram + directed graph store, Redis repository-scoped cache, stdlib CLI scanner (`knn scan`), and zero-build ES Module SPA.

## Links
- Outgoing `orchestrates` -> [[Split_Deployment_Topology_Vercel_AWS_VPS|Split Deployment Topology (Vercel + AWS VPS)]]
- Outgoing `orchestrates` -> [[Local_Personal_Mode_Runtime|Local Personal Mode Runtime]]
- Outgoing `enforces` -> [[3_Tier_L0_L1_L2_MCP_Wire_Format|3-Tier L0/L1/L2 MCP Wire Format]]
- Outgoing `enforces` -> [[Dual_Mode_Mutation_Router|Dual-Mode Mutation Router]]
- Outgoing `depends_on` -> [[CI_CD_Architecture_Quality_Gates|CI/CD & Architecture Quality Gates]]
- Outgoing `serves` -> [[HTTP_API_v1_Router_Body_Guardrails|HTTP API v1 Router & Body Guardrails]]
- Outgoing `serves` -> [[MCP_JSON_RPC_2_0_Server_Profile_Router|MCP JSON-RPC 2.0 Server & Profile Router]]
- Outgoing `serves` -> [[Frontend_Application_Shell|Frontend Application Shell]]
- Outgoing `serves` -> [[CLI_Entrypoint_Subcommands|CLI Entrypoint & Subcommands]]
- Index: [[INDEX]]
