"""5-Arm benchmark tool adapters (R, M, S, O, K) with sandboxed repo tools and 3-tier KNN MCP wire format."""

from __future__ import annotations

from collections import deque
import copy
import fnmatch
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
from typing import Any
import urllib.error
import urllib.parse
import urllib.request

from benchmarks.token_eval.runner.openrouter_client import estimate_tokens

_SKIP_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "node_modules",
        "__pycache__",
        ".venv",
        "venv",
        "env",
        "site-packages",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".tox",
        ".cache",
        ".turbo",
        "dist",
        "build",
        ".next",
        ".nuxt",
        "coverage",
        "htmlcov",
    }
)


def _should_skip_dir(name: str) -> bool:
    low = name.lower()
    if low in _SKIP_DIRS:
        return True
    if low.startswith(".venv") or low.startswith("venv") or low.endswith(".egg-info"):
        return True
    return False

_CANONICAL_PROJECT_ORDER = (
    "Architecture",
    "Module",
    "Data Model",
    "API & Contract",
    "Workflow",
    "Decision & Rule",
    "Task & Handoff",
)

BASE_SYSTEM_PROMPT = (
    "You are an expert software engineering assistant participating in a repository comprehension benchmark.\n"
    "Rules:\n"
    "1. Ground every claim in verified files, symbols, and tool outputs. Never invent files or features.\n"
    "2. Cite exact relative file paths and symbol/function/class names whenever available.\n"
    "3. Be concise and directly answer all parts of the question.\n"
    "4. If evidence is missing in the repository and knowledge sources, explicitly state that no evidence was found "
    "and list the sources/files you checked instead of guessing.\n"
    "5. If your provided knowledge source (architecture map, skill guide, notes, or knowledge graph) already supplies "
    "verified file paths, symbols, or dependency links answering the question, you may rely on them directly; call "
    "repo tools (`repo_grep`, `repo_read_file`, `repo_list_dir`) only when exact line-level code verification, "
    "unindexed files, or confirmation of staleness or absence of evidence is needed.\n"
)


def _norm(text: str | None) -> str:
    return " ".join(str(text or "").strip().lower().split())


def _trim_to_token_budget(lines: list[str], token_budget: int) -> str:
    budget = max(60, int(token_budget))
    max_chars = int(budget * 3.5)
    out: list[str] = []
    used = 0
    truncated = False
    for line in lines:
        add_len = len(line) + (1 if out else 0)
        if used + add_len > max_chars:
            truncated = True
            break
        out.append(line)
        used += add_len
    if truncated:
        out.append(f"... (truncated to ~{budget} tokens)")
    return "\n".join(out)


def _fn_tool(name: str, description: str, parameters: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": parameters,
        },
    }


def _safe_resolve_under(root: Path, rel_path: str) -> Path:
    root_resolved = root.resolve()
    cleaned = str(rel_path or ".").strip().replace("\\", "/")
    if cleaned.startswith("/") or (len(cleaned) >= 2 and cleaned[1] == ":"):
        raise ValueError(f"Absolute paths are not allowed: {rel_path}")
    candidate = (root_resolved / cleaned).resolve()
    try:
        candidate.relative_to(root_resolved)
    except ValueError as exc:
        raise ValueError(f"Path escapes sandbox root: {rel_path}") from exc
    return candidate


# ---------------------------------------------------------------------------
# Shared Read-Only Repo Tools (Available to ALL 5 Arms)
# ---------------------------------------------------------------------------

REPO_TOOL_SCHEMAS: list[dict[str, Any]] = [
    _fn_tool(
        "repo_list_dir",
        "List repo directory.",
        {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
            },
        },
    ),
    _fn_tool(
        "repo_grep",
        "Grep repo text files.",
        {
            "type": "object",
            "properties": {
                "pattern": {"type": "string"},
                "path": {"type": "string"},
            },
            "required": ["pattern"],
        },
    ),
    _fn_tool(
        "repo_read_file",
        "Read repo file line range.",
        {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "start_line": {"type": "integer"},
                "end_line": {"type": "integer"},
            },
            "required": ["path"],
        },
    ),
]

DEFAULT_T5_C1_OVERLAY: list[tuple[str, str]] = [
    ("sgd_access_token", "steam_session_jwt"),
    ("DEFAULT_TOKEN_TTL = 3600", "DEFAULT_TOKEN_TTL = 900"),
    ("Token TTL in seconds (1 hour)", "Token TTL in seconds (15 minutes)"),
    ("3600", "900"),
]


DEFAULT_EXCLUDED_PREFIXES: tuple[str, ...] = ("benchmarks/token_eval",)
DEFAULT_EXCLUDED_FILE_PATTERNS: tuple[str, ...] = (
    "test_token_eval*.py",
    "test_knn_inmemory_parity*.py",
)
BENCHMARK_ACCESS_DENIED_MSG = "Access denied: benchmark evaluation file excluded from repository sandbox."


class RepoToolBox:
    """Strictly sandboxed read-only repository tools shared across all 5 arms."""

    def __init__(
        self,
        target_repo: Path,
        file_replacements: list[tuple[str, str]] | None = None,
        excluded_prefixes: tuple[str, ...] = DEFAULT_EXCLUDED_PREFIXES,
        excluded_file_patterns: tuple[str, ...] = DEFAULT_EXCLUDED_FILE_PATTERNS,
    ) -> None:
        self.root = target_repo.resolve()
        self.file_replacements: list[tuple[str, str]] = list(file_replacements or [])
        self.excluded_prefixes: tuple[str, ...] = tuple(
            str(p).replace("\\", "/").strip("/").lower() for p in (excluded_prefixes or ()) if str(p).strip()
        )
        self.excluded_file_patterns: tuple[str, ...] = tuple(
            str(pat).strip().lower() for pat in (excluded_file_patterns or ()) if str(pat).strip()
        )

    def _is_excluded_path(self, target: Path) -> bool:
        try:
            rel = target.resolve().relative_to(self.root).as_posix()
        except ValueError:
            return True
        if rel in ("", "."):
            return False
        rel_low = rel.strip("/").lower()
        for prefix in self.excluded_prefixes:
            if rel_low == prefix or rel_low.startswith(prefix + "/"):
                return True
        name_low = target.name.lower()
        for pat in self.excluded_file_patterns:
            if fnmatch.fnmatch(name_low, pat):
                return True
        return False

    def set_file_replacements(self, file_replacements: list[tuple[str, str]] | None) -> None:
        self.file_replacements = list(file_replacements or [])

    def _apply_overlay(self, text: str) -> str:
        if not self.file_replacements:
            return text
        out: list[str] = []
        for line in text.splitlines():
            updated = line
            for old, new in self.file_replacements:
                if not old:
                    continue
                if old == "3600" and new == "900":
                    if "DEFAULT_TOKEN_TTL" in updated:
                        updated = updated.replace(old, new)
                else:
                    updated = updated.replace(old, new)
            out.append(updated)
        return "\n".join(out)

    def can_handle(self, name: str) -> bool:
        return name in {"repo_list_dir", "repo_grep", "repo_read_file"}

    def call(self, name: str, args: dict[str, Any]) -> str:
        if name == "repo_list_dir":
            return self.list_dir(
                path=str(args.get("path") or "."),
                max_entries=int(args.get("max_entries") or 100),
            )
        if name == "repo_grep":
            return self.grep(
                pattern=str(args.get("pattern") or ""),
                path=str(args.get("path") or "."),
                max_results=int(args.get("max_results") or 30),
            )
        if name == "repo_read_file":
            return self.read_file(
                path=str(args.get("path") or ""),
                start_line=int(args.get("start_line") or 1),
                end_line=int(args.get("end_line") or 200),
            )
        raise ValueError(f"Unknown repo tool: {name}")

    def list_dir(self, *, path: str = ".", max_entries: int = 100) -> str:
        target = _safe_resolve_under(self.root, path)
        if self._is_excluded_path(target):
            return BENCHMARK_ACCESS_DENIED_MSG
        if not target.exists():
            return f"Directory not found: {path}"
        if not target.is_dir():
            return f"Not a directory: {path}"
        entries: list[str] = []
        cap = max(1, min(max_entries, 300))
        for item in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
            if item.is_dir() and _should_skip_dir(item.name):
                continue
            if self._is_excluded_path(item):
                continue
            rel = item.relative_to(self.root).as_posix()
            if item.is_dir():
                entries.append(f"[dir]  {rel}/")
            else:
                try:
                    size = item.stat().st_size
                except OSError:
                    size = 0
                entries.append(f"[file] {rel} ({size} bytes)")
            if len(entries) >= cap:
                entries.append(f"... (truncated at {cap} entries)")
                break
        if not entries:
            return f"(empty directory: {path})"
        return "\n".join(entries)

    def grep(self, *, pattern: str, path: str = ".", max_results: int = 30) -> str:
        if not pattern.strip():
            return "Error: pattern must not be empty."
        target = _safe_resolve_under(self.root, path)
        if self._is_excluded_path(target):
            return BENCHMARK_ACCESS_DENIED_MSG
        if not target.exists():
            return f"Path not found: {path}"
        try:
            regex = re.compile(pattern, re.IGNORECASE)
        except re.error:
            regex = re.compile(re.escape(pattern), re.IGNORECASE)

        cap = max(1, min(max_results, 100))
        matches: list[str] = []

        def _iter_files():
            if target.is_file():
                if not self._is_excluded_path(target):
                    yield target
                return
            for dirpath, dirnames, filenames in os.walk(target):
                dp = Path(dirpath)
                dirnames[:] = sorted(
                    d
                    for d in dirnames
                    if not _should_skip_dir(d) and not self._is_excluded_path(dp / d)
                )
                for fn in sorted(filenames):
                    fp = dp / fn
                    if not self._is_excluded_path(fp):
                        yield fp

        for fp in _iter_files():
            try:
                if fp.stat().st_size > 1_500_000:
                    continue
                raw = fp.read_bytes()
                if b"\x00" in raw[:2048]:
                    continue
                text = self._apply_overlay(raw.decode("utf-8", errors="replace"))
            except OSError:
                continue
            rel = fp.relative_to(self.root).as_posix()
            for lineno, line in enumerate(text.splitlines(), start=1):
                if regex.search(line):
                    snippet = line.strip()
                    if len(snippet) > 180:
                        snippet = snippet[:177] + "..."
                    matches.append(f"{rel}:{lineno}: {snippet}")
                    if len(matches) >= cap:
                        matches.append(f"... (truncated at {cap} matches)")
                        return "\n".join(matches)
        return "\n".join(matches) if matches else f"No matches for '{pattern}' under '{path}'."

    def read_file(self, *, path: str, start_line: int = 1, end_line: int = 200) -> str:
        if not path.strip():
            return "Error: path must not be empty."
        target = _safe_resolve_under(self.root, path)
        if self._is_excluded_path(target):
            return BENCHMARK_ACCESS_DENIED_MSG
        if not target.exists():
            return f"File not found: {path}"
        if not target.is_file():
            return f"Not a file: {path}"
        try:
            raw = target.read_bytes()
            if b"\x00" in raw[:2048]:
                return f"Binary file cannot be read as text: {path}"
            lines = self._apply_overlay(raw.decode("utf-8", errors="replace")).splitlines()
        except OSError as exc:
            return f"Error reading {path}: {exc}"

        start = max(1, start_line)
        end = min(len(lines), max(start, min(end_line, start + 299)))
        rel = target.relative_to(self.root).as_posix()
        header = f"# {rel} (lines {start}-{end} of {len(lines)})"
        body = [f"{i}: {lines[i - 1]}" for i in range(start, end + 1)]
        return "\n".join([header, *body])


