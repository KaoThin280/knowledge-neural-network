"""Dynamic local configuration (`knn.local.toml`) for KNN Local Solo Mode."""

from __future__ import annotations

import copy
import os
from pathlib import Path
import tempfile
from typing import Any

try:
    import tomllib
except ImportError:  # pragma: no cover - Python < 3.11 fallback
    try:
        import tomli as tomllib  # type: ignore[no-redef]
    except ImportError:
        tomllib = None  # type: ignore[assignment]

try:
    import tomli_w
except ImportError:  # pragma: no cover - fallback serializer when tomli_w is absent
    tomli_w = None  # type: ignore[assignment]

from knn.core.config import settings
from knn.core.errors import AppError

MASKED_SECRET = "***"
VALID_MCP_AUTH_MODES = frozenset({"none", "token"})
VALID_APPROVAL_MODES = frozenset({"auto", "review"})
VALID_MCP_PROFILES = frozenset({"compact", "full"})

DEFAULT_LOCAL_CONFIG: dict[str, Any] = {
    "limits": {
        "max_repositories": 0,
        "max_nodes_per_repo": 0,
        "max_json_body_mb": 10,
        "max_import_body_mb": 50,
        "auto_overwrite_max_nodes": 20,
    },
    "mcp": {
        "auth_mode": "none",
        "token": "",
        "default_approval_mode": "auto",
        "default_profile": "compact",
        "include_structured_content": False,
    },
    "llm": {
        "default_model": "ollama-local",
        "timeout_seconds": 60.0,
        "daily_quota": 0,
        "models": [
            {
                "key": "ollama-local",
                "label": "Ollama Local",
                "api_base": "http://host.docker.internal:11434/v1",
                "api_key": "",
                "api_key_env": "",
                "model": "llama3.1",
            },
            {
                "key": "openrouter-deepseek",
                "label": "OpenRouter DeepSeek",
                "api_base": "https://openrouter.ai/api/v1",
                "api_key": "",
                "api_key_env": "OPENROUTER_API_KEY",
                "model": "deepseek/deepseek-v4-flash",
            },
        ],
    },
}


def get_local_config_path(path: Path | str | None = None) -> Path:
    if path is not None:
        return Path(path)
    raw = os.environ.get("KNN_LOCAL_CONFIG_PATH", "").strip() or settings.local_config_path
    return Path(raw)


def _coerce_non_neg_int(value: object, field_name: str, *, min_value: int = 0) -> int:
    if isinstance(value, bool):
        raise AppError(400, "validation_error", f"{field_name} phải là số nguyên.")
    try:
        parsed = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise AppError(400, "validation_error", f"{field_name} phải là số nguyên.") from None
    if parsed < min_value:
        raise AppError(400, "validation_error", f"{field_name} phải >= {min_value}.")
    return parsed


def _coerce_float(value: object, field_name: str, *, min_value: float = 1.0) -> float:
    if isinstance(value, bool):
        raise AppError(400, "validation_error", f"{field_name} phải là số thực.")
    try:
        parsed = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise AppError(400, "validation_error", f"{field_name} phải là số thực.") from None
    if parsed < min_value:
        raise AppError(400, "validation_error", f"{field_name} phải >= {min_value}.")
    return parsed


def _normalize_model_entry(
    raw: object,
    *,
    existing_by_key: dict[str, dict[str, Any]] | None = None,
    strict: bool = True,
) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise AppError(400, "validation_error", "Mỗi cấu hình model LLM phải là một đối tượng.")
    key = str(raw.get("key") or "").strip()
    if not key:
        raise AppError(400, "validation_error", "Thiếu mã định danh (key) cho model LLM.")
    label = str(raw.get("label") or key).strip() or key
    api_base = str(raw.get("api_base") or "").strip()
    if strict and not api_base:
        raise AppError(400, "validation_error", f"Model '{key}' cần cung cấp api_base.")
    model = str(raw.get("model") or "").strip()
    if strict and not model:
        raise AppError(400, "validation_error", f"Model '{key}' cần cung cấp tên model.")
    api_key_env = str(raw.get("api_key_env") or "").strip()

    existing = (existing_by_key or {}).get(key)
    if "api_key" not in raw or raw.get("api_key") is None:
        api_key = str(existing.get("api_key", "")) if existing else ""
    else:
        incoming_key = str(raw.get("api_key") or "").strip()
        if incoming_key == MASKED_SECRET and existing is not None:
            api_key = str(existing.get("api_key", ""))
        elif incoming_key == MASKED_SECRET:
            api_key = ""
        else:
            api_key = incoming_key

    return {
        "key": key,
        "label": label,
        "api_base": api_base,
        "api_key": api_key,
        "api_key_env": api_key_env,
        "model": model,
    }


