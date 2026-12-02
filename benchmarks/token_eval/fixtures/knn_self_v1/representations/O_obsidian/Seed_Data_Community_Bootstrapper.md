---
title: "Seed Data & Community Bootstrapper"
category: "Module"
aliases: ["knowledge_orbit", "seed_community_repos.py"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Seed Data & Community Bootstrapper

**Brief:** Sample Knowledge Orbit graph seed and CLI script for bootstrapping public demo repositories.
**Files:** `backend/seeds/knowledge_orbit.py`, `backend/seeds/knowledge_orbit.sql`, `scripts/seed_community_repos.py`
**Symbols:** `knowledge_orbit`, `seed_community_repos`

## Description
Provides sample repository data in `backend/seeds/knowledge_orbit.py` and `backend/seeds/knowledge_orbit.sql`, plus `scripts/seed_community_repos.py` for seeding public demo graphs.

## Implementation & Invariants
Used during fresh local or staging setup to populate an example knowledge graph.

## Links
- Outgoing `calls` -> [[Repository_Lifecycle_Quota_Service|Repository Lifecycle & Quota Service]]
- Outgoing `calls` -> [[Graph_Import_Blueprint_Merge_Service|Graph Import & Blueprint Merge Service]]
- Index: [[INDEX]]
