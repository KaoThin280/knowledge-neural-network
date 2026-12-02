"""Stdio-to-HTTP JSON-RPC 2.0 MCP bridge and local project blueprint scanner."""

from __future__ import annotations

import ast
import hashlib
import json
import math
import os
import re
import stat
import subprocess
import sys
import tokenize
import unicodedata
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

DEFAULT_MCP_URL = "http://127.0.0.1:8000/mcp"
VALID_MCP_PROFILES = frozenset({"compact", "full"})


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Keep the bearer credential on the configured MCP endpoint.
        return None


def _rpc_error(request_id, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _parse_optional_bool(raw: str | bool | None) -> bool | None:
    if raw is None:
        return None
    if isinstance(raw, bool):
        return raw
    cleaned = raw.strip().lower()
    if not cleaned:
        return None
    if cleaned in {"1", "true", "yes", "on"}:
        return True
    if cleaned in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"Expected boolean value (true/false), got: {raw!r}")


def build_mcp_headers(
    token: str = "",
    *,
    profile: str | None = None,
    include_structured: bool | None = None,
) -> dict[str, str]:
    """Build HTTP headers for MCP JSON-RPC requests, including optional profile/wire overrides."""
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    clean_token = token.strip()
    if clean_token:
        headers["Authorization"] = f"Bearer {clean_token}"

    if profile is not None:
        clean_profile = profile.strip().lower()
        if clean_profile:
            if clean_profile not in VALID_MCP_PROFILES:
                raise ValueError(f"MCP profile must be one of {sorted(VALID_MCP_PROFILES)}, got: {profile!r}")
            headers["X-KNN-MCP-Profile"] = clean_profile

    if include_structured is not None:
        headers["X-KNN-MCP-Structured"] = "true" if include_structured else "false"

    return headers


def _send_rpc(item, opener, url: str, headers: dict[str, str], timeout: float):
    if not isinstance(item, dict) or item.get("jsonrpc") != "2.0" or not isinstance(item.get("method"), str):
        return _rpc_error(None, -32600, "Invalid Request")
    request_id = item.get("id")
    data = json.dumps(item).encode("utf-8")
    req = Request(url, data=data, headers=headers, method="POST")
    try:
        try:
            response = opener.open(req, timeout=timeout)
        except HTTPError as exc:
            response = exc
        with response:
            status = response.code
            raw = response.read()
        if "id" not in item:
            if status >= 300:
                print(f"MCP notification returned HTTP {status}", file=sys.stderr)
            return None
        try:
            reply = json.loads(raw)
        except (UnicodeError, ValueError):
            reply = None
        if (
            isinstance(reply, dict)
            and reply.get("jsonrpc") == "2.0"
            and "id" in reply
            and reply["id"] == request_id
            and (("error" in reply) != ("result" in reply))
        ):
            return reply
        message = f"Unexpected MCP response (HTTP {status})"
    except (URLError, OSError, HTTPException, ValueError):
        message = "Could not send MCP request to the configured endpoint"
    if "id" in item:
        return _rpc_error(request_id, -32000, message)
    print(message, file=sys.stderr)
    return None