def _normalize_config(raw: dict[str, Any] | None) -> dict[str, Any]:
    data = raw if isinstance(raw, dict) else {}
    defaults = copy.deepcopy(DEFAULT_LOCAL_CONFIG)

    raw_limits = data.get("limits") if isinstance(data.get("limits"), dict) else {}
    limits = {
        "max_repositories": max(0, int(raw_limits.get("max_repositories", defaults["limits"]["max_repositories"]))),
        "max_nodes_per_repo": max(
            0, int(raw_limits.get("max_nodes_per_repo", defaults["limits"]["max_nodes_per_repo"]))
        ),
        "max_json_body_mb": max(1, int(raw_limits.get("max_json_body_mb", defaults["limits"]["max_json_body_mb"]))),
        "max_import_body_mb": max(
            1, int(raw_limits.get("max_import_body_mb", defaults["limits"]["max_import_body_mb"]))
        ),
        "auto_overwrite_max_nodes": max(
            1, int(raw_limits.get("auto_overwrite_max_nodes", defaults["limits"]["auto_overwrite_max_nodes"]))
        ),
    }

    raw_mcp = data.get("mcp") if isinstance(data.get("mcp"), dict) else {}
    auth_mode = str(raw_mcp.get("auth_mode", defaults["mcp"]["auth_mode"])).strip().lower()
    if auth_mode not in VALID_MCP_AUTH_MODES:
        auth_mode = defaults["mcp"]["auth_mode"]
    approval_mode = (
        str(raw_mcp.get("default_approval_mode", defaults["mcp"]["default_approval_mode"])).strip().lower()
    )
    if approval_mode not in VALID_APPROVAL_MODES:
        approval_mode = defaults["mcp"]["default_approval_mode"]
    default_profile = str(raw_mcp.get("default_profile", defaults["mcp"]["default_profile"])).strip().lower()
    if default_profile not in VALID_MCP_PROFILES:
        default_profile = defaults["mcp"]["default_profile"]
    raw_structured = raw_mcp.get("include_structured_content")
    if isinstance(raw_structured, bool):
        include_structured_content = raw_structured
    elif isinstance(raw_structured, str):
        low_s = raw_structured.strip().lower()
        include_structured_content = low_s in {"1", "true", "yes", "on"}
    else:
        include_structured_content = bool(defaults["mcp"]["include_structured_content"])
    mcp = {
        "auth_mode": auth_mode,
        "token": str(raw_mcp.get("token", defaults["mcp"]["token"]) or "").strip(),
        "default_approval_mode": approval_mode,
        "default_profile": default_profile,
        "include_structured_content": include_structured_content,
    }

    raw_llm = data.get("llm") if isinstance(data.get("llm"), dict) else {}
    raw_models = raw_llm.get("models")
    models: list[dict[str, Any]] = []
    if isinstance(raw_models, list):
        seen_keys: set[str] = set()
        for entry in raw_models:
            if not isinstance(entry, dict):
                continue
            key = str(entry.get("key") or "").strip()
            if not key or key in seen_keys:
                continue
            seen_keys.add(key)
            models.append(_normalize_model_entry(entry, strict=False))
    if not models:
        models = copy.deepcopy(defaults["llm"]["models"])

    model_keys = {m["key"] for m in models}
    default_model = str(raw_llm.get("default_model", defaults["llm"]["default_model"]) or "").strip()
    if default_model not in model_keys:
        default_model = models[0]["key"]

    try:
        timeout_seconds = max(1.0, float(raw_llm.get("timeout_seconds", defaults["llm"]["timeout_seconds"])))
    except (TypeError, ValueError):
        timeout_seconds = float(defaults["llm"]["timeout_seconds"])

    try:
        daily_quota = max(0, int(raw_llm.get("daily_quota", defaults["llm"]["daily_quota"])))
    except (TypeError, ValueError):
        daily_quota = int(defaults["llm"]["daily_quota"])

    llm = {
        "default_model": default_model,
        "timeout_seconds": timeout_seconds,
        "daily_quota": daily_quota,
        "models": models,
    }

    return {"limits": limits, "mcp": mcp, "llm": llm}


