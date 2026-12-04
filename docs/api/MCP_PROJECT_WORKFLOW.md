# Connecting a Coding Agent to a Project Knowledge Graph

This guide walks through connecting local AI coding agents (**Antigravity, Claude Code, Cursor, Codex**) to a Knowledge Neural Network project graph — whether running **locally on `127.0.0.1`** or hosted on a **private remote VPS (`https://api.yourdomain.com/mcp`)** (Scenario B). After ingestion, your coding agent can query which files impact which nodes, sync code changes back to the graph, and locate revisions for rollback.

## Local vs. Remote Private VPS Connection (Scenario B)

| Setting | Local Mode (`KNN_MODE=local`) | Remote Private VPS (`KNN_MODE=server`) |
| --- | --- | --- |
| **MCP Endpoint** | `http://127.0.0.1:8000/mcp` | `https://api.yourdomain.com/mcp` (or your Tailscale HTTPS URL) |
| **Authentication** | Optional (`auth_mode = "none"` by default in `.knn/knn.local.toml`) | **Required:** Repo-scoped **Key X** (`Authorization: Bearer <KEY_X>`) |
| **MCP Profile Header** | `X-KNN-MCP-Profile: compact` *(server default: 6 core tools)* | `X-KNN-MCP-Profile: compact` *(6 core tools, or 4 tools for read-only Key X)* |
| **Stdio Bridge** | `knn mcp --url http://127.0.0.1:8000/mcp` | `knn mcp --url https://api.yourdomain.com/mcp --profile compact` (uses `$KNN_MCP_TOKEN`) |
| **Windows Fallback** | `$env:PYTHONPATH="cli"; py -3.11 -m knn_cli.main mcp` | `$env:PYTHONPATH="cli"; py -3.11 -m knn_cli.main mcp --url https://api.yourdomain.com/mcp` |

### Connecting a Private Remote Repository (End-to-End Flow)

1. **Create a private repository** on your personal VPS Web UI (`visibility: "private"`).
2. **Issue a repo-scoped Key X** in **Account -> MCP Token**: bind it directly to that specific private repository (`repository_id`), choose `approval_mode: "auto"` (direct writes) or `"review"` (owner-approved proposals), and save the token in your local environment variable `KNN_MCP_TOKEN`.
3. **Configure your local IDE / CLI agent** (Section 2 below) with `https://api.yourdomain.com/mcp`, `Authorization: Bearer <KEY_X>`, and `X-KNN-MCP-Profile: compact`.
4. **Local Scan -> Remote Ingest:** Run the zero-LLM scanner on your local checkout so source files stay on your machine while only the architectural blueprint, directed edges, and `file_hashes` are pushed over HTTPS to your private VPS:

```bash
# Generate a compact blueprint from your local repository (no LLM tokens used)
knn scan --dir . --compact > blueprint.json
# Windows PowerShell 5.1 (avoid UTF-16LE redirect by routing through cmd.exe):
# cmd /c "knn scan --dir . --compact > blueprint.json"
# Windows fallback without knn on PATH:
# $env:PYTHONPATH="cli"; cmd /c "py -3.11 -m knn_cli.main scan --dir . --compact > blueprint.json"
```

Then ask your connected coding agent to call `ingest_project_blueprint` with the generated blueprint (or send it directly via `POST https://api.yourdomain.com/mcp` as shown in Section 4).

---

## 1. Issue an MCP Token (Key X)

1. Sign in to KNN. In Local Mode, open `http://127.0.0.1:3000` and navigate to **Account -> MCP Token**. Give the client a descriptive name so you can identify and revoke it later.
2. Select **Account-scoped (auto)** if you want the agent to create its first repository automatically. If you already have multiple repositories, select a specific target repository. For an unbound token, the server may select the account's most recent repository as the target — check via `list_repositories` before writing.
3. Choose read scopes for repositories, nodes, and graph, plus proposal creation. Choose **Auto-apply** (`auto`) to run the examples below sequentially. The default `review` mode turns graph mutations into change proposals for owner approval. In `review` mode, ingestion can still create a repository to hold proposals if the token has `repository:write`.
4. Click **Create MCP Token** and store the token value in your client process environment variable `KNN_MCP_TOKEN`. Keep tokens out of committed config files. The local API serves MCP at `http://127.0.0.1:8000/mcp`.

**Issuing via REST.** Send the following body to `POST /api/v1/mcp/authorizations` with `Content-Type: application/json` and `Authorization: Bearer <login_access_token>`. HTTP 201 returns `authorization` and `mcp_token`. Use `mcp_token` as the Bearer token for all requests to `/mcp`, including `initialize`.

