"""Docker Compose orchestration and local TOML config management for KNN Orbit."""

from __future__ import annotations

import base64
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

try:
    import tomllib  # type: ignore[import-not-found]
except ModuleNotFoundError:  # Python < 3.11
    try:
        import tomli as tomllib  # type: ignore[no-redef,import-not-found]
    except ModuleNotFoundError:
        tomllib = None  # type: ignore[assignment]

try:
    import tomli_w  # type: ignore[import-not-found]
except ModuleNotFoundError:
    tomli_w = None  # type: ignore[assignment]


COMPOSE_PROJECT = "knn-local"

DEFAULT_LOCAL_CONFIG_TOML = """# Knowledge Neural Network (KNN Orbit) — Local Personal Mode Configuration
# Copy to `.knn/knn.local.toml` or run `knn init` to generate automatically.
# Updates made here (or via the Web UI Local Settings modal) take effect immediately.

[limits]
# 0 = unlimited (recommended for personal local Docker usage)
max_repositories = 0
max_nodes_per_repo = 0
# Maximum HTTP request body size (MB)
max_json_body_mb = 10
max_import_body_mb = 50
# Maximum nodes allowed for automatic overwrite during MCP sync
auto_overwrite_max_nodes = 20

[mcp]
# "none" = zero-friction local MCP without bearer token (bound to 127.0.0.1)
# "token" = require Authorization: Bearer <token> on POST /mcp
auth_mode = "none"
token = ""
# "auto" = apply AI agent proposals directly; "review" = require manual approval in UI
default_approval_mode = "auto"
# "compact" = 6 core tools (~600 tok schema) & omit structuredContent; "full" = all 24 tools
default_profile = "compact"
include_structured_content = false

[llm]
# Must match one of the [[llm.models]] keys below
default_model = "ollama-local"
timeout_seconds = 60.0
# 0 = unlimited daily AI requests
daily_quota = 0

[[llm.models]]
key = "ollama-local"
label = "Ollama Local (llama3.2)"
# host.docker.internal reaches Ollama / LM Studio running on your host machine
api_base = "http://host.docker.internal:11434/v1"
api_key = ""
api_key_env = ""
model = "llama3.2"

[[llm.models]]
key = "openrouter-deepseek"
label = "OpenRouter — DeepSeek"
api_base = "https://openrouter.ai/api/v1"
api_key = ""
api_key_env = "OPENROUTER_API_KEY"
model = "deepseek/deepseek-chat"
"""


def resolve_workspace(base_dir: Path | None = None, *, require_compose: bool = False) -> Path:
    """Resolve the KNN workspace directory containing `infra/compose.yaml` (or target dir)."""
    if base_dir is not None:
        candidate = base_dir.resolve()
        if not require_compose or (candidate / "infra" / "compose.yaml").is_file():
            return candidate
        # Walk up from explicit dir only if compose is required
        for parent in candidate.parents:
            if (parent / "infra" / "compose.yaml").is_file():
                return parent
        raise FileNotFoundError(
            f"Could not find infra/compose.yaml in {candidate} or its parent directories."
        )

    env_dir = os.environ.get("KNN_PROJECT_DIR", "").strip()
    if env_dir:
        env_path = Path(env_dir).expanduser().resolve()
        if (env_path / "infra" / "compose.yaml").is_file() or not require_compose:
            return env_path

    cwd = Path.cwd().resolve()
    for path in (cwd, *cwd.parents):
        if (path / "infra" / "compose.yaml").is_file():
            return path

    if require_compose:
        raise FileNotFoundError(
            "Could not find infra/compose.yaml in the current directory or its parents. "
            "Pass --dir <path-to-repo> or set KNN_PROJECT_DIR."
        )
    return cwd


def local_config_path(workspace: Path) -> Path:
    return workspace / ".knn" / "knn.local.toml"