def _toml_escape(value: str) -> str:
    escaped = (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )
    return f'"{escaped}"'


def _format_toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    return _toml_escape(str(value))


def _dumps_toml(data: dict[str, Any]) -> str:
    if tomli_w is not None:
        return tomli_w.dumps(data)

    lines: list[str] = []
    for section in ("limits", "mcp"):
        sec_data = data.get(section, {})
        lines.append(f"[{section}]")
        for k, v in sec_data.items():
            lines.append(f"{k} = {_format_toml_value(v)}")
        lines.append("")

    llm = data.get("llm", {})
    lines.append("[llm]")
    for k in ("default_model", "timeout_seconds", "daily_quota"):
        if k in llm:
            lines.append(f"{k} = {_format_toml_value(llm[k])}")
    lines.append("")

    for model in llm.get("models", []):
        lines.append("[[llm.models]]")
        for k in ("key", "label", "api_base", "api_key", "api_key_env", "model"):
            lines.append(f"{k} = {_format_toml_value(model.get(k, ''))}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def _write_toml_atomic(path: Path, data: dict[str, Any]) -> None:
    content = _dumps_toml(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=str(path.parent),
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as tmp_file:
            tmp_file.write(content)
            tmp_file.flush()
            os.fsync(tmp_file.fileno())
            tmp_path = Path(tmp_file.name)
        os.replace(tmp_path, path)
        tmp_path = None
    except OSError:
        # Fallback for single-file Docker bind mounts where os.replace raises EBUSY/EXDEV.
        path.write_text(content, encoding="utf-8")
    finally:
        if tmp_path is not None and tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def _parse_toml_scalar(raw: str) -> Any:
    val = raw.strip()
    if val.startswith('"') and val.endswith('"') and len(val) >= 2:
        inner = val[1:-1]
        return (
            inner.replace("\\n", "\n")
            .replace("\\r", "\r")
            .replace("\\t", "\t")
            .replace('\\"', '"')
            .replace("\\\\", "\\")
        )
    if val.startswith("'") and val.endswith("'") and len(val) >= 2:
        return val[1:-1]
    lower = val.lower()
    if lower == "true":
        return True
    if lower == "false":
        return False
    try:
        return int(val)
    except ValueError:
        pass
    try:
        return float(val)
    except ValueError:
        return val


def _loads_toml(text: str) -> dict[str, Any]:
    if tomllib is not None:
        return tomllib.loads(text)

    # Minimal fallback parser for [section] and [[section.array]] tables when running on Python < 3.11 without tomli.
    root: dict[str, Any] = {}
    current: dict[str, Any] = root
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[[") and line.endswith("]]"):
            path_parts = [p.strip() for p in line[2:-2].split(".") if p.strip()]
            target = root
            for part in path_parts[:-1]:
                target = target.setdefault(part, {})
            arr = target.setdefault(path_parts[-1], [])
            item: dict[str, Any] = {}
            arr.append(item)
            current = item
            continue
        if line.startswith("[") and line.endswith("]"):
            path_parts = [p.strip() for p in line[1:-1].split(".") if p.strip()]
            target = root
            for part in path_parts:
                target = target.setdefault(part, {})
            current = target
            continue
        if "=" in line:
            key, val_part = line.split("=", 1)
            k = key.strip()
            if k:
                # Strip inline comments only outside quoted strings.
                v = val_part.strip()
                if not (v.startswith('"') or v.startswith("'")) and "#" in v:
                    v = v.split("#", 1)[0].strip()
                current[k] = _parse_toml_scalar(v)
    return root


def get_local_config(path: Path | str | None = None) -> dict[str, Any]:
    """Load `knn.local.toml` and merge with defaults."""
    cfg_path = get_local_config_path(path)
    if not cfg_path.exists():
        return copy.deepcopy(DEFAULT_LOCAL_CONFIG)
    try:
        raw_bytes = cfg_path.read_bytes()
        if not raw_bytes.strip():
            return copy.deepcopy(DEFAULT_LOCAL_CONFIG)
        parsed = _loads_toml(raw_bytes.decode("utf-8"))
    except Exception:
        return copy.deepcopy(DEFAULT_LOCAL_CONFIG)
    return _normalize_config(parsed)


def update_local_config(patch: dict[str, Any], path: Path | str | None = None) -> dict[str, Any]:
    """Validate and merge `patch` into `knn.local.toml`, preserving masked secrets."""
    if not isinstance(patch, dict):
        raise AppError(400, "validation_error", "Cấu hình cục bộ phải là đối tượng JSON.")

    current = get_local_config(path)
    updated = copy.deepcopy(current)

    if "limits" in patch and patch["limits"] is not None:
        raw_limits = patch["limits"]
        if not isinstance(raw_limits, dict):
            raise AppError(400, "validation_error", "Mục limits phải là đối tượng JSON.")
        if "max_repositories" in raw_limits:
            updated["limits"]["max_repositories"] = _coerce_non_neg_int(
                raw_limits["max_repositories"], "limits.max_repositories", min_value=0
            )
        if "max_nodes_per_repo" in raw_limits:
            updated["limits"]["max_nodes_per_repo"] = _coerce_non_neg_int(
                raw_limits["max_nodes_per_repo"], "limits.max_nodes_per_repo", min_value=0
            )
        if "max_json_body_mb" in raw_limits:
            updated["limits"]["max_json_body_mb"] = _coerce_non_neg_int(
                raw_limits["max_json_body_mb"], "limits.max_json_body_mb", min_value=1
            )
        if "max_import_body_mb" in raw_limits:
            updated["limits"]["max_import_body_mb"] = _coerce_non_neg_int(
                raw_limits["max_import_body_mb"], "limits.max_import_body_mb", min_value=1
            )
        if "auto_overwrite_max_nodes" in raw_limits:
            updated["limits"]["auto_overwrite_max_nodes"] = _coerce_non_neg_int(
                raw_limits["auto_overwrite_max_nodes"], "limits.auto_overwrite_max_nodes", min_value=1
            )

    if "mcp" in patch and patch["mcp"] is not None:
        raw_mcp = patch["mcp"]
        if not isinstance(raw_mcp, dict):
            raise AppError(400, "validation_error", "Mục mcp phải là đối tượng JSON.")
        if "auth_mode" in raw_mcp and raw_mcp["auth_mode"] is not None:
            mode = str(raw_mcp["auth_mode"]).strip().lower()
            if mode not in VALID_MCP_AUTH_MODES:
                raise AppError(400, "validation_error", "mcp.auth_mode phải là 'none' hoặc 'token'.")
            updated["mcp"]["auth_mode"] = mode
        if "token" in raw_mcp and raw_mcp["token"] is not None:
            incoming_token = str(raw_mcp["token"]).strip()
            if incoming_token != MASKED_SECRET:
                updated["mcp"]["token"] = incoming_token
        if "default_approval_mode" in raw_mcp and raw_mcp["default_approval_mode"] is not None:
            approval = str(raw_mcp["default_approval_mode"]).strip().lower()
            if approval not in VALID_APPROVAL_MODES:
                raise AppError(400, "validation_error", "mcp.default_approval_mode phải là 'auto' hoặc 'review'.")
            updated["mcp"]["default_approval_mode"] = approval
        if "default_profile" in raw_mcp and raw_mcp["default_profile"] is not None:
            profile = str(raw_mcp["default_profile"]).strip().lower()
            if profile not in VALID_MCP_PROFILES:
                raise AppError(400, "validation_error", "mcp.default_profile phải là 'compact' hoặc 'full'.")
            updated["mcp"]["default_profile"] = profile
        if "include_structured_content" in raw_mcp and raw_mcp["include_structured_content"] is not None:
            raw_inc = raw_mcp["include_structured_content"]
            if not isinstance(raw_inc, bool):
                raise AppError(
                    400,
                    "validation_error",
                    "mcp.include_structured_content phải là giá trị boolean (true/false).",
                )
            updated["mcp"]["include_structured_content"] = raw_inc

    if "llm" in patch and patch["llm"] is not None:
        raw_llm = patch["llm"]
        if not isinstance(raw_llm, dict):
            raise AppError(400, "validation_error", "Mục llm phải là đối tượng JSON.")
        if "timeout_seconds" in raw_llm and raw_llm["timeout_seconds"] is not None:
            updated["llm"]["timeout_seconds"] = _coerce_float(
                raw_llm["timeout_seconds"], "llm.timeout_seconds", min_value=1.0
            )
        if "daily_quota" in raw_llm and raw_llm["daily_quota"] is not None:
            updated["llm"]["daily_quota"] = _coerce_non_neg_int(
                raw_llm["daily_quota"], "llm.daily_quota", min_value=0
            )
        if "models" in raw_llm and raw_llm["models"] is not None:
            raw_models = raw_llm["models"]
            if not isinstance(raw_models, list) or len(raw_models) == 0:
                raise AppError(400, "validation_error", "llm.models phải là danh sách không rỗng.")
            existing_by_key = {m["key"]: m for m in current["llm"]["models"]}
            new_models: list[dict[str, Any]] = []
            seen: set[str] = set()
            for entry in raw_models:
                normalized = _normalize_model_entry(entry, existing_by_key=existing_by_key, strict=True)
                if normalized["key"] in seen:
                    raise AppError(400, "validation_error", f"Trùng mã model LLM '{normalized['key']}'.")
                seen.add(normalized["key"])
                new_models.append(normalized)
            updated["llm"]["models"] = new_models

        valid_keys = {m["key"] for m in updated["llm"]["models"]}
        if "default_model" in raw_llm and raw_llm["default_model"] is not None:
            def_model = str(raw_llm["default_model"]).strip()
            if def_model not in valid_keys:
                raise AppError(
                    400,
                    "validation_error",
                    f"llm.default_model '{def_model}' không có trong danh sách models.",
                )
            updated["llm"]["default_model"] = def_model
        elif updated["llm"]["default_model"] not in valid_keys:
            updated["llm"]["default_model"] = updated["llm"]["models"][0]["key"]

    cfg_path = get_local_config_path(path)
    _write_toml_atomic(cfg_path, updated)
    return updated


def get_public_local_config(path: Path | str | None = None) -> dict[str, Any]:
    """Return local config with secrets safely masked for UI responses."""
    cfg = get_local_config(path)
    public_cfg = copy.deepcopy(cfg)
    if public_cfg["mcp"].get("token"):
        public_cfg["mcp"]["token"] = MASKED_SECRET
    for model in public_cfg["llm"].get("models", []):
        if model.get("api_key"):
            model["api_key"] = MASKED_SECRET
    return public_cfg


def resolve_model_api_key(model_entry: dict[str, Any]) -> str:
    """Resolve effective API key for a local LLM model entry (direct key > env var > empty)."""
    if not isinstance(model_entry, dict):
        return ""
    direct = str(model_entry.get("api_key") or "").strip()
    if direct and direct != MASKED_SECRET:
        return direct
    env_name = str(model_entry.get("api_key_env") or "").strip()
    if env_name:
        return os.environ.get(env_name, "").strip()
    return ""
