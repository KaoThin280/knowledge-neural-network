# Contributing to Knowledge Neural Network

Thank you for your interest in contributing to **Knowledge Neural Network (Knowledge Orbit 2D & 3D)**!

---

## 1. Local Development Setup

### Prerequisites

- **Docker** (with Docker Compose v2)
- **Python 3.10+** (for CLI packaging and backend unit/integration tests)
- **Node.js 18+** (for frontend syntax verification via `node --check`)

### Quick Local Environment

```bash
# 1. Clone the repository
git clone <your-repo-url>
cd knowledge-neural-network

# 2. Install the CLI in editable mode inside a virtual environment
python3 -m venv .venv
source .venv/bin/activate          # Windows PowerShell: py -3.11 -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install -e .

# 3. Initialize local config & start the Docker stack (Local Solo Mode)
knn init
knn start --build
```

- Web UI: `http://127.0.0.1:3000`
- Backend API & MCP: `http://127.0.0.1:8000`
- Local runtime config: `.knn/knn.local.toml` (git-ignored)

---

## 2. Coding Standards

### Backend (`backend/src/knn/`)

- Keep `KNN_MODE=server` as the default mode and preserve 100% backward compatibility between Server Mode and Local Mode (`KNN_MODE=local`).
- Always enforce authentication, repository ownership, and `private`/`public` visibility in the **service layer**, never only in the frontend.
- Always use **parameterized SQL queries**; never build SQL statements via string formatting.
- Never log plaintext secrets, passwords, OTP codes, JWT tokens, or LLM API keys.

### Frontend (`frontend/app/`) — Zero-`innerHTML` Policy

- The frontend is pure Vanilla JS/CSS with no heavy bundler required.
- **Strict Zero-`innerHTML` / Zero-`outerHTML` Rule**:
  - Never use `innerHTML`, `outerHTML`, `insertAdjacentHTML`, or `document.write`.
  - Always build DOM elements using `document.createElement`, `textContent`, `setAttribute`, and `replaceChildren`.
  - Any PR introducing `innerHTML` or `outerHTML` will be rejected.

### CLI & Docker (`cli/`, `infra/`)

- Keep `cli/knn_cli/` lightweight with minimal dependencies (stdlib + `tomli`/`tomli-w`).
- Never expose PostgreSQL or Redis ports to public interfaces (`0.0.0.0`) in local or production Compose files.

---

## 3. Testing & Verification Commands

Run these checks before opening a Pull Request:

```bash
# 1. Frontend JS syntax check
node --check frontend/app/*.js

# 2. Verify Zero-innerHTML rule (must return zero matches)
git grep -n -E "innerHTML|outerHTML" frontend/app/

# 3. Backend Python syntax check
python -m compileall -q backend/src/knn cli/knn_cli

# 4. Backend unit tests
python -m unittest discover -s backend/tests/unit -p "test_*.py" -v

# 5. Markdown documentation link check
python scripts/check_docs.py
```

---

## 4. Strict No-Secrets & Git Hygiene Rule

**NEVER commit secrets, runtime data, or local credentials to Git.**

The following files are strictly forbidden in Git history and are enforced by `.gitignore` and CI (`.github/workflows/security.yml`):

- `.env` and `.env.*` (only `.env.example` with placeholder values is allowed)
- `infra/.db-password`, `infra/.app-db-password`, `infra/.workbench-password`, or any `*password*` secret file
- `.knn/` and `knn.local.toml` (only `knn.local.toml.example` is allowed)
- Local databases (`*.db`, `*.sqlite*`) and build artifacts (`build/`, `dist/`, `*.egg-info/`, `*.whl`)
- Private benchmark fixtures and local evaluation trace logs (`benchmarks/token_eval/results/`, `benchmarks/token_eval/fixtures/steam_demo/`)
- Internal agent harness or private working notes

Always verify `git status` and `git diff --cached` before committing.

---

## 5. Pull Request Process

1. Fork the repository and create a focused feature/fix branch from `main`.
2. Keep changes scoped and include unit or integration tests for new behavior.
3. Update relevant documentation (`README.md`, `docs/`) if user-facing behavior or config changes.
4. Ensure all checks in Section 3 pass and CI secret scanning is green.
5. Open a Pull Request describing the motivation, changes, and verification steps.

---

## License

By contributing to this project, you agree that your contributions will be licensed under the **Apache License 2.0** (see [LICENSE](LICENSE)).