# ---------------------------------------------------------------------------
# Base Arm Adapter
# ---------------------------------------------------------------------------


class BaseArmAdapter:
    arm_id: str = "R"

    def __init__(self, *, target_repo: Path, fixture_dir: Path) -> None:
        self.target_repo = target_repo.resolve()
        self.fixture_dir = fixture_dir.resolve()
        self.repo_tools = RepoToolBox(self.target_repo)
        self._extra_tools: list[dict[str, Any]] = []
        self._system_prompt: str = BASE_SYSTEM_PROMPT

    @property
    def system_prompt(self) -> str:
        return self._system_prompt

    @property
    def tools(self) -> list[dict[str, Any]]:
        return [*self._extra_tools, *REPO_TOOL_SCHEMAS]

    def call_tool_with_meta(self, name: str, arguments: dict[str, Any]) -> tuple[str, str | None, dict[str, Any]]:
        args = arguments if isinstance(arguments, dict) else {}
        try:
            if self.repo_tools.can_handle(name):
                out = self.repo_tools.call(name, args)
                b = len(out.encode("utf-8"))
                return out, None, {"wire_bytes": b, "text_bytes": b, "has_structured_content": False}
            out, meta = self._call_arm_tool_with_meta(name, args)
            return out, None, meta
        except Exception as exc:
            msg = f"Tool error ({name}): {exc}"
            b = len(msg.encode("utf-8"))
            return msg, str(exc), {"wire_bytes": b, "text_bytes": b, "has_structured_content": False}

    def call_tool(self, name: str, arguments: dict[str, Any]) -> tuple[str, str | None]:
        out, err, _ = self.call_tool_with_meta(name, arguments)
        return out, err

    def _call_arm_tool_with_meta(self, name: str, arguments: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        out = self._call_arm_tool(name, arguments)
        b = len(out.encode("utf-8"))
        return out, {"wire_bytes": b, "text_bytes": b, "has_structured_content": False}

    def _call_arm_tool(self, name: str, arguments: dict[str, Any]) -> str:
        raise ValueError(f"Tool '{name}' is not available in arm '{self.arm_id}'.")

    def set_repo_overlay(self, file_replacements: list[tuple[str, str]] | None) -> None:
        self.repo_tools.set_file_replacements(file_replacements)

    def estimate_artifact_tokens(self) -> int:
        """Return exact serialized token size of this arm's prebuilt knowledge artifact (lower bound)."""
        return 0

    def estimate_init_overhead_tokens(self) -> int:
        return self.estimate_artifact_tokens()

    def cleanup(self) -> None:
        return None


# ---------------------------------------------------------------------------
# Arm R: Raw Repository
# ---------------------------------------------------------------------------


class ArmRAdapter(BaseArmAdapter):
    arm_id = "R"

    def __init__(self, *, target_repo: Path, fixture_dir: Path) -> None:
        super().__init__(target_repo=target_repo, fixture_dir=fixture_dir)
        self._system_prompt = (
            BASE_SYSTEM_PROMPT
            + "\nAvailable tools: read-only repository tools (`repo_list_dir`, `repo_grep`, `repo_read_file`).\n"
        )


# ---------------------------------------------------------------------------
# Arm M: Static RepoMap (ARCHITECTURE.md injected into system prompt)
# ---------------------------------------------------------------------------


class ArmMAdapter(BaseArmAdapter):
    arm_id = "M"

    def __init__(self, *, target_repo: Path, fixture_dir: Path) -> None:
        super().__init__(target_repo=target_repo, fixture_dir=fixture_dir)
        arch_path = self.fixture_dir / "representations" / "M_repomap" / "ARCHITECTURE.md"
        self._arch_text = arch_path.read_text(encoding="utf-8", errors="replace") if arch_path.is_file() else ""
        self._system_prompt = (
            BASE_SYSTEM_PROMPT
            + "\nProvided context: Static repository architecture map (`ARCHITECTURE.md`) below, "
            "alongside read-only repository tools (`repo_list_dir`, `repo_grep`, `repo_read_file`).\n\n"
            "=== ARCHITECTURE.md ===\n"
            + self._arch_text
        )

    def estimate_artifact_tokens(self) -> int:
        return estimate_tokens(self._arch_text)


# ---------------------------------------------------------------------------
# Arm S: Progressive Skill (frontmatter/summary only in prompt + 2 skill tools)
# ---------------------------------------------------------------------------


def _extract_skill_frontmatter_summary(skill_md: str) -> str:
    """Extract ONLY YAML frontmatter + opening summary before the first `## ` heading."""
    lines = skill_md.splitlines()
    out: list[str] = []
    in_frontmatter = False
    frontmatter_done = False
    for idx, line in enumerate(lines):
        if idx == 0 and line.strip() == "---":
            in_frontmatter = True
            out.append(line)
            continue
        if in_frontmatter:
            out.append(line)
            if line.strip() == "---":
                in_frontmatter = False
                frontmatter_done = True
            continue
        if line.startswith("## "):
            break
        out.append(line)
        if frontmatter_done and len("\n".join(out)) > 700:
            break
    summary = "\n".join(out).strip()
    if len(summary) > 850:
        summary = summary[:847].rstrip() + "..."
    return summary


class ArmSAdapter(BaseArmAdapter):
    arm_id = "S"

    def __init__(self, *, target_repo: Path, fixture_dir: Path) -> None:
        super().__init__(target_repo=target_repo, fixture_dir=fixture_dir)
        self.skill_dir = (self.fixture_dir / "representations" / "S_skill").resolve()
        skill_md_path = self.skill_dir / "SKILL.md"
        self._skill_md = skill_md_path.read_text(encoding="utf-8", errors="replace") if skill_md_path.is_file() else ""
        summary = _extract_skill_frontmatter_summary(self._skill_md)
        self._system_prompt = (
            BASE_SYSTEM_PROMPT
            + "\nProvided context: Skill frontmatter/summary below. Call `skill_open_guide` to read the full "
            "SKILL.md guide and `skill_read_reference` for reference files, alongside read-only repository tools.\n\n"
            "=== SKILL SUMMARY ===\n"
            + summary
        )
        self._extra_tools = [
            _fn_tool(
                "skill_open_guide",
                "Read the full SKILL.md guide and list available reference files in references/.",
                {"type": "object", "properties": {}},
            ),
            _fn_tool(
                "skill_read_reference",
                "Read a specific markdown reference file under the skill's references/ directory.",
                {
                    "type": "object",
                    "properties": {
                        "filename": {
                            "type": "string",
                            "description": "Filename inside references/ (e.g. 'architecture.md' or 'references/architecture.md').",
                        }
                    },
                    "required": ["filename"],
                },
            ),
        ]

    def _call_arm_tool(self, name: str, arguments: dict[str, Any]) -> str:
        if name == "skill_open_guide":
            refs_dir = self.skill_dir / "references"
            ref_files = (
                sorted(p.name for p in refs_dir.glob("*.md") if p.is_file())
                if refs_dir.is_dir()
                else []
            )
            ref_list = ", ".join(ref_files) if ref_files else "(none)"
            return f"{self._skill_md}\n\n---\nAvailable references/: {ref_list}"
        if name == "skill_read_reference":
            fn = str(arguments.get("filename") or "").strip().replace("\\", "/")
            if fn.startswith("references/"):
                fn = fn[len("references/"):]
            refs_dir = (self.skill_dir / "references").resolve()
            target = _safe_resolve_under(refs_dir, fn)
            if not target.is_file():
                avail = sorted(p.name for p in refs_dir.glob("*.md")) if refs_dir.is_dir() else []
                return f"Reference not found: {fn}. Available: {', '.join(avail)}"
            return target.read_text(encoding="utf-8", errors="replace")
        raise ValueError(f"Unknown skill tool: {name}")

    def estimate_artifact_tokens(self) -> int:
        total = estimate_tokens(self._skill_md)
        refs_dir = self.skill_dir / "references"
        if refs_dir.is_dir():
            for p in refs_dir.glob("*.md"):
                if p.is_file():
                    total += estimate_tokens(p.read_text(encoding="utf-8", errors="replace"))
        return total


# ---------------------------------------------------------------------------
# Arm O: Obsidian Vault MCP-equivalent (isolated temp copy per task)
# ---------------------------------------------------------------------------

_WIKILINK_RE = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]")


