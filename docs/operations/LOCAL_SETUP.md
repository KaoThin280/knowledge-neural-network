# Local Setup Guide (Scenario C: Download & Run Locally)

Run Knowledge Neural Network (**Knowledge Orbit 2D & 3D**) 100% locally on your laptop or workstation using Docker Compose and the `knn` CLI.

In **Local Personal Mode** (`KNN_MODE=local`):
- **No login required:** The backend automatically bootstraps a deterministic local workspace user (`local@knn.local`) and serves the Web UI and MCP endpoint on `127.0.0.1` only.
- **Unlimited quotas by default:** `max_repositories = 0`, `max_nodes_per_repo = 0`, and `daily_quota = 0` (all configurable in `.knn/knn.local.toml` or the Web UI **Local Settings** modal).
- **Rate limiting disabled locally:** `infra/compose.local.yaml` sets `KNN_RATE_LIMIT_ENABLED=false` for frictionless local scanning and MCP calls.
- **Local LLM support:** Reaches Ollama or LM Studio on your host machine via `http://host.docker.internal:11434/v1`.

---

## 1. Prerequisites

- **Git**
- **Docker** (Docker Desktop on Windows/macOS, or Docker Engine + Compose v2 on Linux)
- **Python 3.10+** (for the `knn` CLI and MCP stdio bridge)

---

## 2. Quickstart with the `knn` CLI

```bash
# 1. Clone the repository
git clone https://github.com/KaoThin280/knowledge-neural-network.git
cd knowledge-neural-network

# 2. Install the CLI in editable mode from source
pip install -e .

# 3. Initialize .knn/knn.local.toml, local DB secret files, and .env
knn init

# 4. Start PostgreSQL 16, Redis 7, FastAPI + MCP, and the Caddy Web UI
knn start --build
```

Under the hood, `knn start` launches Docker Compose with all three compose files layered together:
- `infra/compose.yaml` (PostgreSQL 16)
- `infra/compose.app.yaml` (Redis 7, Docker stats proxy, FastAPI API + MCP, Caddy frontend)
- `infra/compose.local.yaml` (`KNN_MODE=local`, `.knn/knn.local.toml` mount, `host.docker.internal` mapping, loopback-only port bindings)

Once healthy:
- **Web UI (Knowledge Orbit 2D & 3D):** `http://127.0.0.1:3000`
- **Backend API:** `http://127.0.0.1:8000`
- **MCP HTTP Endpoint:** `http://127.0.0.1:8000/mcp`
- **Interactive API Docs (Swagger):** `http://127.0.0.1:8000/docs`

### Custom Ports & Common CLI Commands

```bash
knn start --port 3000 --api-port 8000 --no-browser
knn status                           # Show container health, URLs, and config path
knn logs api                         # Tail backend API & MCP logs (or: frontend, db, redis)
knn config show                      # Print active .knn/knn.local.toml
knn config set limits.max_nodes_per_repo 0
knn scan --dir /path/to/repo --compact
knn mcp --url http://127.0.0.1:8000/mcp --profile compact
knn stop                             # Stop containers (PostgreSQL volume is preserved)
```

---

## 3. Windows Fallback (`PYTHONPATH=cli` + `py -3.11`)

If `knn` is not on your Windows `PATH` (for example, inside a non-activated venv or when the Microsoft Store `python` shim shadows your interpreter), invoke the CLI module directly from the repository root:

```powershell
# PowerShell (run from repository root)
$env:PYTHONPATH = "cli"
py -3.11 -m knn_cli.main init
py -3.11 -m knn_cli.main start --build
py -3.11 -m knn_cli.main status
```

To use the stdio MCP bridge on Windows without adding `knn` to `PATH`, point your IDE's MCP config at `py` with `PYTHONPATH=cli`:

```json
{
  "mcpServers": {
    "knowledge-orbit": {
      "command": "py",
      "args": ["-3.11", "-m", "knn_cli.main", "mcp", "--url", "http://127.0.0.1:8000/mcp"],
      "env": {
        "PYTHONPATH": "C:/path/to/knowledge-neural-network/cli"
      }
    }
  }
}
```

---

## 4. Configuring `.knn/knn.local.toml` & Local Ollama

`knn init` creates `.knn/knn.local.toml` (git-ignored) from [`knn.local.toml.example`](../../knn.local.toml.example). Changes take effect immediately without rebuilding containers:

```toml
[limits]
max_repositories = 0          # 0 = unlimited
max_nodes_per_repo = 0        # 0 = unlimited
max_json_body_mb = 10
max_import_body_mb = 50
auto_overwrite_max_nodes = 20

[mcp]
auth_mode = "none"            # "none" (loopback zero-friction) or "token"
token = ""
default_approval_mode = "auto" # "auto" or "review"
default_profile = "compact"    # "compact" (6 core tools) or "full" (all 24 tools)
include_structured_content = false

[llm]
default_model = "ollama-local"
timeout_seconds = 60.0
daily_quota = 0               # 0 = unlimited

[[llm.models]]
key = "ollama-local"
label = "Ollama Local (llama3.2)"
api_base = "http://host.docker.internal:11434/v1"
api_key = ""
api_key_env = ""
model = "llama3.2"
```

### Using Ollama on the Host Machine

1. Start Ollama locally (`ollama serve`) and pull a model (e.g., `ollama pull llama3.2` or `ollama pull qwen2.5:7b`).
2. `infra/compose.local.yaml` maps `host.docker.internal:host-gateway` into the `api` container, so `http://host.docker.internal:11434/v1` works on Windows, macOS, and Linux.
3. On Linux, make sure Ollama listens on the Docker bridge interface (`OLLAMA_HOST=0.0.0.0:11434`) or your firewall allows Docker container traffic to port `11434`.

---

## 5. Raw Docker Compose Fallback (Without the `knn` CLI)

If you prefer not to install the Python CLI, you can bootstrap and run the local stack directly with Docker Compose:

```bash
# 1. Create local env, config, and PostgreSQL secret files (all git-ignored)
cp .env.example .env
mkdir -p .knn
cp knn.local.toml.example .knn/knn.local.toml
openssl rand -base64 32 > infra/.db-password
openssl rand -base64 32 > infra/.app-db-password

# 2. Start the local stack
docker compose -p knn-local \
  -f infra/compose.yaml \
  -f infra/compose.app.yaml \
  -f infra/compose.local.yaml up -d --build

# 3. Verify health
curl -fsS http://127.0.0.1:8000/api/v1/health
```

To apply SQL migrations manually if needed, see [backend/migrations/README.md](../../backend/migrations/README.md).

---

## 6. Next Steps

- **Connect AI coding agents (Antigravity, Claude Code, Cursor, Codex):** [MCP Project Workflow](../api/MCP_PROJECT_WORKFLOW.md)
- **Full environment variable & TOML reference:** [Configuration Guide](CONFIGURATION.md)
- **Deploy to a private or public VPS:** [Deployment Guide](DEPLOYMENT.md)