```json
{
  "repository_id": null,
  "client_id": "project-p-agent",
  "scopes": [
    "repository:read",
    "node:read",
    "graph:read",
    "proposal:create"
  ],
  "approval_mode": "auto",
  "expires_days": 30
}
```

The server automatically adds `repository:write` for account-scoped tokens and `graph:write` when `approval_mode` is `"auto"`. After creating and binding a new repository, inspect `authorization.id` and `repository_id` via `GET /api/v1/mcp/authorizations`. Using your login JWT, send `PATCH /api/v1/mcp/authorizations/{id}` with `{"approval_mode":"review"}` to switch approval modes, or `DELETE` the same URL to revoke the token.

## 2. Configure Your MCP Client

The examples below show the local endpoint (`http://127.0.0.1:8000/mcp`). For a **remote private VPS (Scenario B)**, replace `http://127.0.0.1:8000/mcp` with `https://api.yourdomain.com/mcp`, pass your repo-scoped Key X in `Authorization: Bearer <KEY_X>`, and include `X-KNN-MCP-Profile: compact` (server default: 6 core tools).

### Claude Code

In a PowerShell session with `KNN_MCP_TOKEN` set, add the server to your local project config and verify with `/mcp` inside Claude Code. Replace `http://127.0.0.1:8000/mcp` with `https://api.yourdomain.com/mcp` for a remote VPS. [Claude Code MCP Docs](https://code.claude.com/docs/en/mcp)

```powershell
claude mcp add --transport http --scope local knn http://127.0.0.1:8000/mcp `
  --header "Authorization: Bearer $env:KNN_MCP_TOKEN" `
  --header "X-KNN-MCP-Profile: compact"
claude mcp get knn
```

### Antigravity

Open the MCP manager, get the config path via **Copy Config File Path**, and add the `knn` entry under `mcpServers` in `mcp_config.json`. Replace `<KEY_X>` with your repo-scoped Key X (and `serverUrl` with `https://api.yourdomain.com/mcp` for a remote VPS), save, and reload the server list. [Antigravity MCP Docs](https://antigravity.google/docs/ide-mcp)

```json
{
  "mcpServers": {
    "knn": {
      "serverUrl": "https://api.yourdomain.com/mcp",
      "headers": {
        "Authorization": "Bearer <KEY_X>",
        "X-KNN-MCP-Profile": "compact"
      }
    }
  }
}
```

### Cursor

Add the configuration to `.cursor/mcp.json` (project) or `~/.cursor/mcp.json` (user). Launch Cursor from an environment with `KNN_MCP_TOKEN`, reload MCP servers, and verify the `knn` tools appear. [Cursor MCP Docs](https://cursor.com/docs/mcp)

```json
{
  "mcpServers": {
    "knn": {
      "url": "https://api.yourdomain.com/mcp",
      "headers": {
        "Authorization": "Bearer ${env:KNN_MCP_TOKEN}",
        "X-KNN-MCP-Profile": "compact"
      }
    }
  }
}
```

### Codex

Run the two commands below in an environment with `KNN_MCP_TOKEN` set. The bearer flag takes the **environment variable name**. Restart your Codex session to load the configuration. [Codex MCP Docs](https://developers.openai.com/codex/mcp/)

```powershell
codex mcp add knn --url https://api.yourdomain.com/mcp --bearer-token-env-var KNN_MCP_TOKEN
codex mcp list
```

### Stdio Bridge Fallback (`knn mcp` & Windows `py -3.11`)

For stdio-only MCP clients (or clients that do not support custom HTTP headers), use `knn mcp`:

```json
{
  "mcpServers": {
    "knn": {
      "command": "knn",
      "args": ["mcp", "--url", "https://api.yourdomain.com/mcp", "--profile", "compact"],
      "env": {
        "KNN_MCP_TOKEN": "<KEY_X>"
      }
    }
  }
}
```

On Windows without `knn` on `PATH`, invoke the module directly via `py -3.11 -m knn_cli.main mcp`:

```json
{
  "mcpServers": {
    "knn": {
      "command": "py",
      "args": ["-3.11", "-m", "knn_cli.main", "mcp", "--url", "https://api.yourdomain.com/mcp", "--profile", "compact"],
      "env": {
        "PYTHONPATH": "C:/path/to/knowledge-neural-network/cli",
        "KNN_MCP_TOKEN": "<KEY_X>"
      }
    }
  }
}
```

The bridge reads one JSON-RPC 2.0 object per line over stdio and forwards it to the HTTP `/mcp` endpoint (supporting `KNN_MCP_URL`, `KNN_MCP_TOKEN`, `KNN_MCP_PROFILE`, and `KNN_MCP_STRUCTURED`).

**MCP Tool Profiles & Wire Format.** By default, `POST /mcp` uses the **`compact` profile** (6 core tools — or 4 tools for read-only tokens — and omits raw `structuredContent` to minimize LLM context overhead). Programmatic clients or full-tool workflows can opt in via query parameters (`POST /mcp?profile=full&structured=true`), HTTP headers (`X-KNN-MCP-Profile: full`, `X-KNN-MCP-Structured: true`), or CLI flags (`knn mcp --profile full --structured` / `KNN_MCP_PROFILE=full`, `KNN_MCP_STRUCTURED=true`). `tools/call` always dispatches all 24 tool handlers regardless of profile.

## 3. Verify Connectivity and Fetch the Three Prompts

Each JSON-RPC block below is a **single** request body sent to `POST /mcp`. To test from PowerShell, save a block to `request.json` (UTF-8) and run:

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/mcp -ContentType 'application/json; charset=utf-8' -Headers @{Authorization = "Bearer $env:KNN_MCP_TOKEN"} -InFile .\request.json
```

```json
{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"project-p","version":"1.0"}}}
```

Verify `result.capabilities.tools` and `result.capabilities.prompts`. All published MCP tool schemas (`tools/list`) and prompt templates (`prompts/list`, `prompts/get`) are standardized in English for consistent cross-agent instruction following and optimal token efficiency. The two discovery calls below return the published tool schemas and prompt list:

```json
{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}
```

```json
{"jsonrpc":"2.0","id":3,"method":"prompts/list","params":{}}
```

**`ingest-project`** guides scan scope selection, node classification, and code anchor attachment:

```json
{"jsonrpc":"2.0","id":4,"method":"prompts/get","params":{"name":"ingest-project","arguments":{"project_name":"Orders","repo_root":"orders"}}}
```

**`impact-analysis`** guides finding impacted areas before editing. Its `files` and `targets` arguments accept comma-separated strings:

```json
{"jsonrpc":"2.0","id":5,"method":"prompts/get","params":{"name":"impact-analysis","arguments":{"files":"src/orders.py","targets":"Order service","task":"Add order validation"}}}
```

**`sync-delta`** guides recording changes after editing. All three prompts return instructions in `result.messages[0].content.text`; to execute actions, the agent sends separate `tools/call` requests:

```json
{"jsonrpc":"2.0","id":6,"method":"prompts/get","params":{"name":"sync-delta","arguments":{"files":"src/orders.py","commit_sha":"b34cdef","summary":"Add order validation"}}}
```

## 4. Run Five Core Tools on a Project

The examples below assume an `auto` token starting from an empty account. Responses return compact agent-friendly Markdown in `result.content[0].text`; pass `?structured=true` (or `X-KNN-MCP-Structured: true`) if your client also reads `result.structuredContent`.

### Ingest Blueprint and Create the First Repository

Send two nodes and one directed edge. `from` and `to` reference `ref` values in the same blueprint. `metadata.files` uses relative paths from the project root so impact analysis matches accurately, and `metadata.file_hashes` (16-char CRLF-normalized SHA-256 hex digests) plus `last_synced_commit` enable zero-LLM stale-anchor drift detection. To generate a blueprint from a real codebase with automatic Python AST / JS-TS / SQL structural edges, file hashes, and Git HEAD commit SHA, run `knn scan --dir <path> --compact` (or `python scripts/knn_agent_bridge.py scan --dir <path> --compact`) and pass the resulting object as `arguments`.

```json
{
  "jsonrpc": "2.0", "id": 7, "method": "tools/call",
  "params": {
    "name": "ingest_project_blueprint",
    "arguments": {
      "project_name": "Orders",
      "project_root_name": "orders",
      "tech_stack": [
        "Python",
        "PostgreSQL"
      ],
      "last_synced_commit": "b34cdef0123456789abcdef0123456789abcdef0",
      "conflict_strategy": "merge_append",
      "auto_link": false,
      "nodes": [
        {
          "ref": "svc",
          "name": "Order service",
          "categories": [
            "Module"
          ],
          "metadata": {
            "node_type": "module",
            "files": [
              "src/orders.py"
            ],
            "file_hashes": {
              "src/orders.py": "a1b2c3d4e5f60718"
            },
            "symbols": [
              "place_order"
            ],
            "commit_sha": "b34cdef0123456789abcdef0123456789abcdef0"
          }
        },
        {
          "ref": "db",
          "name": "Orders table",
          "categories": [
            "Data Model"
          ],
          "metadata": {
            "node_type": "data_model",
            "files": [
              "db/orders.sql"
            ],
            "file_hashes": {
              "db/orders.sql": "90abcdef12345678"
            },
            "symbols": [
              "orders"
            ],
            "commit_sha": "b34cdef0123456789abcdef0123456789abcdef0"
          }
        }
      ],
      "edges": [
        {
          "from": "svc",
          "to": "db",
          "is_directed": true,
          "relation_type": "writes_to"
        }
      ]
    }
  }
}
```

For an account with no existing repositories, verify `mode="auto_applied"`, `repository_id`, `result.created_repository=true`, and `result.bound_authorization=true` in `structuredContent`. In `review` mode, take `proposal.id` and approve it before inspecting the graph. `dry_run=true` requires an existing target repository.

### Update the Bound Repository Metadata

```json
{
  "jsonrpc": "2.0", "id": 8, "method": "tools/call",
  "params": {
    "name": "create_or_update_repository",
    "arguments": {
      "description": "Order processing service",
      "metadata": {
        "project_root_name": "orders"
      }
    }
  }
}
```

Verify `action="updated"`. If you prefer to create an empty repository before ingesting, call this tool first with `{"name":"Orders","visibility":"private"}` (returns `action="created"`). This tool requires `repository:write` and binds an unbound token to the newly created repository by default.

### Read Project Digest

```json
{
  "jsonrpc": "2.0", "id": 9, "method": "tools/call",
  "params": {
    "name": "get_project_digest",
    "arguments": {
      "token_budget": 750
    }
  }
}
```

Inspect `repository.node_count` (`2` in the example above), repository metadata, and hub nodes. Pass `since_version` when polling from a known version. The default budget (`750`) bounds the concise Markdown summary by character estimate; `structuredContent` may be longer.

### Analyze Change Impact Before Editing

```json
{
  "jsonrpc": "2.0", "id": 10, "method": "tools/call",
  "params": {
    "name": "analyze_change_impact",
    "arguments": {
      "files": [
        "src/orders.py"
      ],
      "depth": 1
    }
  }
}
```

`seed_nodes` should contain **Order service**, and `impacted_by_hop["1"]` should contain **Orders table**. The tool accepts arrays for `files`, `symbols`, and `targets`. Use `depth=2` to traverse one additional hop. If results are empty, verify the paths match `metadata.files` from ingestion.

### Sync Project Delta and Inspect Revisions

```json
{
  "jsonrpc": "2.0", "id": 11, "method": "tools/call",
  "params": {
    "name": "sync_project_delta",
    "arguments": {
      "commit_sha": "b34cdef",
      "summary": "Add order validation",
      "touched_files": [
        "src/orders.py"
      ],
      "nodes": [
        {
          "name": "Order service",
          "section_title": "Validation",
          "content": "Validate orders before persistence.",
          "files": [
            "src/orders.py"
          ],
          "symbols": [
            "validate_order"
          ]
        }
      ]
    }
  }
}
```

In `auto` mode, collect `revision_ids` and re-read the node to confirm the new section and symbol. In `review` mode, inspect `proposals`. To revert a node revision, the repository owner sends `POST /api/v1/repositories/{repository_id}/revisions/{revision_id}/revert` using their login JWT. Reverting the same revision a second time returns HTTP 409.

## 5. Troubleshooting by Response

| Symptom | What to Check |
| ------- | ------------- |
| HTTP 401 on `initialize` | Verify the client sends the Bearer token header, and check token expiration and revocation status. |
| HTTP 403 on `tools/call` | Verify token scopes and bound repository. Digest and impact require `graph:read`; auto-creating a repo on ingest requires `repository:write`; direct graph writes require `approval_mode="auto"` and `graph:write`. |
| HTTP 409 when creating a repository | Check the user's repository list (default Server Mode quota is 2 personal repositories; Local Mode defaults to unlimited). |
| Client shows tools but new data does not appear | Check `mode` in the tool result. If it is `proposal_created`, open and approve the proposal in the target repository. |

To compare these examples with the implementation and E2E acceptance tests, see [MCP server](../../backend/src/knn/interfaces/mcp/server.py) and [Phase 4 E2E test suite](../../backend/tests/integration/phase4_project_workflow_test.py).