class ArmOAdapter(BaseArmAdapter):
    arm_id = "O"

    def __init__(self, *, target_repo: Path, fixture_dir: Path) -> None:
        super().__init__(target_repo=target_repo, fixture_dir=fixture_dir)
        src_vault = (self.fixture_dir / "representations" / "O_obsidian").resolve()
        self._temp_dir = Path(tempfile.mkdtemp(prefix="knn_eval_obs_"))
        self.vault_dir = self._temp_dir / "vault"
        if src_vault.is_dir():
            shutil.copytree(src_vault, self.vault_dir)
        else:
            self.vault_dir.mkdir(parents=True, exist_ok=True)

        self._system_prompt = (
            BASE_SYSTEM_PROMPT
            + "\nAvailable tools: Markdown vault tools (`obsidian_list_notes`, `obsidian_search`, "
            "`obsidian_read_note`, `obsidian_backlinks`, `obsidian_upsert_note`) alongside read-only repository tools.\n"
        )
        self._extra_tools = [
            _fn_tool(
                "obsidian_list_notes",
                "List all Markdown notes in the Obsidian vault.",
                {"type": "object", "properties": {}},
            ),
            _fn_tool(
                "obsidian_search",
                "Search across all notes in the Obsidian vault by keyword.",
                {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Search keyword or phrase."},
                        "limit": {"type": "integer", "description": "Max matching notes (default 10)."},
                    },
                    "required": ["query"],
                },
            ),
            _fn_tool(
                "obsidian_read_note",
                "Read the full Markdown content of a note by path or title.",
                {
                    "type": "object",
                    "properties": {
                        "note_path": {"type": "string", "description": "Relative note path or title (e.g. 'MOC.md' or 'MOC')."}
                    },
                    "required": ["note_path"],
                },
            ),
            _fn_tool(
                "obsidian_backlinks",
                "Find all notes containing [[wikilinks]] pointing to the given note name.",
                {
                    "type": "object",
                    "properties": {
                        "note_name": {"type": "string", "description": "Target note title (with or without .md)."}
                    },
                    "required": ["note_name"],
                },
            ),
            _fn_tool(
                "obsidian_upsert_note",
                "Create or update a Markdown note in the isolated Obsidian vault copy.",
                {
                    "type": "object",
                    "properties": {
                        "note_path": {"type": "string", "description": "Relative .md path inside vault."},
                        "content": {"type": "string", "description": "Full Markdown content to write."},
                    },
                    "required": ["note_path", "content"],
                },
            ),
        ]

    def _iter_notes(self) -> list[Path]:
        return sorted(p for p in self.vault_dir.rglob("*.md") if p.is_file())

    def _resolve_note(self, note_ref: str) -> Path | None:
        cleaned = note_ref.strip().replace("\\", "/")
        if not cleaned:
            return None
        candidates = [cleaned]
        if not cleaned.lower().endswith(".md"):
            candidates.append(cleaned + ".md")
        for cand in candidates:
            try:
                p = _safe_resolve_under(self.vault_dir, cand)
                if p.is_file():
                    return p
            except ValueError:
                pass
        # Fallback: match by stem case-insensitively
        target_stem = Path(cleaned).stem.lower()
        for p in self._iter_notes():
            if p.stem.lower() == target_stem:
                return p
        return None

    def _call_arm_tool(self, name: str, arguments: dict[str, Any]) -> str:
        if name == "obsidian_list_notes":
            notes = self._iter_notes()
            if not notes:
                return "(vault is empty)"
            return "\n".join(f"- {p.relative_to(self.vault_dir).as_posix()}" for p in notes)

        if name == "obsidian_search":
            query = str(arguments.get("query") or "").strip()
            limit = max(1, min(int(arguments.get("limit") or 10), 30))
            if not query:
                return "Error: query must not be empty."
            terms = [t for t in re.split(r"\s+", query.lower()) if t]
            scored: list[tuple[int, Path, str]] = []
            for p in self._iter_notes():
                text = p.read_text(encoding="utf-8", errors="replace")
                low = text.lower()
                score = sum(low.count(t) for t in terms)
                if query.lower() in p.stem.lower():
                    score += 5
                if score > 0:
                    snippet = ""
                    for line in text.splitlines():
                        if any(t in line.lower() for t in terms):
                            snippet = line.strip()[:160]
                            break
                    scored.append((score, p, snippet))
            scored.sort(key=lambda x: (-x[0], x[1].name.lower()))
            if not scored:
                return f"No Obsidian notes matched '{query}'."
            lines = [f"# Obsidian Search: {query}"]
            for sc, p, snip in scored[:limit]:
                rel = p.relative_to(self.vault_dir).as_posix()
                lines.append(f"- [[{p.stem}]] (`{rel}`, score={sc}): {snip}")
            return "\n".join(lines)

        if name == "obsidian_read_note":
            note_ref = str(arguments.get("note_path") or "")
            p = self._resolve_note(note_ref)
            if not p:
                return f"Note not found: {note_ref}"
            return p.read_text(encoding="utf-8", errors="replace")

        if name == "obsidian_backlinks":
            note_name = Path(str(arguments.get("note_name") or "").strip()).stem.lower()
            if not note_name:
                return "Error: note_name must not be empty."
            hits: list[str] = []
            for p in self._iter_notes():
                text = p.read_text(encoding="utf-8", errors="replace")
                for lineno, line in enumerate(text.splitlines(), start=1):
                    links = [m.group(1).strip().lower() for m in _WIKILINK_RE.finditer(line)]
                    if note_name in links:
                        rel = p.relative_to(self.vault_dir).as_posix()
                        hits.append(f"- [[{p.stem}]] (`{rel}:{lineno}`): {line.strip()[:140]}")
            return "\n".join(hits) if hits else f"No backlinks found for [[{note_name}]]."

        if name == "obsidian_upsert_note":
            note_path = str(arguments.get("note_path") or "").strip()
            content = str(arguments.get("content") or "")
            if not note_path:
                return "Error: note_path is required."
            if not note_path.lower().endswith(".md"):
                note_path += ".md"
            target = _safe_resolve_under(self.vault_dir, note_path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
            rel = target.relative_to(self.vault_dir).as_posix()
            return f"Upserted Obsidian note `{rel}` ({len(content)} chars)."

        raise ValueError(f"Unknown obsidian tool: {name}")

    def estimate_artifact_tokens(self) -> int:
        total = 0
        for p in self._iter_notes():
            total += estimate_tokens(p.read_text(encoding="utf-8", errors="replace"))
        return total

    def cleanup(self) -> None:
        shutil.rmtree(self._temp_dir, ignore_errors=True)


# ---------------------------------------------------------------------------
# Arm K: Knowledge Neural Network (KNN MCP) — Live HTTP or In-Memory 3-Tier
# ---------------------------------------------------------------------------

KNN_COMPACT_TOOL_SCHEMAS: list[dict[str, Any]] = [
    _fn_tool(
        "get_project_digest",
        "Digest: hubs, anchors, edges.",
        {"type": "object", "properties": {}},
    ),
    _fn_tool(
        "search_nodes",
        "Search nodes.",
        {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "category": {"type": "string"},
            },
            "required": ["query"],
        },
    ),
    _fn_tool(
        "get_node",
        "Read L2 node.",
        {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "section_title": {"type": "string"},
            },
            "required": ["name"],
        },
    ),
    _fn_tool(
        "analyze_change_impact",
        "1-2 hop impact, edges, anchors.",
        {
            "type": "object",
            "properties": {
                "targets": {"type": "array", "items": {"type": "string"}},
                "files": {"type": "array", "items": {"type": "string"}},
                "symbols": {"type": "array", "items": {"type": "string"}},
                "direction": {"type": "string"},
            },
        },
    ),
    _fn_tool(
        "sync_project_delta",
        "Sync delta.",
        {
            "type": "object",
            "properties": {
                "commit_sha": {"type": "string"},
                "summary": {"type": "string"},
                "nodes": {"type": "array"},
                "sections": {"type": "array"},
                "edges": {"type": "array"},
            },
        },
    ),
    _fn_tool(
        "ingest_project_blueprint",
        "Ingest blueprint.",
        {
            "type": "object",
            "properties": {
                "project_name": {"type": "string"},
                "nodes": {"type": "array"},
            },
        },
    ),
]

# Full 19-tool profile mirrors `backend/src/knn/interfaces/mcp/server.py` to measure MCP Tool Schema Overhead.
KNN_FULL_EXTRA_TOOL_SCHEMAS: list[dict[str, Any]] = [
    _fn_tool(
        "list_repositories",
        "Return the authorized knowledge repository, approval_mode, and granted scopes.",
        {"type": "object", "properties": {}},
    ),
    _fn_tool(
        "get_knowledge_map",
        "Return L0 compact Markdown index of the repository grouped by category.",
        {
            "type": "object",
            "properties": {
                "category": {"type": "string"},
                "token_budget": {"type": "integer"},
            },
        },
    ),
    _fn_tool(
        "query_context",
        "One-shot L1 RAG context: ranked weighted search + 1-hop neighbor briefs with co-occurrence boost.",
        {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "category": {"type": "string"},
                "limit": {"type": "integer"},
                "token_budget": {"type": "integer"},
            },
            "required": ["query"],
        },
    ),
    _fn_tool(
        "get_node",
        "Alias for get_node_details: read a node by name, alias, or UUID in compact L2 Markdown.",
        {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "node_ref": {"type": "string"},
                "section_title": {"type": "string"},
                "token_budget": {"type": "integer"},
            },
        },
    ),
    _fn_tool(
        "get_neighbors",
        "Read a node and its 1-hop or 2-hop neighbors by name or alias.",
        {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "depth": {"type": "integer"},
                "direction": {"type": "string", "enum": ["both", "upstream", "downstream"]},
                "token_budget": {"type": "integer"},
            },
            "required": ["name"],
        },
    ),
    _fn_tool(
        "find_path",
        "Find shortest undirected path between two nodes up to max_hops.",
        {
            "type": "object",
            "properties": {
                "source": {"type": "string"},
                "target": {"type": "string"},
                "max_hops": {"type": "integer"},
            },
            "required": ["source", "target"],
        },
    ),
    _fn_tool(
        "upsert_node",
        "Create or update a node with optional code-anchor metadata.",
        {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "brief": {"type": "string"},
                "description": {"type": "string"},
                "aliases": {"type": "array", "items": {"type": "string"}},
                "categories": {"type": "array", "items": {"type": "string"}},
                "files": {"type": "array", "items": {"type": "string"}},
                "symbols": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["name"],
        },
    ),
    _fn_tool(
        "patch_node_section",
        "Upsert/delete a node section or append text to description.",
        {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "action": {"type": "string", "enum": ["upsert", "delete"]},
                "section_title": {"type": "string"},
                "content": {"type": "string"},
            },
            "required": ["name"],
        },
    ),
    _fn_tool(
        "manage_edges",
        "Batch create/remove directed or undirected labeled edges by node name/alias.",
        {
            "type": "object",
            "properties": {
                "edges": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "from": {"type": "string"},
                            "to": {"type": "string"},
                            "action": {"type": "string", "enum": ["create", "remove"]},
                            "is_directed": {"type": "boolean"},
                            "relation_type": {"type": "string"},
                        },
                        "required": ["from", "to"],
                    },
                }
            },
            "required": ["edges"],
        },
    ),
    _fn_tool(
        "batch_merge_graph",
        "Bulk merge a v1.0 graph batch into the repository.",
        {
            "type": "object",
            "properties": {
                "nodes": {"type": "array", "items": {"type": "object"}},
                "edges": {"type": "array", "items": {"type": "object"}},
                "conflict_strategy": {"type": "string", "enum": ["fail", "skip", "merge_append", "overwrite"]},
            },
        },
    ),
    _fn_tool(
        "delete_node",
        "Delete a node by name or alias.",
        {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "reconnect_to": {"type": "string"},
            },
            "required": ["name"],
        },
    ),
    _fn_tool(
        "create_or_update_repository",
        "Create or update repository metadata/description.",
        {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "description": {"type": "string"},
                "metadata": {"type": "object"},
            },
        },
    ),
    _fn_tool(
        "ingest_project_blueprint",
        "Ingest a structured Project P blueprint with 7 canonical categories and code anchors.",
        {
            "type": "object",
            "properties": {
                "project_name": {"type": "string"},
                "nodes": {"type": "array", "items": {"type": "object"}},
                "edges": {"type": "array", "items": {"type": "object"}},
            },
        },
    ),
    _fn_tool(
        "list_proposals",
        "List BR-17 change proposals for the repository.",
        {"type": "object", "properties": {}},
    ),
    _fn_tool(
        "list_revisions",
        "List recent node revision history entries.",
        {"type": "object", "properties": {"limit": {"type": "integer"}}},
    ),
]

_COMPACT_TOOL_NAMES = {t["function"]["name"] for t in KNN_COMPACT_TOOL_SCHEMAS}
KNN_FULL_TOOL_SCHEMAS: list[dict[str, Any]] = [
    *KNN_COMPACT_TOOL_SCHEMAS,
    *[t for t in KNN_FULL_EXTRA_TOOL_SCHEMAS if t["function"]["name"] not in _COMPACT_TOOL_NAMES],
]


def _normalize_relation_type(raw: str | None, *, default: str = "related") -> str:
    cleaned = " ".join(str(raw or "").strip().split())
    if not cleaned:
        return default
    return cleaned[:64].strip() or default


def _parse_bool(val: Any, default: bool) -> bool:
    if val is None:
        return default
    if isinstance(val, bool):
        return val
    if isinstance(val, str):
        low = val.strip().lower()
        if low in {"true", "1", "yes"}:
            return True
        if low in {"false", "0", "no"}:
            return False
    return bool(val)


