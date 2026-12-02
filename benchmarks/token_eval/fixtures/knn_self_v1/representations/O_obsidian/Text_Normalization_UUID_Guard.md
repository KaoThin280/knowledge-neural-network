---
title: "Text Normalization & UUID Guard"
category: "Module"
aliases: ["normalization.py", "normalize_text", "parse_uuid"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Text Normalization & UUID Guard

**Brief:** Unicode NFC/casefold text normalization, strict UUID validation, length-bounded text validation, and boundary-safe term matching for auto-linking.
**Files:** `backend/src/knn/core/normalization.py`
**Symbols:** `normalize_text`, `parse_uuid`, `validate_text`, `match_term_in_text`

## Description
Implements `normalize_text`, `parse_uuid`, `validate_text`, and `match_term_in_text` in `backend/src/knn/core/normalization.py` to keep node/alias/category matching consistent across Vietnamese and English text.

## Implementation & Invariants
Used across graph CRUD, alias resolution, search, import/export, MCP access, and AI chat grounding.

## Links
- Outgoing `depends_on` -> [[Domain_Error_Hierarchy|Domain Error Hierarchy]]
- Incoming `calls` <- [[Identity_Auth_Service|Identity & Auth Service]]
- Incoming `calls` <- [[Repository_Lifecycle_Quota_Service|Repository Lifecycle & Quota Service]]
- Incoming `calls` <- [[Knowledge_Graph_Node_CRUD|Knowledge Graph Node CRUD]]
- Incoming `calls` <- [[Knowledge_Graph_Node_Resolution_Auto_Link|Knowledge Graph Node Resolution & Auto-Link]]
- Incoming `calls` <- [[Knowledge_Graph_Weighted_Search_Engine|Knowledge Graph Weighted Search Engine]]
- Index: [[INDEX]]
