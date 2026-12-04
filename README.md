# Knowledge Neural Network — Knowledge Orbit 2D & 3D

[![License](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB.svg)](https://www.python.org/)
[![Docker](https://img.shields.io/badge/Docker-Compose_v2-2496ED.svg)](https://docs.docker.com/compose/)
[![MCP](https://img.shields.io/badge/MCP-HTTP_%26_Stdio-10B981.svg)](#2-connect-mcp-for-claude-code--cursor--antigravity--codex)

**Knowledge Neural Network** (featuring the **Knowledge Orbit 2D & 3D** interactive graph interface) is an open-source knowledge graph and codebase architecture platform. It combines a structured knowledge store, a graph-grounded **AI Agent**, and a built-in **Model Context Protocol (MCP)** server so AI coding agents can read, traverse, and update your project's architectural memory directly.

---

## Key Features

- **Knowledge Orbit 2D & 3D:** Smooth interactive orbital graph visualization (pure Vanilla JS ES Modules with a strict Zero-`innerHTML` XSS-safe policy), supporting branch filtering, instant full-text/trigram search, and interactive node linking.
- **Hybrid Directed & Labeled Edges (`Migration 006`):**
  - **Undirected by default (`is_directed = false`, `relation_type = "related"`):** Zero-friction 1-click linking for general knowledge bases (cooking, nutrition, languages, personal notes).
  - **Directed + Labeled (`is_directed = true`, `relation_type = "calls" | "depends_on" | "writes_to" | "enforces" | "requires" | ...`):** Built for codebase architecture graphs and prerequisite learning paths, rendered with subtle 2D/3D arrowheads and hover-only relation pills, and traversed via PostgreSQL `WITH RECURSIVE` for `upstream` / `downstream` impact analysis.
- **Project Graph & Code Anchors:** Scan project structures (`knn scan`), anchor architectural nodes directly to source files and symbols, and track node revisions (`node_revisions`) with 1-click revert and owner-approved change proposals.
- **Flexible AI Agent:** Supports **Local Ollama**, **OpenRouter**, **OpenAI**, or any OpenAI-compatible endpoint — add, remove, and test models directly from the Web UI.
- **Built-in MCP Server:** Supports both **Streamable HTTP MCP** (`/mcp`) and a **Stdio Bridge** (`knn mcp`) for Claude Code, Cursor, Codex, and Antigravity.
- **Strict Separation of Public Code & Private Data:** All source code is open-source under Apache-2.0, while personal data, runtime databases, and secrets remain strictly on your local machine or private VPS (see [SECURITY.md](SECURITY.md)).

---

## Choose Your Setup

| Scenario | Best For | Mode & Auth | Guide |
| --- | --- | --- | --- |
| **Scenario C — Local Personal Mode** | Downloading and running 100% locally on your laptop with Docker + `knn` CLI, unlimited quotas, and optional local Ollama | `KNN_MODE=local`, no login, `127.0.0.1` only | [Local Setup Guide](docs/operations/LOCAL_SETUP.md) |
| **Scenario A — Personal / Private VPS** *(or Public Multi-Tenant)* | Hosting your own single-owner private VPS (2 vCPU / 4 GB RAM / 15 GB disk) with public registration blocked, Tailscale/firewall lockdown, and DB rate/concurrency protection *(or Track 2 public Vercel + VPS)* | `KNN_MODE=server`, `KNN_ENV=production`, Key X + TLS proxy | [Deployment Guide](docs/operations/DEPLOYMENT.md) |
| **Scenario B — Private / Remote Repo -> Local AI Agent** | Connecting local IDE/CLI coding agents (Antigravity, Claude Code, Cursor, Codex) to a local or remote private VPS repository via repo-scoped Key X, `compact` MCP profile, and `knn scan` | HTTP `/mcp` (`X-KNN-MCP-Profile: compact`) or `knn mcp` stdio bridge | [MCP Project Workflow](docs/api/MCP_PROJECT_WORKFLOW.md) |

---

## 1. Quickstart: Local Personal Mode (Scenario C)

> **Prerequisites:** **Git**, **Docker** (Docker Desktop or Docker Engine + Compose v2), and **Python 3.10+**. PostgreSQL 16, Redis 7, the Backend API, and the Web UI all run cleanly inside Docker containers.

```bash
# 1. Clone the repository and install the CLI from source inside a virtual environment
git clone https://github.com/KaoThin280/knowledge-neural-network.git
cd knowledge-neural-network
python3 -m venv .venv
source .venv/bin/activate          # Windows PowerShell: .\.venv\Scripts\Activate.ps1
pip install -e .

# 2. Initialize .knn/knn.local.toml and local DB secret files
knn init

# 3. Start Knowledge Orbit Local (compose.yaml + compose.app.yaml + compose.local.yaml)
knn start --build
```

> **Why a venv?** Ubuntu 23.04+, Debian 12+, and Homebrew Python block global `pip install` (`externally-managed-environment`). On Windows, create it with `py -3.11 -m venv .venv`; if activation is blocked, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once.
>
> **Windows Note:** If `knn` is not on your `PATH`, invoke the CLI module directly in PowerShell:
> ```powershell
> $env:PYTHONPATH = "cli"
> py -3.11 -m knn_cli.main init
> py -3.11 -m knn_cli.main start --build
> ```
> See [docs/operations/LOCAL_SETUP.md](docs/operations/LOCAL_SETUP.md) for Ollama setup and the raw Docker Compose fallback.

Once running:
- **Web UI (Knowledge Orbit 2D & 3D):** `http://127.0.0.1:3000`
- **Backend API:** `http://127.0.0.1:8000`
- **MCP HTTP Endpoint:** `http://127.0.0.1:8000/mcp`

### Common CLI Commands

```bash
knn init                              # Initialize .knn/knn.local.toml and local secrets
knn start [--port 3000] [--api-port 8000] [--no-browser] [--build]
knn status                            # Show Docker container health, URLs, and active config path
knn logs [api|frontend|db]            # Stream real-time container logs
knn config show                       # Display the active knn.local.toml configuration
knn config set limits.max_nodes_per_repo 0
knn scan --dir . [--compact] [--no-edges] [--no-hashes]   # Zero-LLM blueprint scan with directed edges, file_hashes & Git SHA (writes UTF-8 JSON to stdout)
knn mcp [--url http://127.0.0.1:8000/mcp] [--profile compact|full] [--structured|--no-structured]
knn stop                              # Stop the local Docker stack
```

---

## 2. Connect MCP for Claude Code / Cursor / Antigravity / Codex

### Option A — HTTP MCP (Recommended for Antigravity / Cursor)

```json
{
  "mcpServers": {
    "knowledge-orbit": {
      "url": "http://127.0.0.1:8000/mcp"
    }
  }
}
```

For a **remote private VPS (Scenario B)**, replace the URL with `https://api.yourdomain.com/mcp` and add your repo-scoped Key X header:

```json
{
  "mcpServers": {
    "knowledge-orbit": {
      "url": "https://api.yourdomain.com/mcp",
      "headers": {
        "Authorization": "Bearer <YOUR_REPO_SCOPED_KEY_X>",
        "X-KNN-MCP-Profile": "compact"
      }
    }
  }
}
```

### Option B — Stdio MCP Bridge (`knn mcp`)

```json
{
  "mcpServers": {
    "knowledge-orbit": {
      "command": "knn",
      "args": ["mcp", "--url", "http://127.0.0.1:8000/mcp", "--profile", "compact"]
    }
  }
}
```

### Option C — Claude Code CLI

```bash
claude mcp add --transport http knowledge-orbit http://127.0.0.1:8000/mcp
```

> By default, `/mcp` serves the token-optimized **`compact` profile** (6 core tools, ~600-token schema, omitting raw `structuredContent` JSON bloat; 4 tools for read-only Key X). Pass `?profile=full` (or header `X-KNN-MCP-Profile: full` / `knn mcp --profile full`) to list all 24 tools, and `?structured=true` (or `X-KNN-MCP-Structured: true` / `knn mcp --structured`) when programmatic clients need `structuredContent`.
>
> See [docs/api/MCP_PROJECT_WORKFLOW.md](docs/api/MCP_PROJECT_WORKFLOW.md) for the full local vs. remote private VPS workflow, Windows stdio bridge fallback, and `knn scan` -> `ingest_project_blueprint` pipeline.

---

## 3. Customizing `knn.local.toml` (Quotas, LLM / Ollama, MCP)

In Local Mode, runtime configuration lives at `.knn/knn.local.toml` (editable directly, via `knn config set`, or from **Local Settings** in the Web UI without modifying code):

```toml
[limits]
max_repositories = 0          # 0 = unlimited
max_nodes_per_repo = 0        # 0 = unlimited
max_json_body_mb = 10
max_import_body_mb = 50
auto_overwrite_max_nodes = 20

[mcp]
auth_mode = "none"            # "none" or "token"
token = ""
default_approval_mode = "auto" # "auto" or "review"
default_profile = "compact"    # "compact" (6 core tools) or "full" (all 24 tools)
include_structured_content = false

[llm]
default_model = "ollama-local"
daily_quota = 0               # 0 = unlimited
timeout_seconds = 60

[[llm.models]]
key = "ollama-local"
label = "Ollama Local (llama3.2)"
api_base = "http://host.docker.internal:11434/v1"
model = "llama3.2"
api_key = ""
```

---

## 4. VPS Deployment (Private Single-Owner or Public Multi-Tenant)

Knowledge Neural Network runs cleanly on a **2 vCPU / 4 GB RAM / 15 GB disk** Linux VPS via Docker Compose:

- **Track 1 — Personal / Private Single-Owner VPS (Scenario A):** Block `/api/v1/auth/register` and `/api/v1/auth/oauth/*` at Caddy/Nginx, restrict access via Tailscale or firewall allowlist, and self-host the Web UI on the same VPS (or Vercel).
- **Track 2 — Public Multi-Tenant (Vercel + VPS):** Deploy `frontend/app/` as a static ES Module app on Vercel ([`frontend/app/vercel.json`](frontend/app/vercel.json)) using the Vercel environment variable `KNN_API_BASE=https://api.yourdomain.com` (redeploy after changing it), with `KNN_ENV=production` fail-fast secret checks and `KNN_ALLOWED_ORIGINS=https://your-app.vercel.app`.

```bash
# On your VPS:
cp .env.example .env
# Edit .env: set KNN_ENV=production, strong KNN_JWT_SECRET (>=32 chars),
# custom KNN_ADMIN_PASSWORD, KNN_ALLOWED_ORIGINS, and 2 vCPU / 4 GB rate limits.

openssl rand -base64 32 > infra/.db-password
openssl rand -base64 32 > infra/.app-db-password
chmod 600 infra/.db-password infra/.app-db-password .env

docker compose -f infra/compose.yaml -f infra/compose.app.yaml up -d --build db redis docker-proxy api
```

See [docs/operations/DEPLOYMENT.md](docs/operations/DEPLOYMENT.md) and [docs/operations/CONFIGURATION.md](docs/operations/CONFIGURATION.md) for the complete Track 1 / Track 2 runbooks and **2 vCPU / 4 GB RAM** PostgreSQL pool, worker, and rate/concurrency limits.

---

## 5. Reproducible Token Evaluation (`benchmarks/token_eval/`)

The built-in benchmark harness in [`benchmarks/token_eval/`](benchmarks/token_eval/README.md) compares **5 coding-agent context strategies** on the exact same codebase and ground-truth facts (`T1`–`T6`: locating, design decisions, multi-hop impact analysis, scoped edit planning, `C0 -> C1` delta sync & handoff, and missing-evidence hallucination traps):

1. **R (Repo Raw):** Direct sandboxed file/grep access only.
2. **M (Static RepoMap):** Full `ARCHITECTURE.md` injected into the system prompt.
3. **S (Progressive Skill):** Compact `SKILL.md` index + on-demand reference files.
4. **O (Obsidian MCP):** Local markdown vault with `[[wikilinks]]` and backlink tools.
5. **K (KNN MCP):** 3-tier L0/L1/L2 knowledge graph with code anchors and directional multi-hop impact analysis.

### Latest Live Benchmark (`20261202_130715_full_compact_live` · 210 Live Runs · `knn_self_v1` · `deepseek/deepseek-v4.1-flash-1017` · `compact` Live MCP)

> **Post-Fix Baseline:** Recorded after resolving the PostgreSQL HTTP 503 (`42P10`) bug in `resolve_node_ref` and adding guarded `content`/`heading` aliases in `sync_project_delta` (**0 HTTP 503 errors**, **0 truncated turns** across 210 runs). Full breakdown: [`2026-12-02_knn_self_v1_post_fix.md`](benchmarks/token_eval/baselines/2026-12-02_knn_self_v1_post_fix.md) (compare with Pre-Fix: [`2026-12-02_knn_self_v1_pre_fix.md`](benchmarks/token_eval/baselines/2026-12-02_knn_self_v1_pre_fix.md)).

| Arm | Pass Rate | Logic Tokens | Billable Equiv | Cold Cost (42 runs) | Warm Cost (42 runs) | Avg Turns | Median Latency |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **K (KNN MCP · compact)** | **39/42 (92.9% — #1)** | **6,922,716 (#1)** | **2,577,420 (#1)** | **$1.05228 (#1)** | $0.32683 | **14.07** | **42,086 ms** |
| O (Obsidian MCP) | **39/42 (92.9% — #1)** | 7,590,953 | 2,929,904 | $1.15661 | **$0.31358** | 14.88 | 47,505 ms |
| M (Static RepoMap) | 38/42 (90.5%) | 16,215,829 | 3,984,791 | $2.31360 | $0.39882 | 12.21 | 34,354 ms |
| S (Skill) | 37/42 (88.1%) | 10,286,941 | 3,457,341 | $1.50791 | $0.38838 | 15.40 | 52,083 ms |
| R (Repo Raw) | 33/42 (78.6%) | 8,058,286 | 3,012,639 | $1.18131 | $0.35285 | 16.33 | 47,584 ms |

- **#1 in cache-independent efficiency & tied #1 accuracy:** Lowest **Logic Tokens** (**6.92M**, `-14.1%` vs `R`, `-8.8%` vs `O`, `-32.7%` vs `S`, `-57.3%` vs `M`), lowest **Billable Equiv** (**2.58M**, `-12.0%` vs `O`), lowest **Cold-Cache USD** (**$1.05228**), and **92.9% Pass Rate** (`+14.3%` over `R`).
- **Statistically significant Total Token wins (Cluster Paired Bootstrap 95% CI):** Beats `M` (**+55.4%**, `[+45.8%, +63.9%]`) and `S` (**+30.8%**, `[+17.3%, +44.6%]`), with positive 95% CI over `R` (**+11.1%**, `[+0.1%, +23.3%]`).
- **Fast Phase B Break-Even (Tokens):** **1 query** vs `M`/`S`, **4 queries** vs `O`, **6 queries** vs `R` (`U=0`).
- **T5 Delta Sync & Handoff (#1):** Lowest tokens (**131,169 tok**) and lowest cost (**$0.00674**, `-40.8%` vs `O`), winning `T5b` (**9.8/10**).

### Try It Out of the Box (`$0` Dry-Run)

```bash
python -m benchmarks.token_eval.runner.harness \
  --target-repo . \
  --fixture sample_project \
  --arms R,M,S,O,K \
  --mode pilot \
  --dry-run
```

---

## Documentation & Governance

- [Local Setup Guide (Scenario C)](docs/operations/LOCAL_SETUP.md) · [VPS Deployment Guide (Scenario A & Public)](docs/operations/DEPLOYMENT.md) · [Configuration Reference](docs/operations/CONFIGURATION.md)
- [MCP Project Workflow (Scenario B)](docs/api/MCP_PROJECT_WORKFLOW.md) · [REST & MCP API Reference](docs/api/README.md)
- [System Overview](docs/architecture/SYSTEM_OVERVIEW.md) · [Data Model (Migrations 001–006)](docs/architecture/DATA_MODEL.md) · [Project Structure](docs/architecture/PROJECT_STRUCTURE.md)
- [Security Policy & Data Isolation](SECURITY.md) · [Security Hardening](docs/architecture/SECURITY_HARDENING.md)
- [Contributing Guide](CONTRIBUTING.md) · [License (Apache-2.0)](LICENSE)