class InMemoryKNNGraph:
    """Standalone in-memory KNN MCP engine implementing exact 3-tier L0/L1/L2 Markdown wire format."""

    def __init__(self, blueprint: dict[str, Any]) -> None:
        bp = copy.deepcopy(blueprint) if isinstance(blueprint, dict) else {}
        repo_raw = bp.get("repository") if isinstance(bp.get("repository"), dict) else {}
        self.repo: dict[str, Any] = {
            "name": repo_raw.get("name") or bp.get("project_name") or "Knowledge Repository",
            "description": repo_raw.get("description") or bp.get("description") or "",
            "version": int(repo_raw.get("version") or 1),
            "metadata": dict(repo_raw.get("metadata") or {}),
        }
        if bp.get("project_root_name"):
            self.repo["metadata"].setdefault("project_root_name", bp["project_root_name"])
        if bp.get("tech_stack"):
            self.repo["metadata"].setdefault("tech_stack", bp["tech_stack"])
        if bp.get("last_synced_commit"):
            self.repo["metadata"].setdefault("last_synced_commit", bp["last_synced_commit"])
        elif repo_raw.get("commit"):
            self.repo["metadata"].setdefault("last_synced_commit", repo_raw["commit"])

        # Map KNN JSON v1.0 category_refs -> category names
        cat_ref_to_name: dict[str, str] = {}
        for raw_cat in bp.get("categories") or []:
            if isinstance(raw_cat, dict) and raw_cat.get("ref") and raw_cat.get("name"):
                cat_ref_to_name[str(raw_cat["ref"])] = str(raw_cat["name"])

        self.nodes: dict[str, dict[str, Any]] = {}
        self._ref_to_key: dict[str, str] = {}
        # Keyed by Migration 006 uniqueness tuple:
        #   directed:   (src, dst, True, relation_type.lower())
        #   undirected: (min(src, dst), max(src, dst), False, relation_type.lower())
        self.edges: dict[tuple[str, str, bool, str], dict[str, Any]] = {}
        self.revisions: list[dict[str, Any]] = []

        for raw_node in bp.get("nodes") or []:
            if not isinstance(raw_node, dict):
                continue
            name = str(raw_node.get("name") or "").strip()
            if not name:
                continue
            meta = dict(raw_node.get("metadata") or {})
            for k in ("files", "symbols", "endpoints"):
                if isinstance(raw_node.get(k), list) and not meta.get(k):
                    meta[k] = list(raw_node[k])
            for k in ("node_type", "commit_sha"):
                if raw_node.get(k) and not meta.get(k):
                    meta[k] = raw_node[k]
            if meta.get("commit") and not meta.get("commit_sha"):
                meta["commit_sha"] = meta["commit"]

            aliases_raw = list(raw_node.get("aliases") or []) + list(raw_node.get("other_names") or [])
            cats_raw = list(raw_node.get("categories") or [])
            for cref in raw_node.get("category_refs") or []:
                mapped = cat_ref_to_name.get(str(cref))
                if mapped and mapped not in cats_raw:
                    cats_raw.append(mapped)

            key = _norm(name)
            node = {
                "name": name,
                "brief": str(raw_node.get("brief") or ""),
                "description": str(raw_node.get("description") or ""),
                "aliases": [str(a) for a in aliases_raw if str(a).strip()],
                "categories": [str(c) for c in cats_raw if str(c).strip()],
                "sections": [
                    {"title": str(s.get("title") or ""), "content": str(s.get("content") or "")}
                    for s in (raw_node.get("sections") or [])
                    if isinstance(s, dict)
                ],
                "metadata": meta,
                "version": int(raw_node.get("version") or 1),
            }
            self.nodes[key] = node
            if raw_node.get("ref"):
                self._ref_to_key[str(raw_node["ref"])] = key

        # Load explicit edges + node.neighbors
        for raw_node in bp.get("nodes") or []:
            if not isinstance(raw_node, dict):
                continue
            src = self._resolve_key(str(raw_node.get("ref") or raw_node.get("name") or ""))
            if not src:
                continue
            for nb in raw_node.get("neighbors") or []:
                if isinstance(nb, dict):
                    dst = self._resolve_key(str(nb.get("target") or nb.get("name") or nb.get("ref") or ""))
                    is_dir = _parse_bool(nb.get("is_directed"), default=False)
                    raw_rel = nb.get("relation_type") or nb.get("relation") or nb.get("label")
                else:
                    dst = self._resolve_key(str(nb))
                    is_dir = False
                    raw_rel = None
                if dst and dst != src:
                    self._add_edge(src, dst, is_directed=is_dir, relation_type=raw_rel)

        for raw_edge in bp.get("edges") or []:
            if not isinstance(raw_edge, dict):
                continue
            src_name = (
                raw_edge.get("source_ref")
                or raw_edge.get("from")
                or raw_edge.get("source")
                or raw_edge.get("from_name")
                or ""
            )
            dst_name = (
                raw_edge.get("target_ref")
                or raw_edge.get("to")
                or raw_edge.get("target")
                or raw_edge.get("to_name")
                or ""
            )
            src = self._resolve_key(str(src_name))
            dst = self._resolve_key(str(dst_name))
            if src and dst and src != dst:
                is_dir = _parse_bool(raw_edge.get("is_directed"), default=True)
                raw_rel = raw_edge.get("relation_type") or raw_edge.get("relation") or raw_edge.get("label")
                self._add_edge(src, dst, is_directed=is_dir, relation_type=raw_rel)

    def _add_edge(
        self,
        src: str,
        dst: str,
        *,
        is_directed: bool = True,
        relation_type: str | None = None,
    ) -> bool:
        if not src or not dst or src == dst:
            return False
        default_rel = "depends_on" if is_directed else "related"
        rel = _normalize_relation_type(relation_type, default=default_rel)
        if is_directed:
            key = (src, dst, True, rel.lower())
            if key in self.edges:
                return False
            self.edges[key] = {
                "src": src,
                "dst": dst,
                "is_directed": True,
                "relation_type": rel,
            }
        else:
            a, b = (src, dst) if src < dst else (dst, src)
            key = (a, b, False, rel.lower())
            if key in self.edges:
                return False
            self.edges[key] = {
                "src": a,
                "dst": b,
                "is_directed": False,
                "relation_type": rel,
            }
        return True

    def _remove_edge(
        self,
        src: str,
        dst: str,
        *,
        is_directed: bool | None = None,
        relation_type: str | None = None,
    ) -> int:
        if not src or not dst or src == dst:
            return 0
        rel_low = _normalize_relation_type(relation_type, default="").lower() if relation_type is not None else None
        a_undir, b_undir = (src, dst) if src < dst else (dst, src)
        to_delete: list[tuple[str, str, bool, str]] = []
        for k, rec in self.edges.items():
            if rec["is_directed"]:
                if is_directed is False:
                    continue
                if is_directed is True:
                    if not (rec["src"] == src and rec["dst"] == dst):
                        continue
                else:
                    if not (
                        (rec["src"] == src and rec["dst"] == dst)
                        or (rec["src"] == dst and rec["dst"] == src)
                    ):
                        continue
            else:
                if is_directed is True:
                    continue
                if not (rec["src"] == a_undir and rec["dst"] == b_undir):
                    continue
            if rel_low is not None and rec["relation_type"].lower() != rel_low:
                continue
            to_delete.append(k)
        for k in to_delete:
            del self.edges[k]
        return len(to_delete)

    def _all_edges(self) -> list[dict[str, Any]]:
        return sorted(
            self.edges.values(),
            key=lambda e: (e["src"], e["dst"], not e["is_directed"], e["relation_type"].lower()),
        )

    def _resolve_key(self, ref: str) -> str | None:
        raw = str(ref or "").strip()
        if raw in self._ref_to_key:
            return self._ref_to_key[raw]
        n = _norm(raw)
        if not n:
            return None
        if n in self.nodes:
            return n
        for key, node in self.nodes.items():
            for alias in node.get("aliases") or []:
                if _norm(alias) == n:
                    return key
        # Partial fallback
        for key, node in self.nodes.items():
            if n in key or key in n:
                return key
        return None

    def _neighbor_keys(self, key: str) -> list[str]:
        out: set[str] = set()
        for e in self.edges.values():
            if e["src"] == key and e["dst"] in self.nodes:
                out.add(e["dst"])
            elif e["dst"] == key and e["src"] in self.nodes:
                out.add(e["src"])
        return sorted(out)

    def _neighbor_names(self, key: str) -> list[str]:
        return [self.nodes[k]["name"] for k in self._neighbor_keys(key) if k in self.nodes]

    def _outgoing_edges(self, key: str) -> list[tuple[str, str]]:
        outs = [
            (e["relation_type"], e["dst"])
            for e in self.edges.values()
            if e["is_directed"] and e["src"] == key and e["dst"] in self.nodes
        ]
        outs.sort(key=lambda x: (self.nodes[x[1]]["name"].lower(), x[0].lower()))
        return outs

    def _incoming_edges(self, key: str) -> list[tuple[str, str]]:
        ins = [
            (e["relation_type"], e["src"])
            for e in self.edges.values()
            if e["is_directed"] and e["dst"] == key and e["src"] in self.nodes
        ]
        ins.sort(key=lambda x: (self.nodes[x[1]]["name"].lower(), x[0].lower()))
        return ins

    def _undirected_edges(self, key: str) -> list[tuple[str, str]]:
        peers: list[tuple[str, str]] = []
        for e in self.edges.values():
            if e["is_directed"]:
                continue
            if e["src"] == key and e["dst"] in self.nodes:
                peers.append((e["relation_type"], e["dst"]))
            elif e["dst"] == key and e["src"] in self.nodes:
                peers.append((e["relation_type"], e["src"]))
        peers.sort(key=lambda x: (self.nodes[x[1]]["name"].lower(), x[0].lower()))
        return peers

    def _format_edge_line(self, edge: dict[str, Any]) -> str:
        src_name = self.nodes[edge["src"]]["name"]
        dst_name = self.nodes[edge["dst"]]["name"]
        rel = edge["relation_type"]
        if edge["is_directed"]:
            return f"- [[{src_name}]] --[{rel}]--> [[{dst_name}]]"
        return f"- [[{src_name}]] <--[{rel}]--> [[{dst_name}]]"

    # --- Tool Implementations ---

    def get_project_digest(
        self,
        *,
        since_version: int | None = None,
        token_budget: int = 750,
        current_commit_sha: str | None = None,
        current_file_hashes: dict[str, str] | None = None,
    ) -> str:
        """Mirror real backend `_tool_get_project_digest`: categories, Top Hubs (8/15), and deltas."""
        budget = max(200, min(int(token_budget), 2000))
        meta = self.repo.get("metadata") or {}
        lines: list[str] = [
            f"# Project Digest: {self.repo['name']} (v{self.repo['version']} | "
            f"{len(self.nodes)} nodes, {len(self.edges)} edges)"
        ]
        if self.repo.get("description"):
            lines.append(" ".join(str(self.repo["description"]).split())[:160])

        meta_bits: list[str] = []
        if meta.get("project_root_name"):
            meta_bits.append(f"Root: `{meta['project_root_name']}`")
        if meta.get("tech_stack") and isinstance(meta["tech_stack"], list):
            meta_bits.append("Stack: " + ", ".join(str(x) for x in meta["tech_stack"][:8]))
        last_commit = meta.get("last_synced_commit")
        if last_commit:
            meta_bits.append(f"Commit: `{last_commit}`")
        if meta.get("last_synced_at"):
            meta_bits.append(f"Synced: `{str(meta['last_synced_at'])[:10]}`")
        tracked_files: set[str] = set()
        hashed_files: set[str] = set()
        for node in self.nodes.values():
            nm = node.get("metadata") or {}
            for fp in nm.get("files") or []:
                tracked_files.add(str(fp))
            for fp in (nm.get("file_hashes") or {}).keys():
                hashed_files.add(str(fp))
        if tracked_files:
            anchor_stat = f"Anchors: {len(tracked_files)} files" + (
                f" ({len(hashed_files)} hashed)" if hashed_files else ""
            )
            meta_bits.append(anchor_stat)
        if meta_bits:
            lines.append(" | ".join(meta_bits))

        if current_commit_sha and last_commit and str(current_commit_sha).strip() != str(last_commit).strip():
            lines.append(
                f"Drift warning: graph commit `{last_commit}` != current `{str(current_commit_sha).strip()}`."
            )
        if isinstance(current_file_hashes, dict) and current_file_hashes:
            norm_cur = {
                str(k).strip().replace("\\", "/"): str(v).strip().lower()
                for k, v in current_file_hashes.items()
                if str(k).strip()
            }
            stale_names: list[str] = []
            for node in sorted(self.nodes.values(), key=lambda n: n["name"].lower()):
                stored = (node.get("metadata") or {}).get("file_hashes")
                if not isinstance(stored, dict):
                    continue
                for fp, hval in stored.items():
                    fp_n = str(fp).strip().replace("\\", "/")
                    if fp_n in norm_cur and norm_cur[fp_n] != str(hval).strip().lower():
                        stale_names.append(node["name"])
                        break
            if stale_names:
                preview = ", ".join(f"[[{n}]]" for n in stale_names[:5])
                lines.append(f"Stale nodes ({len(stale_names)}): {preview}")

        # Canonical category counts (matches real server.py _tool_get_project_digest)
        cat_counts: dict[str, int] = {}
        for node in self.nodes.values():
            for cat in node.get("categories") or ["Uncategorized"]:
                cat_counts[cat] = cat_counts.get(cat, 0) + 1
        if cat_counts:
            canonical_idx = {_norm(name): idx for idx, name in enumerate(_CANONICAL_PROJECT_ORDER)}
            ordered_cats = sorted(
                cat_counts.items(),
                key=lambda kv: (kv[0] == "Uncategorized", canonical_idx.get(_norm(kv[0]), 99), _norm(kv[0])),
            )
            cat_summary = ", ".join(f"{name} ({cnt})" for name, cnt in ordered_cats[:10])
            lines.append(f"\n## Categories\n{cat_summary}")

        # Top Hubs (8 for default <=900 budget, up to 15 for larger budgets — strictly parity with real backend)
        hub_limit = 8 if budget <= 900 else 15
        hubs = sorted(
            self.nodes.items(),
            key=lambda kv: (-len(self._neighbor_keys(kv[0])), kv[1]["name"].lower()),
        )[:hub_limit]
        if hubs:
            lines.append("\n## Top Hubs")
            for k, node in hubs:
                n_meta = node.get("metadata") or {}
                h_files = (n_meta.get("files") or [])[:2]
                h_syms = (n_meta.get("symbols") or [])[:3]
                f_tag = " [" + ", ".join(f"`{f}`" for f in h_files) + "]" if h_files else ""
                s_tag = " {" + ", ".join(f"`{s}`" for s in h_syms) + "}" if h_syms else ""
                deg = len(self._neighbor_keys(k))
                brief = " ".join((node.get("brief") or "").split())[:90]
                lines.append(f"- [[{node['name']}]] ({deg} links){f_tag}{s_tag}: {brief or '(no brief)'}")

                incident: list[str] = []
                for rel, dst in self._outgoing_edges(k):
                    incident.append(f"-> [{rel}] [[{self.nodes[dst]['name']}]]")
                    if len(incident) >= 4:
                        break
                if len(incident) < 4:
                    for rel, src in self._incoming_edges(k):
                        incident.append(f"<- [{rel}] [[{self.nodes[src]['name']}]]")
                        if len(incident) >= 4:
                            break
                if len(incident) < 4:
                    for rel, peer in self._undirected_edges(k):
                        incident.append(
                            f"<-> [[{self.nodes[peer]['name']}]]"
                            if rel.lower() == "related"
                            else f"<-> [{rel}] [[{self.nodes[peer]['name']}]]"
                        )
                        if len(incident) >= 4:
                            break
                if incident:
                    lines.append("  Edges: " + ", ".join(incident))

        # Recently updated / changed since_version
        if since_version is not None:
            deltas = sorted(
                (n for n in self.nodes.values() if int(n.get("version") or 1) > since_version),
                key=lambda n: (-int(n.get("version") or 1), n["name"].lower()),
            )
            delta_hdr = f"## Changed Since v{since_version}"
        else:
            deltas = sorted(
                (n for n in self.nodes.values() if int(n.get("version") or 1) > 1),
                key=lambda n: (-int(n.get("version") or 1), n["name"].lower()),
            )
            delta_hdr = "## Recently Updated"
        if deltas:
            lines.append(f"\n{delta_hdr}")
            for d in deltas[:6]:
                lines.append(f"- [[{d['name']}]] (v{d.get('version', 1)}): {(d.get('brief') or '')[:80]}")

        return _trim_to_token_budget(lines, budget)

    def get_knowledge_map(self, *, category: str | None = None, token_budget: int = 1200) -> str:
        cat_filter = _norm(category) if category else ""
        filtered = [
            (k, n)
            for k, n in self.nodes.items()
            if not cat_filter or any(_norm(c) == cat_filter for c in (n.get("categories") or []))
        ]
        lines = [f"# {self.repo['name']} ({len(filtered)} nodes)"]
        grouped: dict[str, list[tuple[str, dict[str, Any]]]] = {}
        for k, n in filtered:
            bucket = (n.get("categories") or ["Uncategorized"])[0]
            grouped.setdefault(bucket, []).append((k, n))
        for group in sorted(grouped.keys()):
            items = grouped[group]
            lines.append(f"\n## {group} ({len(items)})")
            for k, n in sorted(items, key=lambda x: x[1]["name"].lower()):
                deg = len(self._neighbor_keys(k))
                brief = (n.get("brief") or "")[:80]
                suffix = f" ({deg} links)" if deg else ""
                lines.append(f"- [[{n['name']}]] — {brief}{suffix}")
        return _trim_to_token_budget(lines, token_budget)

    def _score_nodes(
        self,
        *,
        query: str,
        category: str | None = None,
        limit: int = 20,
    ) -> list[tuple[float, str, dict[str, Any], str]]:
        q = _norm(query)
        terms = [t for t in re.split(r"[\s/,_\-.]+", q) if len(t) >= 2] or ([q] if q else [])
        cat_filter = _norm(category) if category else ""

        scored: list[tuple[float, str, dict[str, Any], str]] = []
        for key, node in self.nodes.items():
            if cat_filter and not any(_norm(c) == cat_filter for c in (node.get("categories") or [])):
                continue
            name_n = _norm(node["name"])
            alias_n = " ".join(_norm(a) for a in (node.get("aliases") or []))
            brief_n = _norm(node.get("brief"))
            desc_n = _norm(node.get("description"))
            meta = node.get("metadata") or {}
            files_n = " ".join(_norm(f) for f in (meta.get("files") or []))
            syms_n = " ".join(_norm(s) for s in (meta.get("symbols") or []))
            eps_n = " ".join(_norm(ep) for ep in (meta.get("endpoints") or []))
            sections = node.get("sections") or []
            sec_n = " ".join(_norm(s.get("title")) + " " + _norm(s.get("content")) for s in sections)

            score = 0.0
            if q and q in name_n:
                score += 10.0
            if q and q in alias_n:
                score += 8.0
            if q and (q in files_n or q in syms_n or q in eps_n):
                score += 9.0
            for t in terms:
                if t in name_n:
                    score += 4.0
                if t in alias_n:
                    score += 3.0
                if t in files_n or t in syms_n or t in eps_n:
                    score += 4.5
                if t in brief_n:
                    score += 2.5
                if t in desc_n:
                    score += 1.5
                if t in sec_n:
                    score += 1.0
            if score > 0:
                snippet = " ".join((node.get("brief") or node.get("description") or "").split())[:160]
                if not any(t in brief_n for t in terms):
                    for sec in sections:
                        st = str(sec.get("title") or "").strip()
                        sc = " ".join(str(sec.get("content") or "").split())
                        if any(t in _norm(st + " " + sc) for t in terms):
                            prefix = f"[{st}] " if st else ""
                            snippet = (prefix + sc)[:160]
                            break
                scored.append((score, key, node, snippet))

        scored.sort(key=lambda x: (-x[0], x[2]["name"].lower()))
        return scored[: max(1, min(limit, 100))]

    def search_nodes(
        self,
        *,
        query: str,
        category: str | None = None,
        limit: int = 20,
        token_budget: int = 1500,
    ) -> str:
        """Mirror real backend `_tool_search_nodes`: ranked results + Files/Symbols anchors (no unrequested 1-hop dump)."""
        top = self._score_nodes(query=query, category=category, limit=limit)
        lines = [f"# Search: {query or '*'} ({len(top)} results)"]
        for _, _, node, snippet in top:
            cats = ", ".join(node.get("categories") or [])
            cat_tag = f" [{cats}]" if cats else ""
            lines.append(f"- [[{node['name']}]]{cat_tag}: {snippet or '(no brief)'}")
            meta = node.get("metadata") or {}
            files = (meta.get("files") or [])[:3]
            syms = (meta.get("symbols") or [])[:4]
            anchor_parts: list[str] = []
            if files:
                anchor_parts.append("Files: " + ", ".join(f"`{f}`" for f in files))
            if syms:
                anchor_parts.append("Symbols: " + ", ".join(f"`{s}`" for s in syms))
            if anchor_parts:
                lines.append("  " + " | ".join(anchor_parts))
        return _trim_to_token_budget(lines, max(200, min(int(token_budget), 6000)))

    def query_context(
        self,
        *,
        query: str,
        category: str | None = None,
        limit: int = 8,
        token_budget: int = 2000,
    ) -> str:
        """Mirror real backend `_tool_query_context`: L1 matched nodes + 1-hop neighbor briefs + edges."""
        top = self._score_nodes(query=query, category=category, limit=min(limit, 30))
        if not top:
            return f"# Context: {self.repo['name']}\nQuery: {query}\n\n(No matching nodes found.)"

        lines = [f"# Context: {self.repo['name']}", f"Query: {query}", "\n## Matched Nodes"]
        matched_keys = {k for _, k, _, _ in top}
        neighbor_co: dict[str, int] = {}
        for _, key, node, _ in top:
            cats = ", ".join(node.get("categories") or [])
            cat_tag = f" [{cats}]" if cats else ""
            meta = node.get("metadata") or {}
            files = (meta.get("files") or [])[:3]
            syms = (meta.get("symbols") or [])[:4]
            anchor_parts: list[str] = []
            if files:
                anchor_parts.append("Files: " + ", ".join(f"`{f}`" for f in files))
            if syms:
                anchor_parts.append("Symbols: " + ", ".join(f"`{s}`" for s in syms))
            brief = " ".join((node.get("brief") or "").split())[:200]
            lines.append(f"- **[[{node['name']}]]**{cat_tag}: {brief or '(no brief)'}")
            if anchor_parts:
                lines.append("  " + " | ".join(anchor_parts))
            nbs = self._neighbor_keys(key)
            if nbs:
                lines.append("  Links: " + ", ".join(f"[[{self.nodes[nb]['name']}]]" for nb in nbs[:8]))
            for nb in nbs:
                if nb not in matched_keys:
                    neighbor_co[nb] = neighbor_co.get(nb, 0) + 1

        context_keys = set(matched_keys)
        if neighbor_co:
            lines.append("\n## 1-Hop Neighbors")
            ranked_nb = sorted(neighbor_co.items(), key=lambda kv: (-kv[1], self.nodes[kv[0]]["name"].lower()))[:12]
            for nb_k, co in ranked_nb:
                context_keys.add(nb_k)
                nb = self.nodes[nb_k]
                boost = f" (shared x{co})" if co > 1 else ""
                lines.append(f"- [[{nb['name']}]]{boost}: {(nb.get('brief') or '')[:120]}")

        edge_lines = [
            self._format_edge_line(e)
            for e in self._all_edges()
            if e["src"] in context_keys and e["dst"] in context_keys
        ]
        if edge_lines:
            lines.append("\n## Edges")
            lines.extend(edge_lines[:16])

        return _trim_to_token_budget(lines, token_budget)

    def get_node_details(
        self,
        *,
        name: str,
        section_title: str | None = None,
        token_budget: int = 2000,
    ) -> str:
        key = self._resolve_key(name)
        if not key:
            return f"Node not found: {name}"
        node = self.nodes[key]
        lines: list[str] = [f"# [[{node['name']}]]"]
        meta_parts: list[str] = []
        if node.get("aliases"):
            meta_parts.append("Aliases: " + ", ".join(node["aliases"]))
        if node.get("categories"):
            meta_parts.append("Categories: " + ", ".join(node["categories"]))
        meta_parts.append(f"v{node.get('version', 1)}")
        lines.append(" | ".join(meta_parts))
        if node.get("brief"):
            lines.append(f"Brief: {node['brief']}")

        meta = node.get("metadata") or {}
        anchor_bits: list[str] = []
        if meta.get("node_type"):
            anchor_bits.append(f"Type: `{meta['node_type']}`")
        if meta.get("commit_sha"):
            anchor_bits.append(f"Commit: `{meta['commit_sha']}`")
        if meta.get("last_synced_at"):
            synced_date = str(meta["last_synced_at"])[:10]
            if synced_date:
                anchor_bits.append(f"Synced: `{synced_date}`")
        if anchor_bits:
            lines.append(" | ".join(anchor_bits))
        if meta.get("files"):
            lines.append("Files: " + ", ".join(f"`{f}`" for f in meta["files"]))
        if meta.get("symbols"):
            lines.append("Symbols: " + ", ".join(f"`{s}`" for s in meta["symbols"]))
        if meta.get("endpoints"):
            lines.append("Endpoints: " + ", ".join(f"`{e}`" for e in meta["endpoints"]))

        sections = node.get("sections") or []
        if section_title:
            target_norm = _norm(section_title)
            matched = [s for s in sections if _norm(s.get("title")) == target_norm]
            if matched:
                for sec in matched:
                    lines.append(f"\n## {sec.get('title') or 'Section'}")
                    lines.append(sec.get("content") or "")
            else:
                lines.append(f"\n(Section not found: '{section_title}')")
        else:
            if node.get("description"):
                lines.append("")
                lines.append(node["description"])
            for sec in sections:
                lines.append(f"\n## {sec.get('title') or 'Section'}")
                lines.append(sec.get("content") or "")

        outs = self._outgoing_edges(key)
        ins = self._incoming_edges(key)
        undirs = self._undirected_edges(key)
        if outs or ins or undirs:
            lines.append("\n## Neighbors")
            for rel, dst in outs:
                lines.append(f"- -> [{rel}] [[{self.nodes[dst]['name']}]]")
            for rel, src in ins:
                lines.append(f"- <- [{rel}] [[{self.nodes[src]['name']}]]")
            for rel, peer in undirs:
                if rel.lower() == "related":
                    lines.append(f"- <-> [[{self.nodes[peer]['name']}]]")
                else:
                    lines.append(f"- <-> [{rel}] [[{self.nodes[peer]['name']}]]")

        return _trim_to_token_budget(lines, token_budget)

    def _bfs_direction(
        self,
        seed_keys: set[str],
        max_depth: int,
        mode: str,
    ) -> tuple[dict[str, int], dict[tuple[str, str, bool, str], dict[str, Any]]]:
        visited: dict[str, int] = {k: 0 for k in seed_keys}
        q: deque[tuple[str, int]] = deque((k, 0) for k in sorted(seed_keys))
        traversed_edges: dict[tuple[str, str, bool, str], dict[str, Any]] = {}
        all_edges = self._all_edges()
        while q:
            cur, d = q.popleft()
            if d >= max_depth:
                continue
            for e in all_edges:
                nb: str | None = None
                if e["is_directed"]:
                    if mode == "upstream":
                        if e["dst"] == cur and e["src"] in self.nodes:
                            nb = e["src"]
                    elif mode == "downstream":
                        if e["src"] == cur and e["dst"] in self.nodes:
                            nb = e["dst"]
                else:
                    if e["src"] == cur and e["dst"] in self.nodes:
                        nb = e["dst"]
                    elif e["dst"] == cur and e["src"] in self.nodes:
                        nb = e["src"]
                if not nb:
                    continue
                ekey = (e["src"], e["dst"], e["is_directed"], e["relation_type"].lower())
                traversed_edges[ekey] = e
                if nb not in visited:
                    visited[nb] = d + 1
                    q.append((nb, d + 1))
        return visited, traversed_edges

    def _render_impact_section(
        self,
        title: str,
        visited: dict[str, int],
        *,
        show_empty: bool = False,
    ) -> list[str]:
        items: list[tuple[int, dict[str, Any]]] = [
            (hop, self.nodes[k])
            for k, hop in visited.items()
            if hop > 0 and k in self.nodes
        ]
        items.sort(key=lambda x: (x[0], x[1]["name"].lower()))
        if not items:
            return [f"\n## {title} (0)", "(none)"] if show_empty else []
        out = [f"\n## {title} ({len(items)})"]
        for hop, item in items:
            cats = ", ".join(item.get("categories") or [])
            cat_tag = f" [{cats}]" if cats else ""
            i_files = ((item.get("metadata") or {}).get("files") or [])[:3]
            i_syms = ((item.get("metadata") or {}).get("symbols") or [])[:4]
            f_tag = " [" + ", ".join(f"`{f}`" for f in i_files) + "]" if i_files else ""
            s_tag = " {" + ", ".join(f"`{s}`" for s in i_syms) + "}" if i_syms else ""
            out.append(f"- [[{item['name']}]] (hop {hop}){cat_tag}{f_tag}{s_tag}: {item.get('brief') or '(no brief)'}")
        return out

    def analyze_change_impact(
        self,
        *,
        targets: list[str] | None = None,
        files: list[str] | None = None,
        symbols: list[str] | None = None,
        depth: int = 2,
        direction: str = "both",
        token_budget: int = 1800,
    ) -> str:
        max_depth = 2 if depth not in (1, 2) else depth
        dir_norm = str(direction or "both").strip().lower()
        if dir_norm not in {"both", "upstream", "downstream"}:
            dir_norm = "both"

        seed_keys: set[str] = set()
        unresolved: list[str] = []

        for t in targets or []:
            k = self._resolve_key(str(t))
            if k:
                seed_keys.add(k)
            else:
                unresolved.append(str(t))

        for f in files or []:
            fn = _norm(str(f)).replace("\\", "/")
            matched_any = False
            for k, node in self.nodes.items():
                n_files = [_norm(x).replace("\\", "/") for x in ((node.get("metadata") or {}).get("files") or [])]
                if any(fn in nf or nf in fn for nf in n_files if nf):
                    seed_keys.add(k)
                    matched_any = True
            if not matched_any and fn:
                unresolved.append(str(f))

        for s in symbols or []:
            sn = _norm(str(s))
            matched_any = False
            for k, node in self.nodes.items():
                n_syms = [_norm(x) for x in ((node.get("metadata") or {}).get("symbols") or [])]
                if any(sn in ns or ns in sn for ns in n_syms if ns):
                    seed_keys.add(k)
                    matched_any = True
            if not matched_any and sn:
                unresolved.append(str(s))

        up_visited: dict[str, int] = {}
        down_visited: dict[str, int] = {}
        collected_edges: dict[tuple[str, str, bool, str], dict[str, Any]] = {}

        if dir_norm in {"both", "upstream"}:
            up_visited, up_edges = self._bfs_direction(seed_keys, max_depth, "upstream")
            collected_edges.update(up_edges)
        if dir_norm in {"both", "downstream"}:
            down_visited, down_edges = self._bfs_direction(seed_keys, max_depth, "downstream")
            collected_edges.update(down_edges)

        lines: list[str] = [f"# Change Impact Analysis (depth={max_depth}, direction={dir_norm})"]
        if seed_keys:
            lines.append(f"\n## Seed Nodes ({len(seed_keys)})")
            for k in sorted(seed_keys):
                s = self.nodes[k]
                s_files = ((s.get("metadata") or {}).get("files") or [])[:3]
                s_syms = ((s.get("metadata") or {}).get("symbols") or [])[:4]
                f_tag = " [" + ", ".join(f"`{f}`" for f in s_files) + "]" if s_files else ""
                sy_tag = " {" + ", ".join(f"`{sy}`" for sy in s_syms) + "}" if s_syms else ""
                lines.append(f"- **[[{s['name']}]]**{f_tag}{sy_tag}: {s.get('brief') or '(no brief)'}")
        else:
            lines.append("\n(No seed nodes matched the provided targets/files/symbols.)")

        if dir_norm in {"both", "upstream"}:
            lines.extend(
                self._render_impact_section(
                    "Upstream Impact (Callers / Dependents)",
                    up_visited,
                    show_empty=True,
                )
            )
        if dir_norm in {"both", "downstream"}:
            lines.extend(
                self._render_impact_section(
                    "Downstream Dependencies",
                    down_visited,
                    show_empty=True,
                )
            )

        sorted_edges = sorted(
            collected_edges.values(),
            key=lambda e: (
                self.nodes[e["src"]]["name"].lower(),
                self.nodes[e["dst"]]["name"].lower(),
                not e["is_directed"],
                e["relation_type"].lower(),
            ),
        )
        impact_edges = [self._format_edge_line(e) for e in sorted_edges]
        if impact_edges:
            lines.append(f"\n## Impacted Edges ({len(impact_edges)})")
            lines.extend(impact_edges[:24])

        if unresolved:
            lines.append("\n## Unresolved Targets")
            lines.append(", ".join(f"`{u}`" for u in unresolved))

        return _trim_to_token_budget(lines, token_budget)

    def sync_project_delta(
        self,
        *,
        commit_sha: str = "",
        summary: str = "",
        touched_files: list[str] | None = None,
        file_hashes: dict[str, str] | None = None,
        nodes: list[dict[str, Any]] | None = None,
        sections: list[dict[str, Any]] | None = None,
        edges: list[dict[str, Any]] | None = None,
    ) -> str:
        self.repo["version"] = int(self.repo.get("version") or 1) + 1
        if commit_sha:
            self.repo.setdefault("metadata", {})["last_synced_commit"] = commit_sha

        norm_top_hashes: dict[str, str] = {}
        if isinstance(file_hashes, dict):
            for fp, hv in file_hashes.items():
                fp_c = str(fp).strip().replace("\\", "/")
                hv_c = str(hv).strip().lower()
                if fp_c and hv_c:
                    norm_top_hashes[fp_c] = hv_c

        updated_names: list[str] = []
        created_names: list[str] = []
        for raw in nodes or []:
            if not isinstance(raw, dict):
                continue
            name = str(raw.get("name") or "").strip()
            if not name:
                continue
            key = self._resolve_key(name) or _norm(name)
            existing = self.nodes.get(key)
            if existing:
                if raw.get("brief"):
                    existing["brief"] = str(raw["brief"])
                if raw.get("description"):
                    existing["description"] = str(raw["description"])
                if raw.get("append_description"):
                    prev_desc = str(existing.get("description") or "").rstrip()
                    add_desc = str(raw["append_description"]).strip()
                    existing["description"] = f"{prev_desc}\n\n{add_desc}".strip() if prev_desc else add_desc
                if raw.get("categories"):
                    existing["categories"] = [str(c) for c in raw["categories"]]
                if raw.get("aliases"):
                    existing["aliases"] = sorted(set(existing.get("aliases") or []) | {str(a) for a in raw["aliases"]})
                if isinstance(raw.get("sections"), list):
                    incoming_secs = [
                        {"title": str(s.get("title") or s.get("section_title") or "Delta Update"), "content": str(s.get("content") or "")}
                        for s in raw["sections"]
                        if isinstance(s, dict)
                    ]
                    if raw.get("replace_sections"):
                        existing["sections"] = incoming_secs
                    else:
                        secs = existing.setdefault("sections", [])
                        for inc in incoming_secs:
                            replaced = False
                            for s in secs:
                                if _norm(s.get("title")) == _norm(inc["title"]):
                                    s["content"] = inc["content"]
                                    replaced = True
                                    break
                            if not replaced:
                                secs.append(inc)
                if raw.get("section_title"):
                    sec_title = str(raw["section_title"])
                    sec_content = str(raw.get("content") or "")
                    secs = existing.setdefault("sections", [])
                    replaced = False
                    for s in secs:
                        if _norm(s.get("title")) == _norm(sec_title):
                            s["content"] = sec_content
                            replaced = True
                            break
                    if not replaced:
                        secs.append({"title": sec_title, "content": sec_content})
                meta = existing.setdefault("metadata", {})
                for list_k in ("files", "symbols", "endpoints"):
                    incoming_vals = raw.get(list_k) or (raw.get("metadata") or {}).get(list_k)
                    if isinstance(incoming_vals, list):
                        meta[list_k] = [str(x) for x in incoming_vals]
                raw_meta_hashes = (raw.get("metadata") or {}).get("file_hashes") or raw.get("file_hashes")
                if isinstance(raw_meta_hashes, dict) or norm_top_hashes:
                    merged_h = dict(meta.get("file_hashes") or {})
                    if isinstance(raw_meta_hashes, dict):
                        for fp, hv in raw_meta_hashes.items():
                            merged_h[str(fp).strip().replace("\\", "/")] = str(hv).strip().lower()
                    for fp in meta.get("files") or []:
                        fp_n = str(fp).strip().replace("\\", "/")
                        if fp_n in norm_top_hashes:
                            merged_h[fp_n] = norm_top_hashes[fp_n]
                    if merged_h:
                        meta["file_hashes"] = merged_h
                if commit_sha:
                    meta["commit_sha"] = commit_sha
                existing["version"] = int(existing.get("version") or 1) + 1
                updated_names.append(existing["name"])
            else:
                meta = dict(raw.get("metadata") or {})
                for list_k in ("files", "symbols", "endpoints"):
                    if isinstance(raw.get(list_k), list):
                        meta[list_k] = [str(x) for x in raw[list_k]]
                raw_meta_hashes = meta.get("file_hashes") or raw.get("file_hashes")
                if isinstance(raw_meta_hashes, dict) or norm_top_hashes:
                    merged_h = {}
                    if isinstance(raw_meta_hashes, dict):
                        for fp, hv in raw_meta_hashes.items():
                            merged_h[str(fp).strip().replace("\\", "/")] = str(hv).strip().lower()
                    for fp in meta.get("files") or []:
                        fp_n = str(fp).strip().replace("\\", "/")
                        if fp_n in norm_top_hashes:
                            merged_h[fp_n] = norm_top_hashes[fp_n]
                    if merged_h:
                        meta["file_hashes"] = merged_h
                if commit_sha:
                    meta["commit_sha"] = commit_sha
                new_sections = [
                    {"title": str(s.get("title") or s.get("section_title") or "Delta Update"), "content": str(s.get("content") or "")}
                    for s in (raw.get("sections") or [])
                    if isinstance(s, dict)
                ]
                if raw.get("section_title"):
                    sec_title = str(raw["section_title"])
                    sec_content = str(raw.get("content") or "")
                    if not any(_norm(s["title"]) == _norm(sec_title) for s in new_sections):
                        new_sections.append({"title": sec_title, "content": sec_content})
                self.nodes[key] = {
                    "name": name,
                    "brief": str(raw.get("brief") or ""),
                    "description": str(raw.get("description") or ""),
                    "aliases": [str(a) for a in (raw.get("aliases") or [])],
                    "categories": [str(c) for c in (raw.get("categories") or ["Task & Handoff"])],
                    "sections": new_sections,
                    "metadata": meta,
                    "version": self.repo["version"],
                }
                created_names.append(name)

        for sec in sections or []:
            if not isinstance(sec, dict):
                continue
            node_ref = str(sec.get("node") or sec.get("name") or sec.get("node_ref") or "")
            key = self._resolve_key(node_ref)
            if not key:
                continue
            title = str(sec.get("section_title") or sec.get("title") or "Delta Update")
            content = str(sec.get("content") or "")
            secs = self.nodes[key].setdefault("sections", [])
            replaced = False
            for s in secs:
                if _norm(s.get("title")) == _norm(title):
                    s["content"] = content
                    replaced = True
                    break
            if not replaced:
                secs.append({"title": title, "content": content})
            self.nodes[key]["version"] = int(self.nodes[key].get("version") or 1) + 1
            updated_names.append(self.nodes[key]["name"])

        if norm_top_hashes:
            for node in self.nodes.values():
                meta = node.setdefault("metadata", {})
                node_files = [str(fp).strip().replace("\\", "/") for fp in (meta.get("files") or [])]
                matched_h = {fp: norm_top_hashes[fp] for fp in node_files if fp in norm_top_hashes}
                if matched_h:
                    existing_h = dict(meta.get("file_hashes") or {})
                    existing_h.update(matched_h)
                    meta["file_hashes"] = existing_h

        edges_changed = 0
        for e in edges or []:
            if not isinstance(e, dict):
                continue
            a = self._resolve_key(str(e.get("from") or e.get("source") or e.get("source_ref") or ""))
            b = self._resolve_key(str(e.get("to") or e.get("target") or e.get("target_ref") or ""))
            if a and b and a != b:
                is_dir_raw = e.get("is_directed")
                is_dir = _parse_bool(is_dir_raw, default=True)
                raw_rel = e.get("relation_type") or e.get("relation") or e.get("label")
                if str(e.get("action") or "create").lower() == "remove":
                    removed = self._remove_edge(
                        a,
                        b,
                        is_directed=None if is_dir_raw is None else is_dir,
                        relation_type=raw_rel,
                    )
                    edges_changed += removed
                else:
                    if self._add_edge(a, b, is_directed=is_dir, relation_type=raw_rel):
                        edges_changed += 1

        all_touched = sorted(set(updated_names) | set(created_names))
        self.revisions.append(
            {
                "version": self.repo["version"],
                "commit_sha": commit_sha,
                "summary": summary,
                "touched_files": list(touched_files or []),
                "updated_nodes": sorted(set(updated_names)),
                "created_nodes": sorted(set(created_names)),
            }
        )
        return (
            "# Project Delta Synced (`auto_applied`)\n"
            f"- Commit: `{commit_sha or '(none)'}` | Updated: {len(set(updated_names))} "
            f"| Created: {len(set(created_names))} | Edges: {edges_changed} "
            f"| Revisions: {len(all_touched)}"
        )

    def find_path(self, *, source: str, target: str, max_hops: int = 5) -> str:
        src = self._resolve_key(source)
        dst = self._resolve_key(target)
        if not src or not dst:
            return f"Could not resolve source='{source}' or target='{target}'."
        if src == dst:
            return f"[[{self.nodes[src]['name']}]] (0 hops)"
        q: deque[list[str]] = deque([[src]])
        seen = {src}
        while q:
            path = q.popleft()
            if len(path) - 1 >= max_hops:
                continue
            for nb in self._neighbor_keys(path[-1]):
                if nb == dst:
                    full = path + [nb]
                    return " -> ".join(f"[[{self.nodes[k]['name']}]]" for k in full)
                if nb not in seen:
                    seen.add(nb)
                    q.append(path + [nb])
        return f"No path found between [[{self.nodes[src]['name']}]] and [[{self.nodes[dst]['name']}]] within {max_hops} hops."

    def dispatch(self, name: str, args: dict[str, Any]) -> str:
        if name == "get_project_digest":
            return self.get_project_digest(
                since_version=args.get("since_version"),
                token_budget=int(args.get("token_budget") or 750),
                current_commit_sha=args.get("current_commit_sha"),
                current_file_hashes=args.get("current_file_hashes"),
            )
        if name == "get_knowledge_map":
            return self.get_knowledge_map(
                category=args.get("category"),
                token_budget=int(args.get("token_budget") or 1200),
            )
        if name == "search_nodes":
            return self.search_nodes(
                query=str(args.get("query") or ""),
                category=args.get("category"),
                limit=int(args.get("limit") or 20),
                token_budget=int(args.get("token_budget") or 1500),
            )
        if name == "query_context":
            return self.query_context(
                query=str(args.get("query") or ""),
                category=args.get("category"),
                limit=int(args.get("limit") or 8),
                token_budget=int(args.get("token_budget") or 2000),
            )
        if name in ("get_node_details", "get_node"):
            return self.get_node_details(
                name=str(args.get("name") or args.get("node_ref") or args.get("node_id") or ""),
                section_title=args.get("section_title"),
                token_budget=int(args.get("token_budget") or 2000),
            )
        if name == "get_neighbors":
            return self.analyze_change_impact(
                targets=[str(args.get("name") or args.get("node_ref") or "")],
                depth=int(args.get("depth") or 1),
                direction=str(args.get("direction") or "both"),
                token_budget=int(args.get("token_budget") or 1800),
            )
        if name == "find_path":
            return self.find_path(
                source=str(args.get("source") or ""),
                target=str(args.get("target") or ""),
                max_hops=int(args.get("max_hops") or 5),
            )
        if name == "analyze_change_impact":
            return self.analyze_change_impact(
                targets=args.get("targets"),
                files=args.get("files"),
                symbols=args.get("symbols"),
                depth=int(args.get("depth") or 2),
                direction=str(args.get("direction") or "both"),
                token_budget=int(args.get("token_budget") or 1800),
            )
        if name == "sync_project_delta":
            return self.sync_project_delta(
                commit_sha=str(args.get("commit_sha") or ""),
                summary=str(args.get("summary") or ""),
                touched_files=args.get("touched_files"),
                file_hashes=args.get("file_hashes"),
                nodes=args.get("nodes"),
                sections=args.get("sections"),
                edges=args.get("edges"),
            )
        if name == "upsert_node":
            return self.sync_project_delta(nodes=[args], summary=f"Upsert {args.get('name', '')}")
        if name == "patch_node_section":
            return self.sync_project_delta(sections=[args], summary=f"Patch section on {args.get('name', '')}")
        if name == "manage_edges":
            return self.sync_project_delta(edges=args.get("edges") or [], summary="Manage edges")
        if name == "ingest_project_blueprint":
            return self.sync_project_delta(
                commit_sha=str(args.get("last_synced_commit") or ""),
                summary=f"Ingest blueprint {args.get('project_name') or self.repo['name']}",
                nodes=args.get("nodes"),
                edges=args.get("edges"),
            )
        if name == "list_repositories":
            return f"Repository: {self.repo['name']} (v{self.repo['version']}, {len(self.nodes)} nodes, approval_mode=auto)"
        if name == "list_revisions":
            return json.dumps(self.revisions[-int(args.get("limit") or 10) :], ensure_ascii=False)
        if name == "list_proposals":
            return "[]"
        raise ValueError(f"Unsupported KNN MCP tool: {name}")