def run_mcp_stdio(
    url: str | None = None,
    token: str | None = None,
    timeout: float | None = None,
    *,
    profile: str | None = None,
    include_structured: bool | None = None,
) -> int:
    """Forward newline-delimited UTF-8 JSON-RPC frames to the configured HTTP MCP server."""
    resolved_url = (url if url is not None else os.environ.get("KNN_MCP_URL", DEFAULT_MCP_URL)).strip()
    resolved_token = (token if token is not None else os.environ.get("KNN_MCP_TOKEN", "")).strip()
    parsed = urlsplit(resolved_url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("MCP URL must be an absolute HTTP(S) URL")

    if timeout is None:
        resolved_timeout = float(os.environ.get("KNN_MCP_TIMEOUT", "60"))
    else:
        resolved_timeout = float(timeout)
    if not math.isfinite(resolved_timeout) or resolved_timeout <= 0:
        raise ValueError("MCP timeout must be a finite positive number")

    resolved_profile = profile if profile is not None else os.environ.get("KNN_MCP_PROFILE")
    resolved_structured = (
        include_structured
        if include_structured is not None
        else _parse_optional_bool(os.environ.get("KNN_MCP_STRUCTURED"))
    )
    headers = build_mcp_headers(
        resolved_token,
        profile=resolved_profile,
        include_structured=resolved_structured,
    )

    opener = build_opener(_NoRedirects())
    for line in sys.stdin.buffer:
        if not line.strip():
            continue
        try:
            payload = json.loads(line.decode("utf-8"))
        except (UnicodeError, ValueError):
            reply = _rpc_error(None, -32700, "Parse error")
        else:
            if isinstance(payload, list) and payload:
                replies = [_send_rpc(item, opener, resolved_url, headers, resolved_timeout) for item in payload]
                reply = [item for item in replies if item is not None] or None
            else:
                reply = _send_rpc(payload, opener, resolved_url, headers, resolved_timeout)
        if reply is not None:
            sys.stdout.buffer.write(
                json.dumps(reply, ensure_ascii=False).encode("utf-8", "backslashreplace") + b"\n"
            )
            sys.stdout.buffer.flush()
    return 0


LANGUAGES = {
    ".py": "Python",
    ".js": "JavaScript",
    ".jsx": "JavaScript",
    ".mjs": "JavaScript",
    ".cjs": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".mts": "TypeScript",
    ".cts": "TypeScript",
    ".sql": "SQL",
}

JS_EXTENSIONS = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")
JS_ESM_TO_TS_MAP = {
    ".js": (".ts", ".tsx", ".js", ".jsx"),
    ".jsx": (".tsx", ".jsx", ".ts", ".js"),
    ".mjs": (".mts", ".mjs"),
    ".cjs": (".cts", ".cjs"),
}

IGNORED_DIRS = {
    "__pycache__",
    "node_modules",
    "venv",
    "env",
    "dist",
    "build",
    "coverage",
    "htmlcov",
    "out",
    "site-packages",
    "vendor",
    "target",
}

JS_NON_CODE = re.compile(
    r"//[^\n]*|/\*.*?(?:\*/|\Z)|'(?:\\.|[^'\\])*'|"
    r'"(?:\\.|[^"\\])*"|`(?:\\.|[^`\\])*`',
    re.DOTALL,
)
JS_DECLARATION = re.compile(
    r"\b(?:function\b\s*\*?\s*|(?:class|interface|type|enum|namespace|const|let|var)\s+)"
    r"([A-Za-z_$][\w$]*)"
)
JS_IMPORT_FROM = re.compile(
    r"""\b(?:import|export)\s+(?:type\s+)?[^;'"`\n]{1,300}?\bfrom\s*(['"])([^'"\n]+)\1"""
)
JS_IMPORT_SIDE_EFFECT = re.compile(
    r"""(?:^|[;\n])\s*import\s*(['"])([^'"\n]+)\1"""
)
JS_DYNAMIC_OR_REQUIRE = re.compile(
    r"""\b(?:import|require)\s*\(\s*(['"])([^'"\n]+)\1\s*\)"""
)

SQL_TOKEN = re.compile(
    r"--[^\n]*|/\*.*?(?:\*/|\Z)|'(?:''|[^'])*'|"
    r"(?P<tag>\$(?:[A-Za-z_]\w*)?\$).*?(?P=tag)|"
    r'"(?:""|[^"])*"|[^\W\d][\w$]*|[^\s]',
    re.DOTALL,
)
SQL_IDENTIFIER = r'(?:"(?:""|[^"])+"|[^\W\d][\w$]*)'
SQL_QUALIFIED_IDENT = rf"({SQL_IDENTIFIER}(?:\s*\.\s*{SQL_IDENTIFIER})*)"
SQL_DECLARATION = re.compile(
    r"\bCREATE\s+(?:OR\s+REPLACE\s+)?(?:(?:TEMP(?:ORARY)?|UNIQUE|MATERIALIZED|UNLOGGED)\s+)*"
    r"(?:TABLE|VIEW|INDEX|FUNCTION|PROCEDURE|TRIGGER|TYPE|SCHEMA|SEQUENCE)\s+"
    r"(?:CONCURRENTLY\s+)?(?:IF\s+NOT\s+EXISTS\s+)?"
    rf"{SQL_QUALIFIED_IDENT}",
    re.IGNORECASE,
)
SQL_CREATE_TABLE = re.compile(
    r"\bCREATE\s+(?:(?:TEMP(?:ORARY)?|UNLOGGED)\s+)*TABLE\s+"
    r"(?:IF\s+NOT\s+EXISTS\s+)?"
    rf"{SQL_QUALIFIED_IDENT}",
    re.IGNORECASE,
)
SQL_REFERENCES = re.compile(rf"\bREFERENCES\s+{SQL_QUALIFIED_IDENT}", re.IGNORECASE)
SQL_ALTER_TABLE = re.compile(
    rf"\bALTER\s+TABLE\s+(?:IF\s+EXISTS\s+)?(?:ONLY\s+)?{SQL_QUALIFIED_IDENT}",
    re.IGNORECASE,
)
SQL_CREATE_INDEX_ON = re.compile(
    r"\bCREATE\s+(?:UNIQUE\s+)?INDEX\s+(?:CONCURRENTLY\s+)?(?:IF\s+NOT\s+EXISTS\s+)?"
    rf"(?:{SQL_IDENTIFIER}\s+)?ON\s+(?:ONLY\s+)?{SQL_QUALIFIED_IDENT}",
    re.IGNORECASE,
)
SQL_VIEW_STATEMENT = re.compile(
    r"\bCREATE\s+(?:OR\s+REPLACE\s+)?(?:(?:TEMP(?:ORARY)?|MATERIALIZED)\s+)*VIEW\s+"
    rf"(?:IF\s+NOT\s+EXISTS\s+)?{SQL_QUALIFIED_IDENT}\s+AS\b([^;]*)",
    re.IGNORECASE,
)
SQL_FROM_OR_JOIN = re.compile(rf"\b(?:FROM|JOIN)\s+(?:ONLY\s+)?{SQL_QUALIFIED_IDENT}", re.IGNORECASE)

# Cross-language SQL DML patterns (matched strictly against declared SQL tables).
DML_INSERT_RE = re.compile(r"""\bINSERT\s+INTO\s+(?:[A-Za-z_]\w*\.)?"?([A-Za-z_]\w*)"?""", re.IGNORECASE)
DML_UPDATE_RE = re.compile(
    r"""\bUPDATE\s+(?:ONLY\s+)?(?:[A-Za-z_]\w*\.)?"?([A-Za-z_]\w*)"?\s+(?:(?:AS\s+)?[A-Za-z_]\w*\s+)?SET\b""",
    re.IGNORECASE,
)
DML_DELETE_RE = re.compile(
    r"""\bDELETE\s+FROM\s+(?:ONLY\s+)?(?:[A-Za-z_]\w*\.)?"?([A-Za-z_]\w*)"?""",
    re.IGNORECASE,
)
DML_SELECT_SIGNAL_RE = re.compile(r"\bSELECT\b", re.IGNORECASE)
DML_READ_TABLE_RE = re.compile(
    r"""\b(?:FROM|JOIN)\s+(?:ONLY\s+)?(?:[A-Za-z_]\w*\.)?"?([A-Za-z_]\w*)"?""",
    re.IGNORECASE,
)

_GIT_SHA_RE = re.compile(r"^[0-9a-fA-F]{7,64}$")
_SQL_STOPWORDS = frozenset(
    {
        "select",
        "from",
        "where",
        "join",
        "table",
        "values",
        "set",
        "into",
        "update",
        "delete",
        "insert",
        "create",
        "alter",
        "index",
        "view",
        "dual",
        "unnest",
        "lateral",
        "generate_series",
    }
)


def compute_file_hash(path: Path) -> str:
    """Return a 16-char CRLF-normalized SHA-256 hex digest for drift detection."""
    raw = path.read_bytes()
    normalized = raw.replace(b"\r\n", b"\n")
    return hashlib.sha256(normalized).hexdigest()[:16]


def _read_git_head_fallback(root: Path) -> str | None:
    """Resolve HEAD commit SHA from .git metadata without requiring the git binary."""
    git_entry = root / ".git"
    if git_entry.is_file():
        try:
            first_line = git_entry.read_text(encoding="utf-8", errors="ignore").splitlines()[0].strip()
        except (OSError, IndexError):
            return None
        if first_line.lower().startswith("gitdir:"):
            target = first_line.split(":", 1)[1].strip()
            git_dir = Path(target)
            if not git_dir.is_absolute():
                git_dir = (root / git_dir).resolve()
        else:
            return None
    elif git_entry.is_dir():
        git_dir = git_entry
    else:
        return None

    head_file = git_dir / "HEAD"
    if not head_file.is_file():
        return None
    try:
        head_content = head_file.read_text(encoding="utf-8", errors="ignore").strip()
    except OSError:
        return None
    if _GIT_SHA_RE.match(head_content):
        return head_content.lower()
    if head_content.startswith("ref:"):
        ref_name = head_content.split(":", 1)[1].strip()
        ref_path = git_dir / ref_name
        if ref_path.is_file():
            try:
                sha = ref_path.read_text(encoding="utf-8", errors="ignore").strip()
                if _GIT_SHA_RE.match(sha):
                    return sha.lower()
            except OSError:
                return None
        packed_refs = git_dir / "packed-refs"
        if packed_refs.is_file():
            try:
                for line in packed_refs.read_text(encoding="utf-8", errors="ignore").splitlines():
                    line = line.strip()
                    if not line or line.startswith(("#", "^")):
                        continue
                    parts = line.split()
                    if len(parts) >= 2 and parts[1] == ref_name and _GIT_SHA_RE.match(parts[0]):
                        return parts[0].lower()
            except OSError:
                return None
    return None


def detect_git_commit(root: Path) -> str | None:
    """Return the current Git HEAD commit SHA for `root`, or None if unavailable."""
    try:
        res = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        sha = (res.stdout or "").strip()
        if res.returncode == 0 and _GIT_SHA_RE.match(sha):
            return sha.lower()
    except (OSError, subprocess.SubprocessError):
        pass
    return _read_git_head_fallback(root)


def _normalize_sql_ident(raw: str) -> str:
    cleaned = re.sub(r"\s*\.\s*", ".", raw.strip())
    parts = [part.strip().strip('"').replace('""', '"').lower() for part in cleaned.split(".")]
    return ".".join(part for part in parts if part)


def _bare_sql_table(normalized_ident: str) -> str:
    return normalized_ident.rsplit(".", 1)[-1] if "." in normalized_ident else normalized_ident


def analyze_python_file(path: Path) -> tuple[list[str], list[tuple[int, str | None, list[str]]], list[str]]:
    """Parse a Python file once via AST to extract symbols, imports, and candidate SQL strings."""
    with tokenize.open(path) as source:
        tree = ast.parse(source.read(), filename=str(path))

    symbols: list[str] = []
    definitions = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
    for node in tree.body:
        if isinstance(node, definitions):
            symbols.append(node.name)
            if isinstance(node, ast.ClassDef):
                symbols.extend(
                    f"{node.name}.{child.name}"
                    for child in node.body
                    if isinstance(child, definitions)
                )

    imports: list[tuple[int, str | None, list[str]]] = []
    sql_strings: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name:
                    imports.append((0, alias.name, []))
        elif isinstance(node, ast.ImportFrom):
            names = [alias.name for alias in node.names if alias.name and alias.name != "*"]
            imports.append((int(node.level or 0), node.module, names))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            val = node.value
            if len(val) >= 12 and (
                DML_SELECT_SIGNAL_RE.search(val)
                or DML_INSERT_RE.search(val)
                or DML_UPDATE_RE.search(val)
                or DML_DELETE_RE.search(val)
            ):
                sql_strings.append(val)

    return symbols, imports, sql_strings


def python_symbols(path: Path) -> list[str]:
    symbols, _imports, _sql_strings = analyze_python_file(path)
    return symbols


def _extract_js_imports_and_strings(source: str) -> tuple[list[str], list[str], str]:
    """Strip comments while preserving string literals safely; extract JS/TS imports & SQL strings."""
    # Replace comments with spaces and keep non-import string literals masked in `code_only`,
    # while recording string literals separately for SQL scanning and checking imports only in real code.
    code_chunks: list[str] = []
    strings: list[str] = []
    masked_chunks: list[str] = []
    pos = 0
    for match in JS_NON_CODE.finditer(source):
        start, end = match.span()
        if start > pos:
            segment = source[pos:start]
            code_chunks.append(segment)
            masked_chunks.append(segment)
        token = match.group()
        if token.startswith(("//", "/*")):
            code_chunks.append(" ")
            masked_chunks.append(" ")
        else:
            # Preserve string literal in code_chunks ONLY if it is a short single-line quote
            # that could be a module specifier; replace multiline/other strings with placeholder
            # so fake "import './x'" inside template/string literals never matches.
            inner = token[1:-1]
            if len(inner) >= 12 and (
                DML_SELECT_SIGNAL_RE.search(inner)
                or DML_INSERT_RE.search(inner)
                or DML_UPDATE_RE.search(inner)
                or DML_DELETE_RE.search(inner)
            ):
                strings.append(inner)
            masked_chunks.append(" ")
            if token[0] in ("'", '"') and "\n" not in inner and len(inner) <= 240:
                code_chunks.append(token)
            else:
                code_chunks.append('""')
        pos = end
    if pos < len(source):
        tail = source[pos:]
        code_chunks.append(tail)
        masked_chunks.append(tail)

    code_for_imports = "".join(code_chunks)
    code_without_strings = "".join(masked_chunks)

    specifiers: list[str] = []
    seen: set[str] = set()
    for pattern in (JS_IMPORT_FROM, JS_IMPORT_SIDE_EFFECT, JS_DYNAMIC_OR_REQUIRE):
        for m in pattern.finditer(code_for_imports):
            spec = m.group(2).strip()
            if spec and spec not in seen:
                seen.add(spec)
                specifiers.append(spec)

    return specifiers, strings, code_without_strings


def analyze_sql_file(path: Path) -> tuple[list[str], list[str], list[tuple[str, str]]]:
    """Extract SQL declarations, created table names, and (relation_type, referenced_table) pairs."""
    source = path.read_text(encoding="utf-8-sig")
    tokens: list[str] = []
    for match in SQL_TOKEN.finditer(source):
        token = match.group()
        if token.startswith(("--", "/*")):
            continue
        tokens.append("?" if token.startswith(("'", "$")) else token)
    normalized_sql = " ".join(tokens)

    declarations = [re.sub(r"\s+\.\s+", ".", name) for name in SQL_DECLARATION.findall(normalized_sql)]
    created_tables = [_normalize_sql_ident(name) for name in SQL_CREATE_TABLE.findall(normalized_sql)]

    refs: list[tuple[str, str]] = []
    for pattern in (SQL_REFERENCES, SQL_ALTER_TABLE, SQL_CREATE_INDEX_ON):
        for raw_name in pattern.findall(normalized_sql):
            norm = _normalize_sql_ident(raw_name)
            if norm:
                refs.append(("depends_on", norm))
    for _view_name, view_body in SQL_VIEW_STATEMENT.findall(normalized_sql):
        for raw_name in SQL_FROM_OR_JOIN.findall(view_body):
            norm = _normalize_sql_ident(raw_name)
            if norm:
                refs.append(("reads_from", norm))

    return declarations, created_tables, refs


def file_symbols(path: Path, language: str) -> list[str]:
    if language == "Python":
        return python_symbols(path)
    if language == "SQL":
        declarations, _tables, _refs = analyze_sql_file(path)
        return declarations
    source = path.read_text(encoding="utf-8-sig")
    return JS_DECLARATION.findall(JS_NON_CODE.sub(" ", source))


def _strip_json_comments(raw: str) -> str:
    """Remove // and /* */ comments from tsconfig.json/jsconfig.json while preserving strings."""
    out: list[str] = []
    pos = 0
    for match in JS_NON_CODE.finditer(raw):
        start, end = match.span()
        if start > pos:
            out.append(raw[pos:start])
        token = match.group()
        if token.startswith(("//", "/*")):
            out.append(" ")
        else:
            out.append(token)
        pos = end
    if pos < len(raw):
        out.append(raw[pos:])
    return "".join(out)


def _load_js_path_aliases(root: Path) -> tuple[str, list[tuple[str, list[str]]]]:
    """Best-effort loader for tsconfig.json / jsconfig.json compilerOptions.baseUrl & paths."""
    for cfg_name in ("tsconfig.json", "jsconfig.json"):
        cfg_path = root / cfg_name
        if not cfg_path.is_file():
            continue
        try:
            raw = _strip_json_comments(cfg_path.read_text(encoding="utf-8-sig"))
            # Tolerate trailing commas in tsconfig/jsconfig.
            raw = re.sub(r",\s*([}\]])", r"\1", raw)
            parsed = json.loads(raw)
        except (OSError, UnicodeError, ValueError):
            continue
        if not isinstance(parsed, dict):
            continue
        compiler = parsed.get("compilerOptions")
        if not isinstance(compiler, dict):
            continue
        base_url = str(compiler.get("baseUrl") or ".").strip().replace("\\", "/").strip("/")
        raw_paths = compiler.get("paths")
        aliases: list[tuple[str, list[str]]] = []
        if isinstance(raw_paths, dict):
            for pat, targets in raw_paths.items():
                if isinstance(pat, str) and isinstance(targets, list):
                    clean_targets = [str(t).strip().replace("\\", "/") for t in targets if isinstance(t, str) and t.strip()]
                    if clean_targets:
                        aliases.append((pat.strip(), clean_targets))
        return base_url, aliases
    return "", []


def _normalize_posix_rel(path_str: str) -> str | None:
    """Collapse `.` and `..` segments cleanly; return None if escaping repo root."""
    parts: list[str] = []
    for seg in path_str.replace("\\", "/").split("/"):
        if not seg or seg == ".":
            continue
        if seg == "..":
            if not parts:
                return None
            parts.pop()
        else:
            parts.append(seg)
    return "/".join(parts)


def _detect_python_source_roots(py_rel_paths: list[str]) -> list[str]:
    """Identify Python package source roots (e.g., '', 'src', 'backend/src', 'cli')."""
    py_set = set(py_rel_paths)
    roots: set[str] = {""}
    for rel in py_rel_paths:
        parts = rel.split("/")
        if parts[-1] == "__init__.py" and len(parts) >= 2:
            # Walk up while parent directories are packages (contain __init__.py).
            pkg_idx = len(parts) - 2
            while pkg_idx > 0:
                parent_init = "/".join(parts[:pkg_idx] + ["__init__.py"])
                if parent_init in py_set:
                    pkg_idx -= 1
                else:
                    break
            source_root = "/".join(parts[:pkg_idx])
            roots.add(source_root)
        for idx, segment in enumerate(parts[:-1]):
            if segment == "src":
                roots.add("/".join(parts[: idx + 1]))
    return sorted(roots, key=lambda item: (-len(item), item))


def _build_python_module_index(
    py_file_to_ref: dict[str, str],
) -> tuple[dict[str, list[tuple[str, str]]], dict[str, str]]:
    """Map dotted Python module names -> [(rel_path, node_ref), ...] across detected source roots."""
    rel_paths = sorted(py_file_to_ref.keys())
    source_roots = _detect_python_source_roots(rel_paths)
    mod_index: dict[str, list[tuple[str, str]]] = {}

    def _add(mod_name: str, rel: str, ref: str) -> None:
        bucket = mod_index.setdefault(mod_name, [])
        entry = (rel, ref)
        if entry not in bucket:
            bucket.append(entry)

    for rel in rel_paths:
        ref = py_file_to_ref[rel]
        for sroot in source_roots:
            if sroot:
                prefix = sroot + "/"
                if not rel.startswith(prefix):
                    continue
                sub = rel[len(prefix) :]
            else:
                sub = rel
            if not sub.endswith(".py"):
                continue
            no_ext = sub[:-3]
            parts = no_ext.split("/")
            if parts[-1] == "__init__":
                pkg_parts = parts[:-1]
                if pkg_parts:
                    _add(".".join(pkg_parts), rel, ref)
            else:
                _add(".".join(parts), rel, ref)
    return mod_index, py_file_to_ref


def _pick_nearest_target(src_rel: str, candidates: list[tuple[str, str]]) -> str | None:
    if not candidates:
        return None
    if len(candidates) == 1:
        return candidates[0][1]
    src_parts = src_rel.split("/")

    def _score(item: tuple[str, str]) -> tuple[int, str]:
        cand_parts = item[0].split("/")
        common = 0
        for a, b in zip(src_parts, cand_parts):
            if a == b:
                common += 1
            else:
                break
        return (-common, item[0])

    return min(candidates, key=_score)[1]


def _resolve_python_import(
    src_rel: str,
    level: int,
    module: str | None,
    names: list[str],
    mod_index: dict[str, list[tuple[str, str]]],
    py_file_to_ref: dict[str, str],
) -> set[str]:
    targets: set[str] = set()
    if level >= 1:
        parts = src_rel.split("/")
        parent_parts = parts[:-1]
        up = level - 1
        if up > len(parent_parts):
            return targets
        base_parts = parent_parts[: len(parent_parts) - up] if up > 0 else list(parent_parts)

        def _try_rel_path(segments: list[str]) -> str | None:
            if not segments:
                return None
            file_cand = "/".join(segments) + ".py"
            if file_cand in py_file_to_ref:
                return py_file_to_ref[file_cand]
            init_cand = "/".join(segments) + "/__init__.py"
            if init_cand in py_file_to_ref:
                return py_file_to_ref[init_cand]
            return None

        mod_segs = [seg for seg in (module or "").split(".") if seg]
        if mod_segs:
            matched_child = False
            for name in names:
                hit = _try_rel_path(base_parts + mod_segs + [name])
                if hit:
                    targets.add(hit)
                    matched_child = True
            if not matched_child:
                hit = _try_rel_path(base_parts + mod_segs)
                if hit:
                    targets.add(hit)
        else:
            for name in names:
                hit = _try_rel_path(base_parts + [name])
                if hit:
                    targets.add(hit)
        return targets

    if not module:
        return targets

    matched_child = False
    for name in names:
        full_mod = f"{module}.{name}"
        if full_mod in mod_index:
            hit = _pick_nearest_target(src_rel, mod_index[full_mod])
            if hit:
                targets.add(hit)
                matched_child = True
    if not matched_child:
        if module in mod_index:
            hit = _pick_nearest_target(src_rel, mod_index[module])
            if hit:
                targets.add(hit)
        elif "." in module:
            parent_mod = module.rsplit(".", 1)[0]
            if parent_mod in mod_index:
                hit = _pick_nearest_target(src_rel, mod_index[parent_mod])
                if hit:
                    targets.add(hit)
    return targets


def _resolve_js_import(
    src_rel: str,
    specifier: str,
    js_file_to_ref: dict[str, str],
    base_url: str,
    path_aliases: list[tuple[str, list[str]]],
) -> str | None:
    spec = specifier.split("?", 1)[0].split("#", 1)[0].strip()
    if not spec:
        return None

    candidate_bases: list[str] = []
    if spec.startswith(("./", "../")):
        src_dir = src_rel.rsplit("/", 1)[0] if "/" in src_rel else ""
        joined = f"{src_dir}/{spec}" if src_dir else spec
        norm = _normalize_posix_rel(joined)
        if norm:
            candidate_bases.append(norm)
    elif spec.startswith("/"):
        norm = _normalize_posix_rel(spec.lstrip("/"))
        if norm:
            candidate_bases.append(norm)
    else:
        for pat, targets in path_aliases:
            if "*" in pat:
                prefix, suffix = pat.split("*", 1)
                if spec.startswith(prefix) and spec.endswith(suffix):
                    middle = spec[len(prefix) : len(spec) - len(suffix) if suffix else len(spec)]
                    for tgt in targets:
                        expanded = tgt.replace("*", middle)
                        joined = f"{base_url}/{expanded}" if base_url else expanded
                        norm = _normalize_posix_rel(joined)
                        if norm:
                            candidate_bases.append(norm)
            elif spec == pat:
                for tgt in targets:
                    joined = f"{base_url}/{tgt}" if base_url else tgt
                    norm = _normalize_posix_rel(joined)
                    if norm:
                        candidate_bases.append(norm)
        if base_url and not candidate_bases:
            norm = _normalize_posix_rel(f"{base_url}/{spec}")
            if norm:
                candidate_bases.append(norm)

    for base in candidate_bases:
        if base in js_file_to_ref:
            return js_file_to_ref[base]
        # Handle TypeScript ESM imports referencing `.js` for `.ts`/`.tsx` source files.
        for ext, remapped in JS_ESM_TO_TS_MAP.items():
            if base.endswith(ext):
                stem = base[: -len(ext)]
                for alt in remapped:
                    cand = stem + alt
                    if cand in js_file_to_ref:
                        return js_file_to_ref[cand]
        for ext in JS_EXTENSIONS:
            cand = base + ext
            if cand in js_file_to_ref:
                return js_file_to_ref[cand]
        for ext in JS_EXTENSIONS:
            cand = f"{base}/index{ext}"
            if cand in js_file_to_ref:
                return js_file_to_ref[cand]
    return None


def _extract_sql_dml_refs(text: str, known_tables: dict[str, str]) -> set[tuple[str, str]]:
    """Extract (relation_type, target_ref) from SQL DML string literals matched against known tables."""
    hits: set[tuple[str, str]] = set()
    for pattern in (DML_INSERT_RE, DML_UPDATE_RE, DML_DELETE_RE):
        for match in pattern.finditer(text):
            tbl = match.group(1).lower()
            if tbl in known_tables and tbl not in _SQL_STOPWORDS:
                hits.add(("writes_to", known_tables[tbl]))
    if DML_SELECT_SIGNAL_RE.search(text):
        for match in DML_READ_TABLE_RE.finditer(text):
            tbl = match.group(1).lower()
            if tbl in known_tables and tbl not in _SQL_STOPWORDS:
                hits.add(("reads_from", known_tables[tbl]))
    return hits


def scan_directory(
    root: Path,
    *,
    include_edges: bool = True,
    include_hashes: bool = True,
) -> dict:
    """Scan a project directory using Python stdlib only into a KNN project blueprint."""
    if not root.is_dir():
        raise ValueError(f"Not a directory: {root}")

    groups: dict[tuple[str, str], dict] = {}
    stack: set[str] = set()
    file_to_group: dict[str, tuple[str, str]] = {}
    py_imports_by_file: dict[str, list[tuple[int, str | None, list[str]]]] = {}
    js_imports_by_file: dict[str, list[str]] = {}
    sql_refs_by_file: dict[str, list[tuple[str, str]]] = {}
    sql_tables_by_file: dict[str, list[str]] = {}
    dml_strings_by_file: dict[str, list[str]] = {}

    def warn(error) -> None:
        print(f"[scan] {error}", file=sys.stderr)

    def linked(path: Path) -> bool:
        return path.is_symlink() or bool(
            getattr(path.lstat(), "st_file_attributes", 0)
            & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
        )

    for folder, dirs, files in os.walk(root, onerror=warn):
        directory = Path(folder)
        dirs[:] = sorted(
            d
            for d in dirs
            if not d.startswith(".")
            and d.casefold() not in IGNORED_DIRS
            and not d.casefold().endswith(".egg-info")
            and not linked(directory / d)
        )
        for filename in sorted(files):
            path = directory / filename
            language = LANGUAGES.get(path.suffix.lower())
            if not language or filename.startswith(".") or filename.endswith(".min.js"):
                continue
            relative = path.relative_to(root).as_posix()
            if linked(path) or not path.is_file():
                continue
            if len(relative) > 500:
                warn(f"Path exceeds the 500-character anchor limit: {relative}")
                continue
            key = (path.parent.relative_to(root).as_posix(), language)
            bucket = groups.setdefault(key, {"paths": [], "symbols": set(), "hashes": {}})
            bucket["paths"].append(relative)
            file_to_group[relative] = key
            stack.add(language)

            if include_hashes:
                try:
                    bucket["hashes"][relative] = compute_file_hash(path)
                except OSError as exc:
                    warn(f"{relative}: could not hash file ({exc})")

            try:
                if language == "Python":
                    syms, imports, sql_strings = analyze_python_file(path)
                    bucket["symbols"].update(s for s in syms if len(s) <= 240)
                    if include_edges:
                        if imports:
                            py_imports_by_file[relative] = imports
                        if sql_strings:
                            dml_strings_by_file[relative] = sql_strings
                elif language == "SQL":
                    decls, created_tables, refs = analyze_sql_file(path)
                    bucket["symbols"].update(s for s in decls if len(s) <= 240)
                    if include_edges:
                        if created_tables:
                            sql_tables_by_file[relative] = created_tables
                        if refs:
                            sql_refs_by_file[relative] = refs
                else:
                    source = path.read_text(encoding="utf-8-sig")
                    specifiers, sql_strings, code_without_strings = _extract_js_imports_and_strings(source)
                    syms = JS_DECLARATION.findall(code_without_strings)
                    bucket["symbols"].update(s for s in syms if len(s) <= 240)
                    if include_edges:
                        if specifiers:
                            js_imports_by_file[relative] = specifiers
                        if sql_strings:
                            dml_strings_by_file[relative] = sql_strings
            except (OSError, UnicodeError, SyntaxError, ValueError, RecursionError) as exc:
                warn(f"{relative}: {exc}; keeping file anchor")

    commit_sha = detect_git_commit(root)

    nodes = []
    used_names: set[str] = set()
    group_to_ref: dict[tuple[str, str], str] = {}
    for (folder, language), bucket in sorted(groups.items()):
        paths = bucket["paths"]
        symbols = bucket["symbols"]
        hashes = bucket["hashes"]
        label = f"{language} · {folder}"
        digest = hashlib.sha256(label.encode("utf-8")).hexdigest()[:16]
        ref = f"module_{digest}"
        group_to_ref[(folder, language)] = ref

        normalized = unicodedata.normalize("NFC", label.casefold())
        name = label
        if len(name) > 160 or normalized in used_names:
            name = f"{label[:140]} [{digest}]"
        used_names.add(unicodedata.normalize("NFC", name.casefold()))
        sql = language == "SQL"

        metadata: dict[str, object] = {
            "node_type": "data_model" if sql else "module",
            "files": sorted(paths),
            "symbols": sorted(symbols),
        }
        if commit_sha:
            metadata["commit_sha"] = commit_sha
        if include_hashes and hashes:
            metadata["file_hashes"] = {p: hashes[p] for p in sorted(hashes)}

        nodes.append(
            {
                "ref": ref,
                "name": name,
                "brief": f"{len(paths)} {language} source file(s) in {folder}"[:600],
                "categories": ["Data Model" if sql else "Module"],
                "metadata": metadata,
            }
        )

    if len(nodes) > 500:
        warn(f"Generated {len(nodes)} nodes (exceeds default Server Mode KNN_NODE_QUOTA=500).")

    edges: list[dict] = []
    if include_edges and group_to_ref:
        file_to_ref = {rel: group_to_ref[grp] for rel, grp in file_to_group.items()}
        edge_set: set[tuple[str, str, str]] = set()

        def _add_edge(src_ref: str, dst_ref: str, relation_type: str) -> None:
            if src_ref and dst_ref and src_ref != dst_ref:
                edge_set.add((src_ref, dst_ref, relation_type))

        # 1) Python AST import edges
        py_file_to_ref = {rel: ref for rel, ref in file_to_ref.items() if file_to_group[rel][1] == "Python"}
        if py_imports_by_file and py_file_to_ref:
            mod_index, _ = _build_python_module_index(py_file_to_ref)
            for src_rel, imports in py_imports_by_file.items():
                src_ref = file_to_ref[src_rel]
                for level, module, names in imports:
                    for dst_ref in _resolve_python_import(src_rel, level, module, names, mod_index, py_file_to_ref):
                        _add_edge(src_ref, dst_ref, "depends_on")

        # 2) JS/TS import edges
        js_file_to_ref = {
            rel: ref
            for rel, ref in file_to_ref.items()
            if file_to_group[rel][1] in ("JavaScript", "TypeScript")
        }
        if js_imports_by_file and js_file_to_ref:
            base_url, path_aliases = _load_js_path_aliases(root)
            for src_rel, specifiers in js_imports_by_file.items():
                src_ref = file_to_ref[src_rel]
                for spec in specifiers:
                    dst_ref = _resolve_js_import(src_rel, spec, js_file_to_ref, base_url, path_aliases)
                    if dst_ref:
                        _add_edge(src_ref, dst_ref, "depends_on")

        # 3) SQL DDL/FK/View edges + cross-language SQL table read/write edges
        table_to_ref: dict[str, str] = {}
        bare_table_to_ref: dict[str, str] = {}
        for sql_rel in sorted(sql_tables_by_file.keys()):
            owner_ref = file_to_ref[sql_rel]
            for tbl in sql_tables_by_file[sql_rel]:
                table_to_ref.setdefault(tbl, owner_ref)
                bare = _bare_sql_table(tbl)
                if len(bare) >= 3 and bare not in _SQL_STOPWORDS:
                    bare_table_to_ref.setdefault(bare, owner_ref)

        if table_to_ref or bare_table_to_ref:
            for src_rel, refs in sql_refs_by_file.items():
                src_ref = file_to_ref[src_rel]
                for relation_type, target_tbl in refs:
                    dst_ref = table_to_ref.get(target_tbl) or bare_table_to_ref.get(_bare_sql_table(target_tbl))
                    if dst_ref:
                        _add_edge(src_ref, dst_ref, relation_type)

            if bare_table_to_ref:
                for src_rel, sql_strings in dml_strings_by_file.items():
                    src_ref = file_to_ref[src_rel]
                    for text in sql_strings:
                        for relation_type, dst_ref in _extract_sql_dml_refs(text, bare_table_to_ref):
                            _add_edge(src_ref, dst_ref, relation_type)

        edges = [
            {
                "from": src_ref,
                "to": dst_ref,
                "is_directed": True,
                "relation_type": relation_type,
            }
            for src_ref, dst_ref, relation_type in sorted(edge_set)
        ]

    name = root.name or "Project"
    blueprint: dict[str, object] = {
        "project_name": name[:120],
        "project_root_name": name,
        "tech_stack": sorted(stack),
        "nodes": nodes,
        "edges": edges,
        "conflict_strategy": "merge_append",
        "auto_link": False,
    }
    if commit_sha:
        blueprint["last_synced_commit"] = commit_sha
    return blueprint