def check_docker() -> tuple[bool, str]:
    """Verify Docker CLI and Docker Compose v2 are available."""
    if shutil.which("docker") is None:
        return False, "Docker CLI ('docker') was not found on PATH. Install Docker Desktop or Docker Engine."
    try:
        res = subprocess.run(
            ["docker", "compose", "version"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except OSError as exc:
        return False, f"Failed to execute 'docker compose version': {exc}"
    if res.returncode != 0:
        detail = (res.stderr or res.stdout).strip() or f"exit code {res.returncode}"
        return False, f"Docker Compose v2 is unavailable: {detail}"
    return True, res.stdout.strip()


def _random_b64_secret(num_bytes: int) -> str:
    return base64.b64encode(secrets.token_bytes(num_bytes)).decode("ascii")


def _write_text_atomic(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    try:
        tmp_path.write_text(content, encoding="utf-8", newline="\n")
        os.replace(tmp_path, path)
    except OSError:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        path.write_text(content, encoding="utf-8", newline="\n")


def init_workspace(workspace: Path, *, check_docker_cli: bool = True) -> dict[str, Any]:
    """Initialize `.knn/knn.local.toml`, DB password files, and `.env` if missing."""
    docker_ok, docker_info = (True, "skipped")
    if check_docker_cli:
        docker_ok, docker_info = check_docker()

    created: list[str] = []
    existing: list[str] = []

    cfg_path = local_config_path(workspace)
    if not cfg_path.exists():
        example_path = workspace / "knn.local.toml.example"
        template = (
            example_path.read_text(encoding="utf-8")
            if example_path.is_file()
            else DEFAULT_LOCAL_CONFIG_TOML
        )
        _write_text_atomic(cfg_path, template)
        created.append(str(cfg_path))
    else:
        existing.append(str(cfg_path))

    infra_dir = workspace / "infra"
    if infra_dir.is_dir():
        for secret_name in (".db-password", ".app-db-password"):
            secret_file = infra_dir / secret_name
            if not secret_file.exists():
                _write_text_atomic(secret_file, _random_b64_secret(32))
                created.append(str(secret_file))
            else:
                existing.append(str(secret_file))

        env_file = workspace / ".env"
        if not env_file.exists():
            jwt_secret = _random_b64_secret(48)
            env_example = workspace / ".env.example"
            if env_example.is_file():
                raw = env_example.read_text(encoding="utf-8")
                populated = re.sub(
                    r"^KNN_JWT_SECRET=.*$",
                    f"KNN_JWT_SECRET={jwt_secret}",
                    raw,
                    flags=re.MULTILINE,
                )
            else:
                populated = (
                    "KNN_ENV=development\n"
                    "KNN_MODE=local\n"
                    f"KNN_JWT_SECRET={jwt_secret}\n"
                    "KNN_API_PORT=8000\n"
                    "KNN_FRONTEND_PORT=3000\n"
                )
            _write_text_atomic(env_file, populated)
            created.append(str(env_file))
        else:
            existing.append(str(env_file))

    return {
        "workspace": str(workspace),
        "config_path": str(cfg_path),
        "docker_ok": docker_ok,
        "docker_info": docker_info,
        "created": created,
        "existing": existing,
    }


def compose_base_cmd(workspace: Path) -> list[str]:
    infra = workspace / "infra"
    return [
        "docker",
        "compose",
        "-p",
        COMPOSE_PROJECT,
        "-f",
        str(infra / "compose.yaml"),
        "-f",
        str(infra / "compose.app.yaml"),
        "-f",
        str(infra / "compose.local.yaml"),
    ]


def build_compose_env(
    workspace: Path,
    *,
    frontend_port: int = 3000,
    api_port: int = 8000,
) -> dict[str, str]:
    env = os.environ.copy()
    env["KNN_FRONTEND_PORT"] = str(frontend_port)
    env["KNN_API_PORT"] = str(api_port)
    env["KNN_LOCAL_CONFIG_HOST_PATH"] = str(local_config_path(workspace).resolve())
    return env


def _bootstrap_database(workspace: Path, env: dict[str, str]) -> int:
    """Start db/redis, apply SQL migrations, and ensure the knn_app role matches .app-db-password."""
    base = compose_base_cmd(workspace)

    res = subprocess.run(base + ["up", "-d", "--wait", "db", "redis"], cwd=workspace, env=env, check=False)
    if res.returncode != 0:
        print("[knn] Failed to start PostgreSQL or Redis containers.", file=sys.stderr)
        return res.returncode

    res = subprocess.run(
        base + ["exec", "-T", "db", "sh", "/knn/migrations/apply.sh"],
        cwd=workspace,
        env=env,
        check=False,
    )
    if res.returncode != 0:
        print("[knn] Database migration failed.", file=sys.stderr)
        return res.returncode

    pw_path = workspace / "infra" / ".app-db-password"
    if not pw_path.is_file():
        print(f"[knn] Missing {pw_path}; run `knn init` first.", file=sys.stderr)
        return 1

    password = pw_path.read_text(encoding="utf-8").strip()
    if not re.fullmatch(r"[A-Za-z0-9+/=_-]{16,128}", password):
        print("[knn] Invalid characters in infra/.app-db-password.", file=sys.stderr)
        return 1

    escaped_pw = password.replace("'", "''")
    setup_sql = (
        "BEGIN;\n"
        "SELECT pg_advisory_xact_lock(8091, 4);\n"
        "DO $role$ BEGIN\n"
        "    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='knn_app') THEN\n"
        "        CREATE ROLE knn_app LOGIN;\n"
        "    END IF;\n"
        "END $role$;\n"
        f"ALTER ROLE knn_app PASSWORD '{escaped_pw}';\n"
        "GRANT CONNECT ON DATABASE knn TO knn_app;\n"
        "GRANT USAGE ON SCHEMA public TO knn_app;\n"
        "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO knn_app;\n"
        "GRANT EXECUTE ON FUNCTION refresh_admin_statistics() TO knn_app;\n"
        "COMMIT;\n"
    )
    res = subprocess.run(
        base + ["exec", "-T", "db", "psql", "-X", "-U", "postgres", "-d", "knn", "-v", "ON_ERROR_STOP=1"],
        input=setup_sql,
        text=True,
        cwd=workspace,
        env=env,
        check=False,
    )
    if res.returncode != 0:
        print("[knn] App DB role setup failed.", file=sys.stderr)
        return res.returncode
    return 0


def probe_health(api_port: int, timeout: float = 3.0) -> tuple[bool, dict[str, Any] | str]:
    url = f"http://127.0.0.1:{api_port}/api/v1/health"
    try:
        with urlopen(url, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            if resp.status == 200:
                try:
                    data = json.loads(body)
                except ValueError:
                    data = {"raw": body}
                return True, data
            return False, f"HTTP {resp.status}"
    except (HTTPError, URLError, OSError) as exc:
        return False, str(exc)


def wait_for_health(api_port: int, timeout_seconds: float = 90.0) -> tuple[bool, dict[str, Any] | str]:
    deadline = time.monotonic() + timeout_seconds
    last_detail: dict[str, Any] | str = "unreachable"
    while time.monotonic() < deadline:
        ok, detail = probe_health(api_port, timeout=3.0)
        if ok:
            return True, detail
        last_detail = detail
        time.sleep(1.5)
    return False, last_detail


def start_stack(
    workspace: Path,
    *,
    frontend_port: int = 3000,
    api_port: int = 8000,
    build: bool = False,
    open_browser: bool = True,
    wait_timeout: float = 90.0,
) -> int:
    docker_ok, docker_info = check_docker()
    if not docker_ok:
        print(f"[knn] {docker_info}", file=sys.stderr)
        return 1

    init_info = init_workspace(workspace, check_docker_cli=False)
    for path in init_info["created"]:
        print(f"[knn] Created {path}")

    env = build_compose_env(workspace, frontend_port=frontend_port, api_port=api_port)

    db_rc = _bootstrap_database(workspace, env)
    if db_rc != 0:
        return db_rc

    cmd = compose_base_cmd(workspace) + ["up", "-d"]
    if build:
        cmd.append("--build")

    res = subprocess.run(cmd, cwd=workspace, env=env, check=False)
    if res.returncode != 0:
        print("[knn] Failed to start Docker Compose stack.", file=sys.stderr)
        return res.returncode

    print(f"[knn] Waiting for API health at http://127.0.0.1:{api_port}/api/v1/health ...")
    ok, detail = wait_for_health(api_port, timeout_seconds=wait_timeout)
    if not ok:
        print(f"[knn] API did not become healthy within {int(wait_timeout)}s ({detail}).", file=sys.stderr)
        print("[knn] Run `knn logs api` to inspect container logs.", file=sys.stderr)
        return 1

    web_url = f"http://127.0.0.1:{frontend_port}"
    api_url = f"http://127.0.0.1:{api_port}"
    mcp_url = f"http://127.0.0.1:{api_port}/mcp"
    mode = detail.get("mode", "local") if isinstance(detail, dict) else "local"

    print("")
    print(f"KNN Orbit is running (mode: {mode})")
    print(f"  Web UI : {web_url}")
    print(f"  API    : {api_url}")
    print(f"  MCP    : {mcp_url}")
    print(f"  Config : {local_config_path(workspace)}")

    if open_browser:
        try:
            webbrowser.open(web_url)
        except Exception:
            pass
    return 0


def stop_stack(workspace: Path) -> int:
    docker_ok, docker_info = check_docker()
    if not docker_ok:
        print(f"[knn] {docker_info}", file=sys.stderr)
        return 1
    env = build_compose_env(workspace)
    res = subprocess.run(compose_base_cmd(workspace) + ["down"], cwd=workspace, env=env, check=False)
    return res.returncode


def status_stack(workspace: Path, *, frontend_port: int = 3000, api_port: int = 8000) -> int:
    docker_ok, docker_info = check_docker()
    if not docker_ok:
        print(f"[knn] {docker_info}", file=sys.stderr)
        return 1
    env = build_compose_env(workspace, frontend_port=frontend_port, api_port=api_port)
    subprocess.run(compose_base_cmd(workspace) + ["ps"], cwd=workspace, env=env, check=False)

    ok, detail = probe_health(api_port, timeout=3.0)
    health_label = "healthy" if ok else f"unhealthy ({detail})"
    mode = detail.get("mode", "unknown") if isinstance(detail, dict) else "unknown"
    print("")
    print(f"API Health : {health_label} (mode={mode})")
    print(f"Web UI     : http://127.0.0.1:{frontend_port}")
    print(f"API        : http://127.0.0.1:{api_port}")
    print(f"MCP        : http://127.0.0.1:{api_port}/mcp")
    print(f"Config     : {local_config_path(workspace)}")
    return 0 if ok else 1


def logs_stack(
    workspace: Path,
    *,
    service: str | None = None,
    follow: bool = True,
    tail: int = 100,
) -> int:
    docker_ok, docker_info = check_docker()
    if not docker_ok:
        print(f"[knn] {docker_info}", file=sys.stderr)
        return 1
    env = build_compose_env(workspace)
    cmd = compose_base_cmd(workspace) + ["logs", "--tail", str(max(1, tail))]
    if follow:
        cmd.append("-f")
    if service:
        cmd.append(service)
    try:
        res = subprocess.run(cmd, cwd=workspace, env=env, check=False)
        return res.returncode
    except KeyboardInterrupt:
        return 0


# ---------------------------------------------------------------------------
# Local TOML Configuration Helpers
# ---------------------------------------------------------------------------

def _toml_format_scalar(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return "[" + ", ".join(_toml_format_scalar(v) for v in value) + "]"
    return json.dumps(str(value), ensure_ascii=False)


def _fallback_dumps_toml(data: dict[str, Any]) -> str:
    lines: list[str] = []
    # Top-level scalars first
    for key, val in data.items():
        if not isinstance(val, (dict, list)):
            lines.append(f"{key} = {_toml_format_scalar(val)}")
    # Tables
    for section, val in data.items():
        if not isinstance(val, dict):
            continue
        if lines:
            lines.append("")
        lines.append(f"[{section}]")
        array_tables: list[tuple[str, list[dict[str, Any]]]] = []
        for k, v in val.items():
            if isinstance(v, list) and v and all(isinstance(item, dict) for item in v):
                array_tables.append((k, v))
            elif isinstance(v, dict):
                continue
            else:
                lines.append(f"{k} = {_toml_format_scalar(v)}")
        for sub_key, items in array_tables:
            for item in items:
                lines.append("")
                lines.append(f"[[{section}.{sub_key}]]")
                for ik, iv in item.items():
                    lines.append(f"{ik} = {_toml_format_scalar(iv)}")
    return "\n".join(lines) + "\n"


def dumps_toml(data: dict[str, Any]) -> str:
    if tomli_w is not None:
        return tomli_w.dumps(data)
    return _fallback_dumps_toml(data)


def ensure_local_config(workspace: Path) -> Path:
    cfg_path = local_config_path(workspace)
    if not cfg_path.exists():
        example_path = workspace / "knn.local.toml.example"
        template = (
            example_path.read_text(encoding="utf-8")
            if example_path.is_file()
            else DEFAULT_LOCAL_CONFIG_TOML
        )
        _write_text_atomic(cfg_path, template)
    return cfg_path


def load_local_config(workspace: Path) -> tuple[Path, dict[str, Any]]:
    if tomllib is None:
        raise RuntimeError(
            "TOML parser unavailable. Install 'tomli' on Python < 3.11 (pip install knn-orbit)."
        )
    cfg_path = ensure_local_config(workspace)
    raw = cfg_path.read_bytes()
    return cfg_path, tomllib.loads(raw.decode("utf-8"))


def save_local_config(cfg_path: Path, data: dict[str, Any]) -> None:
    _write_text_atomic(cfg_path, dumps_toml(data))


def parse_config_value(raw: str, existing: Any = None) -> Any:
    """Coerce a CLI string value into bool/int/float/list/str cleanly."""
    stripped = raw.strip()
    lowered = stripped.lower()

    if isinstance(existing, bool):
        if lowered in {"true", "1", "yes", "on"}:
            return True
        if lowered in {"false", "0", "no", "off"}:
            return False
        raise ValueError(f"Expected boolean (true/false), got {raw!r}")

    if isinstance(existing, int) and not isinstance(existing, bool):
        try:
            return int(stripped)
        except ValueError as exc:
            raise ValueError(f"Expected integer, got {raw!r}") from exc

    if isinstance(existing, float):
        try:
            return float(stripped)
        except ValueError as exc:
            raise ValueError(f"Expected float, got {raw!r}") from exc

    if isinstance(existing, str):
        return raw

    if lowered == "true":
        return True
    if lowered == "false":
        return False
    if re.fullmatch(r"-?\d+", stripped):
        return int(stripped)
    if re.fullmatch(r"-?\d+\.\d+", stripped):
        return float(stripped)
    if (stripped.startswith("[") and stripped.endswith("]")) or (
        stripped.startswith("{") and stripped.endswith("}")
    ):
        try:
            return json.loads(stripped)
        except ValueError:
            pass
    return raw


def set_config_key(workspace: Path, dotted_key: str, raw_value: str) -> tuple[Path, str, Any]:
    """Set a dotted key (e.g. `limits.max_nodes_per_repo`) in `.knn/knn.local.toml`."""
    parts = [p.strip() for p in dotted_key.split(".")]
    if len(parts) < 2 or any(not p for p in parts):
        raise ValueError(
            f"Invalid config key {dotted_key!r}. Use dotted format like 'limits.max_nodes_per_repo'."
        )

    cfg_path, data = load_local_config(workspace)
    cursor: Any = data
    for section in parts[:-1]:
        if section not in cursor:
            cursor[section] = {}
        elif not isinstance(cursor[section], dict):
            raise ValueError(f"Cannot traverse into non-table key {section!r}.")
        cursor = cursor[section]

    leaf = parts[-1]
    existing = cursor.get(leaf)
    typed_value = parse_config_value(raw_value, existing=existing)
    cursor[leaf] = typed_value
    save_local_config(cfg_path, data)
    return cfg_path, ".".join(parts), typed_value