def _mcp_tool_to_openai_schema(tool_def: dict[str, Any]) -> dict[str, Any]:
    """Convert an MCP tools/list entry into an OpenAI/OpenRouter function tool schema."""
    name = str(tool_def.get("name") or "").strip()
    desc = str(tool_def.get("description") or "").strip()
    input_schema = tool_def.get("inputSchema")
    params = input_schema if isinstance(input_schema, dict) else {"type": "object", "properties": {}}
    return _fn_tool(name, desc, params)


class ArmKAdapter(BaseArmAdapter):
    arm_id = "K"

    def __init__(
        self,
        *,
        target_repo: Path,
        fixture_dir: Path,
        knn_profile: str = "compact",
        knn_url: str | None = None,
        knn_token: str | None = None,
    ) -> None:
        super().__init__(target_repo=target_repo, fixture_dir=fixture_dir)
        self.knn_profile = "full" if str(knn_profile).lower() == "full" else "compact"
        self.knn_url = (knn_url or "").strip().rstrip("/") or None
        self._knn_token = (knn_token or os.environ.get("KNN_MCP_TOKEN") or "").strip() or None
        self._rpc_id = 0
        self.live_tools_discovered = False

        bp_path = self.fixture_dir / "representations" / "K_knn" / "blueprint.json"
        self._blueprint_raw = bp_path.read_text(encoding="utf-8", errors="replace") if bp_path.is_file() else "{}"
        try:
            self._blueprint: dict[str, Any] = json.loads(self._blueprint_raw)
        except json.JSONDecodeError:
            self._blueprint = {}
        self.graph = InMemoryKNNGraph(self._blueprint)

        if self.knn_url:
            live_schemas = self._fetch_live_tool_schemas()
            if live_schemas:
                self._extra_tools = live_schemas
                self.live_tools_discovered = True
            else:
                self._extra_tools = (
                    list(KNN_FULL_TOOL_SCHEMAS) if self.knn_profile == "full" else list(KNN_COMPACT_TOOL_SCHEMAS)
                )
        else:
            self._extra_tools = (
                list(KNN_FULL_TOOL_SCHEMAS) if self.knn_profile == "full" else list(KNN_COMPACT_TOOL_SCHEMAS)
            )

        tool_names = ", ".join(f"`{t['function']['name']}`" for t in self._extra_tools)
        self._system_prompt = (
            BASE_SYSTEM_PROMPT
            + f"\nAvailable tools: Knowledge graph MCP tools ({tool_names}) alongside read-only repository tools.\n"
        )

    def _build_mcp_endpoint(self) -> str:
        assert self.knn_url is not None
        parsed = urllib.parse.urlsplit(self.knn_url)
        path = parsed.path or ""
        if not path.rstrip("/").endswith("/mcp"):
            path = path.rstrip("/") + "/mcp"
        q_pairs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
        q_dict = dict(q_pairs)
        q_dict["profile"] = self.knn_profile
        new_query = urllib.parse.urlencode(q_dict)
        return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, path, new_query, ""))

    def _mcp_headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "X-KNN-MCP-Profile": self.knn_profile,
        }
        if self._knn_token:
            headers["Authorization"] = f"Bearer {self._knn_token}"
        return headers

    def _post_mcp_rpc(self, method: str, params: dict[str, Any], *, timeout: float = 30.0) -> tuple[dict[str, Any], int]:
        self._rpc_id += 1
        endpoint = self._build_mcp_endpoint()
        payload = {
            "jsonrpc": "2.0",
            "id": self._rpc_id,
            "method": method,
            "params": params,
        }
        req = urllib.request.Request(
            endpoint,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=self._mcp_headers(),
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw_bytes = resp.read()
        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="replace")[:500]
            except Exception:
                pass
            raise RuntimeError(f"MCP HTTP {exc.code} on {method} ({endpoint}): {err_body or exc.reason}") from exc
        data = json.loads(raw_bytes.decode("utf-8", errors="replace"))
        if "error" in data and data["error"]:
            raise RuntimeError(str(data["error"]))
        return data, len(raw_bytes)

    def _fetch_live_tool_schemas(self) -> list[dict[str, Any]]:
        try:
            data, _ = self._post_mcp_rpc("tools/list", {}, timeout=15.0)
            tools = (data.get("result") or {}).get("tools") or []
            parsed = [_mcp_tool_to_openai_schema(t) for t in tools if isinstance(t, dict) and t.get("name")]
            return parsed
        except Exception:
            return []

    def reset_live_blueprint(self) -> None:
        """Re-ingest the fixture C0 blueprint on a live KNN server to seed C0 and isolate repeats."""
        if not self.knn_url or not self._blueprint:
            return
        bp = self._blueprint
        repo_raw = bp.get("repository") if isinstance(bp.get("repository"), dict) else {}
        norm_edges: list[dict[str, Any]] = []
        for raw_e in bp.get("edges") or []:
            if not isinstance(raw_e, dict):
                continue
            src = (
                raw_e.get("from")
                or raw_e.get("from_name")
                or raw_e.get("source_ref")
                or raw_e.get("source")
            )
            dst = (
                raw_e.get("to")
                or raw_e.get("to_name")
                or raw_e.get("target_ref")
                or raw_e.get("target")
            )
            if not src or not dst:
                continue
            edge_obj: dict[str, Any] = {
                "from": str(src),
                "to": str(dst),
                "is_directed": bool(raw_e.get("is_directed", True)),
            }
            rel = raw_e.get("relation_type") or raw_e.get("relation") or raw_e.get("label")
            if rel:
                edge_obj["relation_type"] = str(rel)
            norm_edges.append(edge_obj)
        args: dict[str, Any] = {
            "project_name": repo_raw.get("name") or bp.get("project_name") or self.fixture_dir.name,
            "description": repo_raw.get("description") or bp.get("description") or "",
            "last_synced_commit": bp.get("last_synced_commit") or repo_raw.get("commit") or "",
            "categories": bp.get("categories") or [],
            "nodes": bp.get("nodes") or [],
            "edges": norm_edges,
            "conflict_strategy": "overwrite",
            "auto_link": False,
        }
        if isinstance(bp.get("tech_stack"), list) and bp["tech_stack"]:
            args["tech_stack"] = [str(x) for x in bp["tech_stack"]]
        self._post_mcp_rpc("tools/call", {"name": "ingest_project_blueprint", "arguments": args}, timeout=60.0)

    def _call_live_mcp_with_meta(self, name: str, arguments: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        mcp_name = "get_node" if name == "get_node_details" else name
        data, wire_bytes = self._post_mcp_rpc("tools/call", {"name": mcp_name, "arguments": arguments}, timeout=30.0)
        result = data.get("result") or {}
        content = result.get("content") or []
        texts = [str(item.get("text") or "") for item in content if isinstance(item, dict) and item.get("type") == "text"]
        text = "\n".join(texts).strip() or json.dumps(result, ensure_ascii=False)
        meta = {
            "wire_bytes": wire_bytes,
            "text_bytes": len(text.encode("utf-8")),
            "has_structured_content": "structuredContent" in result and result["structuredContent"] is not None,
        }
        return text, meta

    def _call_arm_tool_with_meta(self, name: str, arguments: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        if self.knn_url:
            return self._call_live_mcp_with_meta(name, arguments)
        out = self.graph.dispatch(name, arguments)
        b = len(out.encode("utf-8"))
        return out, {"wire_bytes": b, "text_bytes": b, "has_structured_content": False}

    def _call_arm_tool(self, name: str, arguments: dict[str, Any]) -> str:
        text, _ = self._call_arm_tool_with_meta(name, arguments)
        return text

    def estimate_artifact_tokens(self) -> int:
        return estimate_tokens(self._blueprint_raw)


def build_arm_adapter(
    arm: str,
    *,
    target_repo: Path,
    fixture_dir: Path,
    knn_profile: str = "compact",
    knn_url: str | None = None,
    knn_token: str | None = None,
) -> BaseArmAdapter:
    arm_u = arm.strip().upper()
    if arm_u == "R":
        return ArmRAdapter(target_repo=target_repo, fixture_dir=fixture_dir)
    if arm_u == "M":
        return ArmMAdapter(target_repo=target_repo, fixture_dir=fixture_dir)
    if arm_u == "S":
        return ArmSAdapter(target_repo=target_repo, fixture_dir=fixture_dir)
    if arm_u == "O":
        return ArmOAdapter(target_repo=target_repo, fixture_dir=fixture_dir)
    if arm_u == "K":
        return ArmKAdapter(
            target_repo=target_repo,
            fixture_dir=fixture_dir,
            knn_profile=knn_profile,
            knn_url=knn_url,
            knn_token=knn_token,
        )
    raise ValueError(f"Unsupported arm '{arm}'. Expected one of R, M, S, O, K.")
