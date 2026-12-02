# REST (`/api/v1`) and MCP (`/mcp`) Contracts

Specification reference: [Specification v1.1 §10, §14](../product/sources/knowledge_neural_network_specification.md) and [ERROR_HANDLING.md](../engineering/ERROR_HANDLING.md).

The FastAPI adapter lives at `backend/src/knn/interfaces/http/api_v1.py`, with interactive Swagger documentation at `http://127.0.0.1:8000/docs` (in development mode). All errors return `{ "code", "error", "request_id" }` along with the `X-Request-ID` response header.

## Contents

- [REST API](#rest-api) and [MCP JSON-RPC](#mcp-json-rpc).
- [Connecting a Coding Agent with MCP](MCP_PROJECT_WORKFLOW.md) — issuing an MCP token, configuring four clients, three prompts, and five core tools.

<a id="rest-api"></a>

## 1. REST API `/api/v1`

| Group | Method & Path | Access | Purpose |
| ----- | ------------- | ------ | ------- |
| Health | `GET /api/v1/health` | Public | PostgreSQL, Redis, Google OAuth2, and `dev_otp` status |
| Auth | `POST /api/v1/auth/register`, `verify-email`, `login`, `token`, `refresh`, `logout` | Public / Auth | Registration, email OTP, JWT + OAuth2 Bearer, refresh rotation, logout revoking `jti` in Redis |
| Auth | `POST /api/v1/auth/forgot-password`, `reset-password`, `change-password/request-otp`, `change-password` | Public / Auth | Password reset and change via OTP (revokes other sessions) |
| OAuth2 | `GET /api/v1/auth/oauth/google/login`, `callback` | Public | Google OAuth 2.0 (configured via `.env`, state stored in Redis) |
| Profile | `GET/PATCH /api/v1/users/me` | Auth | User profile (`username`, `gender`, `bio`, `gender_public`) |
| Community | `GET /api/v1/community/repositories` | Guest / Auth | List of `public` repositories with `upvotes` (Redis cached) |
| Community | `GET/PUT/DELETE /api/v1/repositories/{id}/vote`, `POST .../reports` | Auth | One-way upvote (`value=1`) / unvote (blocks self-voting), report public repositories |
| Community | `GET /api/v1/reviews`, `PUT/DELETE /api/v1/reviews/me` | Public / Auth | 1–5 star application reviews with comments |
| Prefs | `GET/PUT /api/v1/repositories/{id}/preferences` | Auth | Persist `view_mode`, `float_settings`, and `layout_json` in `user_view_preferences` |
| Repo | `GET/POST /api/v1/repositories`, `PUT/DELETE /api/v1/repositories/{id}`, `POST .../clone` | Owner / Admin (sample repos) | Repository CRUD, toggle `private`/`public`, `home_node_id`, atomic clone (BR-01) |
| Graph | `GET /api/v1/repositories/{id}/snapshot`, `GET .../nodes/search`, `GET .../nodes/{nid}`, `GET .../nodes/{nid}/neighbors` | Owner / Public | 2D/3D snapshot (Redis cached), search by name/alias/brief/category, 1–2 hop neighbors |
| Graph | `POST .../nodes`, `PUT/DELETE .../nodes/{nid}`, `POST .../nodes/{nid}/auto-link`, `POST .../unlink`, `POST .../nodes/delete-by-category` | Owner / Admin (sample repos) | Node CRUD (aliases, sections, N-N categories, manual edges, `new(...)` create & link, `[[Node]]`, auto-link, reconnect delete, delete by category, quota enforcement, optimistic `version` 409) |
| Categories | `GET/POST /api/v1/repositories/{id}/categories`, `PATCH/DELETE .../categories/{cid}` | Owner / Public (read) | Independent category management (deleting a category does not delete nodes) |
| Import/Export | `GET /api/v1/repositories/{id}/export`, `POST .../import`, `POST .../import/csv` | Owner / Public (export) | Secret-free JSON v1.0 export; JSON/CSV import with `dry_run` preview + atomic commit + `import_jobs` |
| AI Models | `GET /api/v1/ai/models` | Auth | Available LLM models, `thinking_levels` (`none`/`low`/`medium`/`high`), and remaining daily quota |
| AI Sessions | `GET/POST /api/v1/repositories/{id}/ai/conversations`, `GET/PATCH/DELETE /api/v1/ai/conversations/{cid}` | Read-access (session owner) | Manage AI chat sessions (create, rename `<=120` chars, update `model_key`/`thinking_level`, inspect history & token/credit totals, delete) |
| AI Chat | `POST /api/v1/repositories/{id}/ai/chat` | Read-access | Multi-turn graph-grounded AI Agent (`get_center_and_neighbors` & `create_node` proposal flow BR-17), token & `cost_credits` accounting, daily quota enforcement (`429 quota_exceeded`), `grounded_local` fallback |
| Proposals | `GET/POST .../proposals`, `POST .../proposals/{pid}/approve`, `reject` | Owner / Admin (sample repos) | Change proposal workflow (`change_proposals`), `base_versions` check, write only after owner approval (BR-17) |
| MCP Auth | `GET/POST /api/v1/mcp/authorizations`, `PATCH/DELETE /api/v1/mcp/authorizations/{aid}` | Auth | Issue, list, update, and revoke MCP tokens scoped by `repository_id` and `scopes` |
| Admin | `GET/POST /api/v1/admin/statistics(/refresh)`, `GET/PATCH /api/v1/admin/users`, `POST .../sample-repositories`, `GET/PATCH .../reports`, `GET .../audit-logs`, `GET .../import-jobs` | `admin` / `system_admin` | `admin_statistics`, lock/unlock users, create sample repos, resolve reports (including hiding repos), inspect `audit_logs` & `import_jobs` |

<a id="mcp-json-rpc"></a>

## 2. MCP JSON-RPC 2.0 (`POST /mcp`)

Send your MCP token in the `Authorization: Bearer <mcp_token>` header (optional in Local Mode when `mcp.auth_mode = "none"`). Use `initialize` to inspect capabilities, `tools/list` and `tools/call` for tools, and `prompts/list` and `prompts/get` for prompts.

- **Tool Profiles (`compact` default vs `full`):** `POST /mcp` defaults to the **`compact` profile** (6 core tools: `get_project_digest`, `search_nodes`, `get_node`, `analyze_change_impact`, `sync_project_delta`, `ingest_project_blueprint`; 4 tools for read-only Key X) and returns compact Markdown in `content[0].text` while omitting raw `structuredContent` JSON to minimize LLM token overhead. Opt in to all 24 tools or structured JSON via `?profile=full&structured=true` or headers `X-KNN-MCP-Profile: full` / `X-KNN-MCP-Structured: true` (`tools/call` always dispatches all 24 handlers).
- **Code Anchor Drift Metadata:** Node `metadata` supports `node_type`, `files`, `symbols`, `endpoints`, `commit_sha`, `file_hashes` (16-char CRLF-normalized SHA-256 map), and `last_synced_at`. REST drift checking is exposed at `POST /api/v1/repositories/{id}/drift`.
- Graph mutations return either a proposal or a committed revision depending on `approval_mode` and token scopes.

- [Project Workflow and JSON-RPC Examples](MCP_PROJECT_WORKFLOW.md)
- [MCP Token Lifecycle, Scopes, and Repository Binding](../modules/mcp_access/README.md)

Read tools include `get_repository` (`repository:read`), `search_nodes`, `get_node` (`node:read`), `get_neighbors`, `get_graph_context`, `get_project_digest`, and `analyze_change_impact` (`graph:read`). Legacy compatibility aliases `propose_node`, `propose_node_update`, and `propose_edge` remain supported. Call `tools/list` (with `?profile=full` if needed) for the complete live schema.
