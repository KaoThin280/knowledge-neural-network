"""MCP JSON-RPC 2.0 server interface: 3-tier compact Markdown wire format, compact/full tool profiles (6/24 tools), prompts, and Dual-Mode Mutation Router."""

from __future__ import annotations

from datetime import date, datetime, timezone
import json
from typing import Any, Callable

from knn.core.config import settings
from knn.core.errors import AppError
from knn.core.normalization import normalize_text, parse_uuid
from knn.infrastructure.cache.redis_cache import cache
from knn.modules.ai import service as ai_service
from knn.modules.import_export import service as io_service
from knn.modules.knowledge_graph import service as graph_service
from knn.modules.mcp_access import service as mcp_access_service
from knn.modules.repositories import service as repo_service

try:
    from knn.core.audit import write_audit
except ImportError:  # pragma: no cover - fallback when audit module is not yet present

    def write_audit(
        conn,
        *,
        actor_id: str | None,
        action: str,
        resource_type: str,
        resource_id: str | None,
        source: str,
        result: str,
        request_id: str = "",
        metadata: dict | None = None,
    ) -> None:
        conn.execute(
            """
            INSERT INTO audit_logs (actor_id, action, resource_type, resource_id, source, result, request_id, metadata)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb)
            """,
            (
                actor_id,
                action,
                resource_type,
                resource_id,
                source,
                result,
                request_id or "",
                json.dumps(metadata or {}, ensure_ascii=False, default=str),
            ),
        )


PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "knn-mcp", "version": "2.1.0"}

# Safety guardrail: batch overwrite exceeding this threshold forces owner review even in auto mode.
AUTO_OVERWRITE_MAX_NODES = 5
VALID_MCP_PROFILES = frozenset({"compact", "full"})
_COMPACT_WRITE_TOOLS = frozenset({"sync_project_delta", "ingest_project_blueprint"})


def _effective_auto_overwrite_max_nodes() -> int:
    if settings.is_local_mode:
        from knn.core.local_config import get_local_config

        return max(1, int(get_local_config()["limits"]["auto_overwrite_max_nodes"]))
    return AUTO_OVERWRITE_MAX_NODES


def normalize_mcp_profile(raw: Any, *, default: str | None = None) -> str:
    fallback = default if default in VALID_MCP_PROFILES else settings.mcp_default_profile
    if fallback not in VALID_MCP_PROFILES:
        fallback = "compact"
    if isinstance(raw, str):
        cleaned = raw.strip().lower()
        if cleaned in VALID_MCP_PROFILES:
            return cleaned
    return fallback

_CANONICAL_PROJECT_ORDER = (
    "Architecture",
    "Module",
    "Data Model",
    "API & Contract",
    "Workflow",
    "Decision & Rule",
    "Task & Handoff",
)

_TOOLS_ALLOWING_NO_REPO = frozenset(
    {"list_repositories", "create_or_update_repository", "ingest_project_blueprint"}
)

# --- Built-in MCP Prompts (Vietnamese + English Project P Workflow) ---
PROMPT_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "ingest-project",
        "description": "Hướng dẫn từng bước để Coding Agent quét mã nguồn Dự án P và gọi ingest_project_blueprint với 7 danh mục chuẩn cùng code anchors (files, symbols).",
        "arguments": [
            {"name": "project_name", "description": "Tên dự án P (tùy chọn).", "required": False},
            {"name": "repo_root", "description": "Tên thư mục gốc dự án (tùy chọn).", "required": False},
        ],
    },
    {
        "name": "impact-analysis",
        "description": "Hướng dẫn Coding Agent gọi analyze_change_impact trước khi sửa file để nắm rõ phạm vi ảnh hưởng Architecture/Module/Data Model/API/Rule.",
        "arguments": [
            {"name": "files", "description": "Danh sách đường dẫn file dự kiến sửa (cách nhau dấu phẩy).", "required": False},
            {"name": "targets", "description": "Danh sách tên Node liên quan (cách nhau dấu phẩy).", "required": False},
            {"name": "task", "description": "Mô tả ngắn yêu cầu thay đổi.", "required": False},
        ],
    },
    {
        "name": "sync-delta",
        "description": "Hướng dẫn Coding Agent gọi sync_project_delta sau khi hoàn thành task để đồng bộ thay đổi, code anchors và commit_sha lên Kho tri thức.",
        "arguments": [
            {"name": "files", "description": "Các file vừa chỉnh sửa (cách nhau dấu phẩy).", "required": False},
            {"name": "commit_sha", "description": "Mã commit SHA vừa tạo (nếu có).", "required": False},
            {"name": "summary", "description": "Tóm tắt thay đổi vừa thực hiện.", "required": False},
        ],
    },
]


def _render_prompt(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    args = arguments if isinstance(arguments, dict) else {}
    if name == "ingest-project":
        proj = str(args.get("project_name") or "Project P").strip()
        root = str(args.get("repo_root") or "").strip()
        root_hint = f" (thư mục gốc: `{root}`)" if root else ""
        text = (
            f"# Quy trình Khởi tạo Kho tri thức cho {proj}{root_hint} (Project P Ingest)\n\n"
            "Thực hiện tuần tự các bước sau:\n"
            "1. Gọi `get_project_digest` (hoặc `list_repositories` ở profile full) để kiểm tra trạng thái kho hiện tại.\n"
            "   - Nếu đã có kho và đã có dữ liệu, kiểm tra các Node hiện có trước để tránh tạo trùng.\n"
            "2. Quét cấu trúc mã nguồn Dự án P (README, cấu hình, schema/migrations, services, API routes, frontend, rules) và tổng hợp thành các Node theo **7 danh mục chuẩn**:\n"
            "   - `Architecture`: Tổng quan hệ thống, luồng dữ liệu, dịch vụ hạ tầng.\n"
            "   - `Module`: Các module nghiệp vụ chính và ranh giới sở hữu.\n"
            "   - `Data Model`: Bảng CSDL, entity cốt lõi, chỉ mục, ràng buộc.\n"
            "   - `API & Contract`: REST endpoints, MCP tools, schema request/response.\n"
            "   - `Workflow`: Luồng nghiệp vụ end-to-end quan trọng.\n"
            "   - `Decision & Rule`: Quy tắc nghiệp vụ (BR-*), ADR, guardrail bảo mật.\n"
            "   - `Task & Handoff`: Trạng thái hiện tại, điểm bàn giao, nợ kỹ thuật.\n"
            "3. Với mỗi Node, gắn **Code Anchors** vào `metadata`: `{\"node_type\": \"...\", \"files\": [\"relative/path.py\"], \"symbols\": [\"ClassName\", \"func_name\"], \"endpoints\": [\"POST /api/...\"], \"commit_sha\": \"...\"}`.\n"
            "4. Gọi `ingest_project_blueprint` với `project_name`, `project_root_name`, `tech_stack`, `last_synced_commit`, `nodes`, `edges`, `conflict_strategy: \"merge_append\"`, `auto_link: true`.\n"
            "5. Sau khi ingest xong, gọi `get_project_digest` để xác nhận đồ thị gọn gàng và đầy đủ liên kết.\n\n"
            "---\n"
            "English summary: Scan the codebase into the 7 canonical categories with `metadata.files` and `metadata.symbols` code anchors, then call `ingest_project_blueprint` (`merge_append`, `auto_link=true`) and verify via `get_project_digest`."
        )
        return {
            "description": f"Ingest workflow for {proj}",
            "messages": [{"role": "user", "content": {"type": "text", "text": text}}],
        }

    if name == "impact-analysis":
        files_hint = str(args.get("files") or "").strip()
        targets_hint = str(args.get("targets") or "").strip()
        task_hint = str(args.get("task") or "").strip()
        lines = [
            "# Quy trình Phân tích Tác động Trước khi Sửa mã (Pre-Edit Impact Analysis)",
            "",
        ]
        if task_hint:
            lines.append(f"- **Task:** {task_hint}")
        if files_hint:
            lines.append(f"- **Files dự kiến sửa:** `{files_hint}`")
        if targets_hint:
            lines.append(f"- **Nodes mục tiêu:** {targets_hint}")
        lines.extend(
            [
                "",
                "Trước khi chỉnh sửa bất kỳ file nào, hãy làm theo 3 bước:",
                "1. Gọi `analyze_change_impact` truyền `files` (đường dẫn tương đối) và/hoặc `targets` (tên Node) với `depth: 2`.",
                "2. Kiểm tra danh sách Node bị ảnh hưởng theo từng nhóm (`Architecture`, `Module`, `Data Model`, `API & Contract`, `Decision & Rule`) — đặc biệt chú ý các quy tắc nghiệp vụ và contract API liên quan.",
                "3. Với các Node trọng yếu cần đọc chi tiết, gọi `get_node` (có thể truyền `section_title` để tiết kiệm token) rồi mới tiến hành sửa mã.",
                "",
                "---",
                "English summary: Call `analyze_change_impact(files=..., targets=..., depth=2)` before editing code, inspect affected Architecture/Module/Data Model/API/Rule nodes, and fetch full details with `get_node` as needed.",
            ]
        )
        return {
            "description": "Pre-edit change impact analysis workflow",
            "messages": [{"role": "user", "content": {"type": "text", "text": "\n".join(lines)}}],
        }

    if name == "sync-delta":
        files_hint = str(args.get("files") or "").strip()
        sha_hint = str(args.get("commit_sha") or "").strip()
        summary_hint = str(args.get("summary") or "").strip()
        lines = [
            "# Quy trình Đồng bộ Thay đổi Sau khi Hoàn thành Task (Post-Task Sync Delta)",
            "",
        ]
        if summary_hint:
            lines.append(f"- **Tóm tắt thay đổi:** {summary_hint}")
        if files_hint:
            lines.append(f"- **Files đã sửa:** `{files_hint}`")
        if sha_hint:
            lines.append(f"- **Commit SHA:** `{sha_hint}`")
        lines.extend(
            [
                "",
                "Sau khi hoàn thành chỉnh sửa và kiểm thử:",
                "1. Xác định các Node bị ảnh hưởng hoặc cần bổ sung mới (từ kết quả `analyze_change_impact` hoặc `search_nodes`).",
                "2. Gọi `sync_project_delta` truyền `commit_sha`, `summary`, `touched_files`, và danh sách `nodes` cần cập nhật (cập nhật `section_title`/`content` hoặc `brief`/`description`, cùng `metadata.files` & `metadata.symbols` mới nhất) và `edges` (nếu có liên kết mới).",
                "3. Mọi cập nhật ở chế độ `auto` sẽ tự động lưu lịch sử `node_revisions` để có thể hoàn tác 1-click khi cần.",
                "",
                "---",
                "English summary: Call `sync_project_delta` after finishing a coding task to update touched nodes/sections, `metadata.files`/`symbols`, and `commit_sha`.",
            ]
        )
        return {
            "description": "Post-task delta sync workflow",
            "messages": [{"role": "user", "content": {"type": "text", "text": "\n".join(lines)}}],
        }

    raise AppError(404, "not_found", f"Không tìm thấy MCP prompt: {name}")


# --- 3-Tier Compact Markdown Wire Format Helpers ---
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
        out.append(f"... (cắt gọn theo giới hạn ~{budget} token)")
    return "\n".join(out)


def format_knowledge_map_l0(
    repo: dict,
    categories: list[dict],
    nodes: list[dict],
    *,
    category: str | None = None,
    token_budget: int = 1200,
) -> str:
    """L0 compact repository index grouped by category using [[Node Name]] instead of UUIDs."""
    cat_filter = normalize_text(category) if category else ""
    filtered_nodes = [
        n
        for n in nodes
        if not cat_filter or any(normalize_text(c) == cat_filter for c in (n.get("categories") or []))
    ]
    lines: list[str] = [f"# {repo.get('name', 'Repository')} ({len(filtered_nodes)} nodes)"]
    if repo.get("description"):
        desc = " ".join(str(repo["description"]).split())
        lines.append(desc[:180] + ("..." if len(desc) > 180 else ""))

    grouped: dict[str, list[dict]] = {}
    for node in filtered_nodes:
        cats = node.get("categories") or []
        bucket = cats[0] if cats else "Chưa phân loại"
        grouped.setdefault(bucket, []).append(node)

    ordered_groups = sorted(grouped.keys(), key=lambda k: (k == "Chưa phân loại", normalize_text(k)))
    for group in ordered_groups:
        items = grouped[group]
        lines.append(f"\n## {group} ({len(items)})")
        for n in items:
            brief = " ".join((n.get("brief") or "").split())
            if len(brief) > 80:
                brief = brief[:77].rstrip() + "..."
            deg = len(n.get("neighbors") or [])
            suffix = f" ({deg} links)" if deg else ""
            if brief:
                lines.append(f"- [[{n['name']}]] — {brief}{suffix}")
            else:
                lines.append(f"- [[{n['name']}]]{suffix}")

    return _trim_to_token_budget(lines, token_budget)


def format_context_l1(
    repo: dict,
    query: str,
    matched_nodes: list[dict],
    neighbor_briefs: list[dict],
    edges: list[dict],
    *,
    token_budget: int = 2000,
) -> str:
    """L1 compact RAG context with ranked nodes, 1-hop neighbor briefs, and named edges."""
    lines: list[str] = [f"# Context: {repo.get('name', 'Repository')}"]
    if query:
        lines.append(f"Query: {query}")

    if matched_nodes:
        lines.append("\n## Matched Nodes")
        for n in matched_nodes:
            cats = ", ".join(n.get("categories") or [])
            cat_tag = f" [{cats}]" if cats else ""
            brief = " ".join((n.get("brief") or n.get("snippet") or "").split())
            if len(brief) > 200:
                brief = brief[:197].rstrip() + "..."
            lines.append(f"- **[[{n['name']}]]**{cat_tag}: {brief or '(chưa có tóm tắt)'}")
            n_meta = n.get("metadata") if isinstance(n.get("metadata"), dict) else {}
            m_files = (n_meta.get("files") or [])[:3]
            m_syms = (n_meta.get("symbols") or [])[:4]
            anchor_bits: list[str] = []
            if m_files:
                anchor_bits.append("Files: " + ", ".join(f"`{f}`" for f in m_files))
            if m_syms:
                anchor_bits.append("Symbols: " + ", ".join(f"`{s}`" for s in m_syms))
            if anchor_bits:
                lines.append("  " + " | ".join(anchor_bits))
            nb_names = n.get("neighbor_names") or []
            if nb_names:
                lines.append("  Links: " + ", ".join(f"[[{nb}]]" for nb in nb_names[:8]))

    if neighbor_briefs:
        lines.append("\n## 1-Hop Neighbors")
        for nb in neighbor_briefs:
            brief = " ".join((nb.get("brief") or "").split())
            if len(brief) > 120:
                brief = brief[:117].rstrip() + "..."
            co = nb.get("co_occurrence", 0)
            boost = f" (shared x{co})" if co and co > 1 else ""
            lines.append(f"- [[{nb['name']}]]{boost}: {brief or '(không có tóm tắt)'}")

    if edges:
        lines.append("\n## Edges")
        for e in edges:
            lines.append(
                "- "
                + _format_edge_arrow(
                    e["from_name"],
                    e["to_name"],
                    is_directed=bool(e.get("is_directed", False)),
                    relation_type=e.get("relation_type") or "related",
                )
            )

    return _trim_to_token_budget(lines, token_budget)


def _format_edge_arrow(
    from_name: str,
    to_name: str,
    *,
    is_directed: bool = False,
    relation_type: str = "related",
) -> str:
    rel = str(relation_type or "related").strip() or "related"
    if is_directed:
        return f"[[{from_name}]] --[{rel}]--> [[{to_name}]]"
    return f"[[{from_name}]] <--[{rel}]--> [[{to_name}]]"


def _format_incident_edge(
    node_id: str,
    edge: dict,
    name_by_id: dict[str, str],
) -> str | None:
    a_id = edge.get("node_a_id")
    b_id = edge.get("node_b_id")
    is_directed = bool(edge.get("is_directed", False))
    rel = str(edge.get("relation_type") or "related").strip() or "related"
    if a_id == node_id:
        peer_name = name_by_id.get(b_id)
        if not peer_name:
            return None
        if is_directed:
            return f"-> [{rel}] [[{peer_name}]]"
        return f"<-> [{rel}] [[{peer_name}]]" if rel != "related" else f"<-> [[{peer_name}]]"
    if b_id == node_id:
        peer_name = name_by_id.get(a_id)
        if not peer_name:
            return None
        if is_directed:
            return f"<- [{rel}] [[{peer_name}]]"
        return f"<-> [{rel}] [[{peer_name}]]" if rel != "related" else f"<-> [[{peer_name}]]"
    return None


def _extract_edge_direction_and_relation(edge: dict, *, default_directed: bool = True) -> tuple[bool, str]:
    raw_dir = edge.get("is_directed")
    if raw_dir is None:
        has_from_to = bool(
            (edge.get("from") or edge.get("source") or edge.get("from_ref") or edge.get("source_node_id"))
            and (edge.get("to") or edge.get("target") or edge.get("to_ref") or edge.get("target_node_id"))
        )
        is_directed = default_directed and has_from_to
    else:
        is_directed = bool(raw_dir)
    raw_rel = edge.get("relation_type") or edge.get("relation") or edge.get("label")
    relation_type = graph_service.normalize_relation_type(
        raw_rel if isinstance(raw_rel, str) else None,
        default="depends_on" if is_directed else "related",
    )
    return is_directed, relation_type


def _normalize_blueprint_edges(raw_edges: Any) -> list[Any]:
    if not isinstance(raw_edges, list):
        return []
    normalized: list[Any] = []
    for item in raw_edges:
        if not isinstance(item, dict):
            normalized.append(item)
            continue
        edge = dict(item)
        is_directed, relation_type = _extract_edge_direction_and_relation(edge, default_directed=True)
        edge["is_directed"] = is_directed
        edge["relation_type"] = relation_type
        normalized.append(edge)
    return normalized


def format_node_l2(
    node: dict,
    neighbor_names: list[str] | None = None,
    *,
    section_title: str | None = None,
    token_budget: int = 2500,
) -> str:
    """L2 full node card in compact Markdown without raw UUID clutter."""
    lines: list[str] = [f"# [[{node['name']}]]"]
    meta_parts: list[str] = []
    if node.get("aliases"):
        meta_parts.append("Aliases: " + ", ".join(node["aliases"]))
    if node.get("categories"):
        meta_parts.append("Categories: " + ", ".join(node["categories"]))
    if node.get("version") is not None:
        meta_parts.append(f"v{node['version']}")
    if meta_parts:
        lines.append(" | ".join(meta_parts))
    if node.get("brief"):
        lines.append(f"Brief: {node['brief']}")

    meta = node.get("metadata") if isinstance(node.get("metadata"), dict) else {}
    if meta:
        anchor_parts: list[str] = []
        if meta.get("node_type"):
            anchor_parts.append(f"Type: `{meta['node_type']}`")
        if meta.get("commit_sha"):
            anchor_parts.append(f"Commit: `{meta['commit_sha']}`")
        if meta.get("last_synced_at"):
            synced_date = str(meta["last_synced_at"])[:10]
            if synced_date:
                anchor_parts.append(f"Synced: `{synced_date}`")
        if anchor_parts:
            lines.append(" | ".join(anchor_parts))
        if meta.get("files"):
            lines.append("Files: " + ", ".join(f"`{f}`" for f in meta["files"]))
        if meta.get("symbols"):
            lines.append("Symbols: " + ", ".join(f"`{s}`" for s in meta["symbols"]))
        if meta.get("endpoints"):
            lines.append("Endpoints: " + ", ".join(f"`{ep}`" for ep in meta["endpoints"]))

    sections = node.get("sections") or []
    if section_title:
        target_norm = normalize_text(section_title)
        matched_secs = [s for s in sections if normalize_text(s.get("title") or "") == target_norm]
        if matched_secs:
            for sec in matched_secs:
                lines.append(f"\n## {sec.get('title') or 'Nội dung phụ'}")
                lines.append(sec.get("content") or "")
        else:
            lines.append(f"\n(Không tìm thấy mục '{section_title}')")
    else:
        if node.get("description"):
            lines.append("")
            lines.append(node["description"])
        for sec in sections:
            lines.append(f"\n## {sec.get('title') or 'Nội dung phụ'}")
            lines.append(sec.get("content") or "")

    if neighbor_names:
        lines.append("\n## Neighbors")
        for nb in neighbor_names:
            if nb.startswith(("-> ", "<- ", "<-> ")):
                lines.append(f"- {nb}")
            else:
                lines.append(f"- [[{nb}]]")

    return _trim_to_token_budget(lines, token_budget)


# --- 19 Primary MCP Tools + 5 Backward-Compatible Aliases (24 total) ---
TOOL_DEFINITIONS: list[dict[str, Any]] = [
    # Discovery (2)
    {
        "name": "list_repositories",
        "description": "Return the single authorized repository, current approval_mode, and granted scopes.",
        "requiredScope": "repository:read",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "get_knowledge_map",
        "description": "Return L0 compact Markdown index of the repository grouped by category.",
        "requiredScope": "graph:read",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repository_id": {"type": "string"},
                "category": {"type": "string", "description": "Optional category name filter."},
                "token_budget": {"type": "integer", "minimum": 100, "maximum": 8000, "default": 1200},
            },
            "additionalProperties": False,
        },
    },
    # Retrieval (5)
    {
        "name": "query_context",
        "description": "One-shot RAG context: ranked weighted search + 1-hop neighbor briefs with co-occurrence boost.",
        "requiredScope": "graph:read",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repository_id": {"type": "string"},
                "query": {"type": "string", "description": "Question or topic to retrieve context for."},
                "category": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 30, "default": 8},
                "token_budget": {"type": "integer", "minimum": 200, "maximum": 10000, "default": 2000},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "search_nodes",
        "description": "Ranked weighted full-text + trigram search across node names, aliases, brief, description, sections, and code anchors (files, symbols, endpoints).",
        "requiredScope": "node:read",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repository_id": {"type": "string"},
                "query": {"type": "string", "description": "Search text."},
                "category": {"type": "string", "description": "Optional category name filter."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
                "token_budget": {"type": "integer", "minimum": 200, "maximum": 6000, "default": 1500},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_node",
        "description": "Read a node by name, alias, or UUID (with optional section_title filter) in compact L2 Markdown.",
        "requiredScope": "node:read",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repository_id": {"type": "string"},
                "node_id": {"type": "string"},
                "name": {"type": "string"},
                "node_ref": {"type": "string"},
                "section_title": {"type": "string"},
                "token_budget": {"type": "integer", "minimum": 200, "maximum": 10000, "default": 2500},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_neighbors",
        "description": "Read a node and its 1-hop or 2-hop neighbors by name, alias, or UUID.",
        "requiredScope": "graph:read",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repository_id": {"type": "string"},
                "node_id": {"type": "string"},
                "name": {"type": "string"},
                "node_ref": {"type": "string"},
                "depth": {"type": "integer", "minimum": 1, "maximum": 2, "default": 1},
                "direction": {
                    "type": "string",
                    "enum": ["both", "upstream", "downstream"],
                    "default": "both",
                },
                "token_budget": {"type": "integer", "minimum": 200, "maximum": 8000, "default": 2000},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "find_path",
        "description": "Find shortest path between two nodes (by name, alias, or UUID) up to max_hops.",
        "requiredScope": "graph:read",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repository_id": {"type": "string"},
                "source": {"type": "string"},
                "target": {"type": "string"},
                "max_hops": {"type": "integer", "minimum": 1, "maximum": 5, "default": 5},
                "direction": {
                    "type": "string",
                    "enum": ["both", "upstream", "downstream"],
                    "default": "both",
                },
            },
            "required": ["source", "target"],
            "additionalProperties": False,
        },
    },
    # Mutations (5) - routed via Dual-Mode Mutation Router
    {
        "name": "upsert_node",
        "description": "Create or update a node with optional code-anchor metadata (auto-applies with revision in auto mode; creates BR-17 proposal in review mode).",
        "requiredScope": "mutation",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repository_id": {"type": "string"},
                "node_id": {"type": "string"},
                "name": {"type": "string"},
                "brief": {"type": "string"},
                "description": {"type": "string"},
                "aliases": {"type": "array", "items": {"type": "string"}},
                "categories": {"type": "array", "items": {"type": "string"}},
                "neighbors": {"type": "array", "items": {"type": "string"}},
                "sections": {"type": "array", "items": {"type": "object"}},
                "metadata": {"type": "object"},
                "node_type": {"type": "string"},
                "files": {"type": "array", "items": {"type": "string"}},
                "symbols": {"type": "array", "items": {"type": "string"}},
                "endpoints": {"type": "array", "items": {"type": "string"}},
                "commit_sha": {"type": "string"},
                "file_hashes": {"type": "object"},
                "auto_link": {"type": "boolean"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "patch_node_section",
        "description": "Upsert/delete a node section or append text to description (auto or review mode).",
        "requiredScope": "mutation",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repository_id": {"type": "string"},
                "node_id": {"type": "string"},
                "name": {"type": "string"},
                "node_ref": {"type": "string"},
                "node": {"type": "string"},
                "action": {"type": "string", "enum": ["upsert", "delete"], "default": "upsert"},
                "section_title": {"type": "string"},
                "title": {"type": "string"},
                "heading": {"type": "string"},
                "content": {"type": "string"},
                "append_description": {"type": "string"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "manage_edges",
        "description": "Batch create/remove directed or undirected edges with optional relation_type by node name/alias/UUID and optional auto-link.",
        "requiredScope": "mutation",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repository_id": {"type": "string"},
                "edges": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "from": {"type": "string"},
                            "to": {"type": "string"},
                            "action": {"type": "string", "enum": ["create", "remove"], "default": "create"},
                            "is_directed": {
                                "type": "boolean",
                                "default": False,
                                "description": "Whether the edge is directed (from -> to). Defaults to false for general graphs.",
                            },
                            "relation_type": {
                                "type": "string",
                                "description": "Optional relation label (e.g. related, depends_on, calls, writes_to, reads_from, enforces, implements, requires, causes, part_of).",
                            },
                        },
                        "required": ["from", "to"],
                    },
                },
                "auto_link_node": {"type": "string"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "batch_merge_graph",
        "description": "Bulk merge a v1.0 graph batch into the repository (guardrail forces review if overwrite > 5 nodes).",
        "requiredScope": "mutation",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repository_id": {"type": "string"},
                "payload": {"type": "object"},
                "schema_version": {"type": "string"},
                "categories": {"type": "array"},
                "nodes": {"type": "array"},
                "edges": {"type": "array"},
                "conflict_strategy": {
                    "type": "string",
                    "enum": ["fail", "skip", "merge_append", "overwrite"],
                    "default": "merge_append",
                },
                "auto_link": {"type": "boolean", "default": False},
                "dry_run": {"type": "boolean", "default": False},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "delete_node",
        "description": "Delete a node by name, alias, or UUID with optional reconnect_to target.",
        "requiredScope": "mutation",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repository_id": {"type": "string"},
                "node_id": {"type": "string"},
                "name": {"type": "string"},
                "node_ref": {"type": "string"},
                "reconnect_to": {"type": "string"},
            },
            "additionalProperties": False,
        },
    },
    # Project P Workflow (5)
    {
        "name": "create_or_update_repository",
        "description": "Create a new knowledge repository (and optionally bind an unbound Key X token) or update repository metadata/description.",
        "requiredScope": "repository:write",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repository_id": {"type": "string"},
                "name": {"type": "string"},
                "description": {"type": "string"},
                "visibility": {"type": "string", "enum": ["private", "public"], "default": "private"},
                "home_node_id": {"type": "string"},
                "metadata": {"type": "object"},
                "create_new": {"type": "boolean", "default": False},
                "bind_authorization": {"type": "boolean", "default": True},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_project_digest",
        "description": "Return a compact RepoMap-style Project P digest: repo metadata, home node, category counts, top hubs with code anchors/edges, recent/delta nodes, and freshness.",
        "requiredScope": "graph:read",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repository_id": {"type": "string"},
                "since_version": {"type": "integer", "minimum": 0},
                "token_budget": {"type": "integer", "minimum": 200, "maximum": 2000, "default": 750},
                "current_commit_sha": {"type": "string"},
                "current_file_hashes": {"type": "object"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "ingest_project_blueprint",
        "description": "Ingest a structured Project P blueprint with 7 canonical categories and code anchors; auto-creates and binds repo if missing.",
        "requiredScope": "mutation",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repository_id": {"type": "string"},
                "project_name": {"type": "string"},
                "project_root_name": {"type": "string"},
                "description": {"type": "string"},
                "visibility": {"type": "string", "enum": ["private", "public"], "default": "private"},
                "tech_stack": {"type": "array", "items": {"type": "string"}},
                "last_synced_commit": {"type": "string"},
                "repository": {"type": "object"},
                "categories": {"type": "array"},
                "nodes": {"type": "array"},
                "edges": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "from": {"type": "string"},
                            "to": {"type": "string"},
                            "source": {"type": "string"},
                            "target": {"type": "string"},
                            "is_directed": {
                                "type": "boolean",
                                "default": True,
                                "description": "Whether edge is directed from -> to (defaults to true when from/to is provided in project graphs).",
                            },
                            "relation_type": {
                                "type": "string",
                                "description": "Optional relation label (e.g. depends_on, calls, writes_to, reads_from, enforces, implements, requires, causes, part_of, related; defaults to depends_on when directed).",
                            },
                        },
                    },
                },
                "conflict_strategy": {
                    "type": "string",
                    "enum": ["fail", "skip", "merge_append", "overwrite"],
                    "default": "merge_append",
                },
                "auto_link": {"type": "boolean", "default": True},
                "dry_run": {"type": "boolean", "default": False},
                "create_if_missing": {"type": "boolean", "default": True},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "analyze_change_impact",
        "description": "Analyze 1-hop and 2-hop upstream/downstream change impact, directed edges, and code anchors for given node targets, files, or symbols.",
        "requiredScope": "graph:read",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repository_id": {"type": "string"},
                "targets": {"type": "array", "items": {"type": "string"}},
                "files": {"type": "array", "items": {"type": "string"}},
                "symbols": {"type": "array", "items": {"type": "string"}},
                "depth": {"type": "integer", "minimum": 1, "maximum": 2, "default": 2},
                "direction": {
                    "type": "string",
                    "enum": ["both", "upstream", "downstream"],
                    "default": "both",
                    "description": "Traversal direction: both, upstream (callers/dependents), or downstream (dependencies).",
                },
                "token_budget": {"type": "integer", "minimum": 300, "maximum": 6000, "default": 1800},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "sync_project_delta",
        "description": "Incrementally sync touched nodes, sections, code-anchor files/symbols, directed/labeled edges, commit_sha, and file_hashes after finishing a coding task.",
        "requiredScope": "mutation",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repository_id": {"type": "string"},
                "commit_sha": {"type": "string"},
                "summary": {"type": "string"},
                "touched_files": {"type": "array", "items": {"type": "string"}},
                "file_hashes": {"type": "object"},
                "nodes": {"type": "array", "items": {"type": "object"}},
                "sections": {"type": "array", "items": {"type": "object"}},
                "edges": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "from": {"type": "string"},
                            "to": {"type": "string"},
                            "source": {"type": "string"},
                            "target": {"type": "string"},
                            "action": {"type": "string", "enum": ["create", "remove"], "default": "create"},
                            "is_directed": {
                                "type": "boolean",
                                "default": True,
                                "description": "Whether edge is directed from -> to (defaults to true when from/to is provided in project graphs).",
                            },
                            "relation_type": {
                                "type": "string",
                                "description": "Optional relation label (e.g. depends_on, calls, writes_to, reads_from, enforces, implements, requires, causes, part_of, related; defaults to depends_on when directed).",
                            },
                        },
                    },
                },
            },
            "additionalProperties": False,
        },
    },
    # Governance (2)
    {
        "name": "list_proposals",
        "description": "List BR-17 change proposals for the authorized repository.",
        "requiredScope": "repository:read",
        "inputSchema": {
            "type": "object",
            "properties": {"repository_id": {"type": "string"}},
            "additionalProperties": False,
        },
    },
    {
        "name": "list_revisions",
        "description": "List recent node revision history entries for 1-click undo auditability.",
        "requiredScope": "repository:read",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repository_id": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 30},
            },
            "additionalProperties": False,
        },
    },
    # Backward-compatible aliases (5)
    {
        "name": "get_repository",
        "description": "Read metadata for the authorized knowledge repository (legacy alias).",
        "requiredScope": "repository:read",
        "inputSchema": {
            "type": "object",
            "properties": {"repository_id": {"type": "string"}},
            "additionalProperties": False,
        },
    },
    {
        "name": "get_graph_context",
        "description": "Read a grounded graph context (legacy alias for query_context).",
        "requiredScope": "graph:read",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repository_id": {"type": "string"},
                "query": {"type": "string"},
                "max_nodes": {"type": "integer", "minimum": 1, "maximum": 50, "default": 12},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "propose_node",
        "description": "Create a draft change proposal to add a new node (legacy alias).",
        "requiredScope": "proposal:create",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repository_id": {"type": "string"},
                "name": {"type": "string"},
                "brief": {"type": "string"},
                "description": {"type": "string"},
                "aliases": {"type": "array", "items": {"type": "string"}},
                "categories": {"type": "array", "items": {"type": "string"}},
                "neighbors": {"type": "array", "items": {"type": "string"}},
                "sections": {"type": "array", "items": {"type": "object"}},
                "auto_link": {"type": "boolean"},
            },
            "required": ["name"],
            "additionalProperties": False,
        },
    },
    {
        "name": "propose_node_update",
        "description": "Create a draft change proposal to update an existing node (legacy alias).",
        "requiredScope": "proposal:create",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repository_id": {"type": "string"},
                "node_id": {"type": "string"},
                "name": {"type": "string"},
                "brief": {"type": "string"},
                "description": {"type": "string"},
                "aliases": {"type": "array", "items": {"type": "string"}},
                "categories": {"type": "array", "items": {"type": "string"}},
                "neighbors": {"type": "array", "items": {"type": "string"}},
                "sections": {"type": "array", "items": {"type": "object"}},
                "auto_link": {"type": "boolean"},
            },
            "required": ["node_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "propose_edge",
        "description": "Create a draft change proposal to create or remove an edge (legacy alias).",
        "requiredScope": "proposal:create",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repository_id": {"type": "string"},
                "source_node_id": {"type": "string"},
                "target_node_id": {"type": "string"},
                "action": {"type": "string", "enum": ["create", "remove"], "default": "create"},
                "is_directed": {"type": "boolean", "default": False},
                "relation_type": {"type": "string"},
            },
            "required": ["source_node_id", "target_node_id"],
            "additionalProperties": False,
        },
    },
]

_TOOL_SCOPES: dict[str, str] = {tool["name"]: tool["requiredScope"] for tool in TOOL_DEFINITIONS}

# Wire-safe full tool list (strips internal non-MCP requiredScope key).
_WIRE_TOOLS_FULL: list[dict[str, Any]] = [
    {k: v for k, v in tool.items() if k != "requiredScope"} for tool in TOOL_DEFINITIONS
]

# Ultra-lean 6-tool compact profile (<=430 OpenAI schema tokens standalone) for Coding Agents.
COMPACT_TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "get_project_digest",
        "description": "Digest: hubs, anchors, edges.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "search_nodes",
        "description": "Search nodes.",
        "inputSchema": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
        },
    },
    {
        "name": "get_node",
        "description": "Read node.",
        "inputSchema": {
            "type": "object",
            "properties": {"name": {"type": "string"}},
        },
    },
    {
        "name": "analyze_change_impact",
        "description": "1-2 hop upstream/downstream nodes, edges, anchors for files/symbols/targets.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "files": {"type": "array", "items": {"type": "string"}},
                "symbols": {"type": "array", "items": {"type": "string"}},
                "targets": {"type": "array", "items": {"type": "string"}},
            },
        },
    },
    {
        "name": "sync_project_delta",
        "description": "Sync delta: nodes, sections, edges, commit_sha.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "nodes": {"type": "array", "items": {"type": "object"}},
                "sections": {"type": "array", "items": {"type": "object"}},
            },
        },
    },
    {
        "name": "ingest_project_blueprint",
        "description": "Ingest blueprint.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def _list_tools_for_context(mcp_ctx: dict) -> list[dict[str, Any]]:
    profile = normalize_mcp_profile(mcp_ctx.get("profile"))
    if profile == "full":
        return _WIRE_TOOLS_FULL
    raw_scopes = mcp_ctx.get("scopes")
    if raw_scopes is not None:
        granted = set(raw_scopes)
        if granted and not ({"proposal:create", "graph:write"} & granted):
            return [t for t in COMPACT_TOOL_DEFINITIONS if t["name"] not in _COMPACT_WRITE_TOOLS]
    return COMPACT_TOOL_DEFINITIONS


def _json_safe(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    return value


def _enforce_repo_scope(mcp_ctx: dict, arguments: dict, *, allow_none: bool = False) -> str | None:
    bound_rid = mcp_ctx.get("bound_repository_id")
    effective_rid = mcp_ctx.get("repository_id")
    requested_rid = arguments.get("repository_id")

    if bound_rid is not None:
        if requested_rid is not None and str(requested_rid).strip():
            parsed = parse_uuid(requested_rid, "Repository ID")
            if parsed != bound_rid:
                raise AppError(403, "forbidden", "MCP token không có quyền truy cập kho tri thức khác.")
        return bound_rid

    if requested_rid is not None and str(requested_rid).strip():
        return parse_uuid(requested_rid, "Repository ID")

    if effective_rid is None and not allow_none:
        raise AppError(
            400,
            "validation_error",
            "Chưa có kho tri thức nào gắn với MCP token này. Hãy gọi create_or_update_repository hoặc ingest_project_blueprint trước.",
        )
    return effective_rid


def _extract_node_ref(args: dict) -> str:
    for key in ("node_ref", "node_id", "name", "node"):
        val = args.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    raise AppError(400, "validation_error", "Cần cung cấp node_id, name, node hoặc node_ref.")


def _resolve_neighbor_refs(conn, rid: str, raw_neighbors: list[Any]) -> list[str]:
    resolved: list[str] = []
    for item in raw_neighbors:
        if not isinstance(item, str) or not item.strip():
            continue
        target = graph_service.resolve_node_ref(conn, rid, item.strip())
        if target["id"] not in resolved:
            resolved.append(target["id"])
    return resolved


# --- Dual-Mode Mutation Router ---
def _dispatch_mutation(
    conn,
    mcp_ctx: dict,
    rid: str,
    *,
    operation: str,
    execute_fn: Callable[[], tuple[str | None, dict | None, dict | None, Any]],
    proposal_fn: Callable[[], Any],
    force_review: bool = False,
    force_review_reason: str = "",
) -> dict[str, Any]:
    """Route MCP mutation either to direct execution (+ revision) in auto mode or BR-17 proposal in review mode."""
    approval_mode = mcp_ctx.get("approval_mode", "review")
    granted_scopes = set(mcp_ctx.get("scopes") or ())

    if approval_mode == "auto" and "graph:write" in granted_scopes and not force_review:
        node_id, before_snap, after_snap, result = execute_fn()
        revision = graph_service.record_revision(
            conn,
            repo_id=rid,
            node_id=node_id,
            actor_id=mcp_ctx["actor"]["id"],
            authorization_id=mcp_ctx.get("authorization_id"),
            source="mcp",
            operation=operation,
            before_snapshot=before_snap,
            after_snapshot=after_snap,
        )
        return {
            "mode": "auto_applied",
            "revision_id": revision["id"],
            "result": result,
        }

    proposal = proposal_fn()
    out: dict[str, Any] = {
        "mode": "proposal_created",
        "proposal": proposal,
    }
    if force_review and force_review_reason:
        out["guardrail_reason"] = force_review_reason
    return out


# --- Tool Handlers ---
def _tool_list_repositories(conn, mcp_ctx: dict, rid: str | None, _args: dict, _request_id: str):
    bound_rid = mcp_ctx.get("bound_repository_id")
    if bound_rid is not None:
        repo = repo_service.get_repo_for_read(conn, bound_rid, mcp_ctx["actor"])
        repos = [repo]
    else:
        repos = repo_service.list_my_repos(conn, mcp_ctx["actor"])
        repo = repos[0] if repos else None

    structured = {
        "repositories": repos,
        "repository": repo,
        "bound_repository_id": bound_rid,
        "approval_mode": mcp_ctx.get("approval_mode", "review"),
        "scopes": list(mcp_ctx.get("scopes") or ()),
        "authorization_id": mcp_ctx.get("authorization_id"),
    }
    if repos:
        repo_lines = [
            f"- **{r['name']}** (`{r['id']}`, visibility={r.get('visibility')}, editable={r.get('editable')})"
            for r in repos
        ]
    else:
        repo_lines = ["- (Chưa có kho tri thức nào — hãy gọi `create_or_update_repository` hoặc `ingest_project_blueprint`)"]
    md = "\n".join(
        [
            "# Authorized Repositories",
            *repo_lines,
            f"- Bound Repository: `{bound_rid or 'account-level (auto)'}`",
            f"- Approval Mode: `{structured['approval_mode']}`",
            f"- Scopes: {', '.join(structured['scopes'])}",
        ]
    )
    return structured, md


def _tool_get_knowledge_map(conn, mcp_ctx: dict, rid: str, args: dict, _request_id: str):
    snapshot = graph_service.get_snapshot(conn, mcp_ctx["actor"], rid)
    category = args.get("category")
    token_budget = args.get("token_budget", 1200)
    if type(token_budget) is not int or token_budget < 100:
        token_budget = 1200
    md = format_knowledge_map_l0(
        snapshot["repository"],
        snapshot["categories"],
        snapshot["nodes"],
        category=category if isinstance(category, str) else None,
        token_budget=token_budget,
    )
    cat_filter = normalize_text(category) if isinstance(category, str) and category.strip() else ""
    nodes_compact = [
        {
            "id": n["id"],
            "name": n["name"],
            "brief": n.get("brief") or "",
            "categories": n.get("categories") or [],
            "degree": len(n.get("neighbors") or []),
        }
        for n in snapshot["nodes"]
        if not cat_filter or any(normalize_text(c) == cat_filter for c in (n.get("categories") or []))
    ]
    structured = {
        "repository": snapshot["repository"],
        "categories": snapshot["categories"],
        "node_count": len(nodes_compact),
        "nodes": nodes_compact,
    }
    return structured, md


def _tool_query_context(conn, mcp_ctx: dict, rid: str, args: dict, _request_id: str):
    query = args.get("query") or ""
    if not isinstance(query, str):
        raise AppError(400, "validation_error", "Tham số query phải là chuỗi.")
    category = args.get("category") if isinstance(args.get("category"), str) else None
    limit = args.get("limit", args.get("max_nodes", 8))
    if type(limit) is not int or limit < 1:
        limit = 8
    limit = min(limit, 30)
    token_budget = args.get("token_budget", 2000)
    if type(token_budget) is not int or token_budget < 200:
        token_budget = 2000

    snapshot = graph_service.get_snapshot(conn, mcp_ctx["actor"], rid)
    node_by_id = {n["id"]: n for n in snapshot["nodes"]}
    matched = graph_service.search_nodes(conn, mcp_ctx["actor"], rid, query, limit=limit, category=category)
    if not matched and not query.strip():
        matched = snapshot["nodes"][:limit]

    matched_ids = {n["id"] for n in matched}
    co_counts: dict[str, int] = {}
    enriched_matched: list[dict] = []
    for n in matched:
        nb_ids = n.get("neighbors") or []
        nb_names = [node_by_id[nb]["name"] for nb in nb_ids if nb in node_by_id]
        for nb in nb_ids:
            if nb not in matched_ids and nb in node_by_id:
                co_counts[nb] = co_counts.get(nb, 0) + 1
        enriched_matched.append({**n, "neighbor_names": nb_names})

    # Rank 1-hop neighbors by graph co-occurrence with matched nodes.
    sorted_nb_ids = sorted(co_counts.keys(), key=lambda nid: (-co_counts[nid], node_by_id[nid]["name"]))[:12]
    neighbor_briefs = [
        {
            "id": nid,
            "name": node_by_id[nid]["name"],
            "brief": node_by_id[nid].get("brief") or "",
            "categories": node_by_id[nid].get("categories") or [],
            "co_occurrence": co_counts[nid],
        }
        for nid in sorted_nb_ids
    ]

    context_ids = matched_ids | set(sorted_nb_ids)
    named_edges = [
        {
            "from_name": node_by_id[e["node_a_id"]]["name"],
            "to_name": node_by_id[e["node_b_id"]]["name"],
            "is_directed": bool(e.get("is_directed", False)),
            "relation_type": e.get("relation_type") or "related",
            "source": e.get("source", "manual"),
        }
        for e in snapshot["edges"]
        if e["node_a_id"] in context_ids
        and e["node_b_id"] in context_ids
        and e["node_a_id"] in node_by_id
        and e["node_b_id"] in node_by_id
    ]

    md = format_context_l1(
        snapshot["repository"],
        query,
        enriched_matched,
        neighbor_briefs,
        named_edges,
        token_budget=token_budget,
    )
    structured = {
        "repository": snapshot["repository"],
        "query": query,
        "matched_nodes": enriched_matched,
        "neighbor_briefs": neighbor_briefs,
        "edges": named_edges,
    }
    return structured, md


def _tool_search_nodes(conn, mcp_ctx: dict, rid: str, args: dict, _request_id: str):
    raw_query = args.get("query") or args.get("q") or ""
    if not isinstance(raw_query, str):
        raise AppError(400, "validation_error", "Tham số query phải là chuỗi.")
    limit = args.get("limit", 20)
    if type(limit) is not int or limit < 1:
        limit = 20
    limit = min(limit, 100)
    token_budget = args.get("token_budget", 1500)
    if type(token_budget) is not int or token_budget < 200:
        token_budget = 1500
    token_budget = min(token_budget, 6000)
    category = args.get("category") if isinstance(args.get("category"), str) else None

    matched = graph_service.search_nodes(conn, mcp_ctx["actor"], rid, raw_query, limit=limit, category=category)
    lines = [f"# Search: {raw_query or '*'} ({len(matched)} results)"]
    for n in matched:
        cats = ", ".join(n.get("categories") or [])
        cat_tag = f" [{cats}]" if cats else ""
        snippet = " ".join((n.get("snippet") or n.get("brief") or "").split())[:160]
        lines.append(f"- [[{n['name']}]]{cat_tag}: {snippet or '(không có tóm tắt)'}")
        n_meta = n.get("metadata") if isinstance(n.get("metadata"), dict) else {}
        n_files = (n_meta.get("files") or [])[:3]
        n_syms = (n_meta.get("symbols") or [])[:4]
        anchor_bits: list[str] = []
        if n_files:
            anchor_bits.append("Files: " + ", ".join(f"`{f}`" for f in n_files))
        if n_syms:
            anchor_bits.append("Symbols: " + ", ".join(f"`{s}`" for s in n_syms))
        if anchor_bits:
            lines.append("  " + " | ".join(anchor_bits))
    structured = {
        "repository_id": rid,
        "query": raw_query,
        "category": category,
        "total": len(matched),
        "nodes": matched,
    }
    return structured, _trim_to_token_budget(lines, token_budget)


def _tool_get_node(conn, mcp_ctx: dict, rid: str, args: dict, _request_id: str):
    ref = _extract_node_ref(args)
    resolved = graph_service.resolve_node_ref(conn, rid, ref)
    node = graph_service.get_node(conn, mcp_ctx["actor"], rid, resolved["id"])
    snapshot = graph_service.get_snapshot(conn, mcp_ctx["actor"], rid)
    node_by_id = {n["id"]: n for n in snapshot["nodes"]}
    name_by_id = {nid: n["name"] for nid, n in node_by_id.items()}
    neighbor_lines: list[str] = []
    for e in snapshot.get("edges") or []:
        formatted = _format_incident_edge(node["id"], e, name_by_id)
        if formatted:
            neighbor_lines.append(formatted)
    if not neighbor_lines:
        neighbor_lines = [
            f"<-> [[{node_by_id[nb]['name']}]]"
            for nb in (node.get("neighbors") or [])
            if nb in node_by_id
        ]

    section_title = args.get("section_title") if isinstance(args.get("section_title"), str) else None
    token_budget = args.get("token_budget", 2500)
    if type(token_budget) is not int or token_budget < 200:
        token_budget = 2500

    md = format_node_l2(node, neighbor_lines, section_title=section_title, token_budget=token_budget)
    return node, md


def _tool_get_neighbors(conn, mcp_ctx: dict, rid: str, args: dict, _request_id: str):
    ref = _extract_node_ref(args)
    depth = args.get("depth", 1)
    if type(depth) is not int or depth not in (1, 2):
        depth = 1
    direction = str(args.get("direction") or "both").strip().lower()
    if direction not in {"both", "upstream", "downstream"}:
        raise AppError(400, "validation_error", "Tham số direction phải là 'both', 'upstream' hoặc 'downstream'.")
    token_budget = args.get("token_budget", 2000)
    if type(token_budget) is not int or token_budget < 200:
        token_budget = 2000

    resolved = graph_service.resolve_node_ref(conn, rid, ref)
    result = graph_service.get_neighbors(conn, mcp_ctx["actor"], rid, resolved["id"], depth=depth, direction=direction)
    center = result["node"]
    neighbors = result["neighbors"]
    name_by_id = {center["id"]: center["name"], **{n["id"]: n["name"] for n in neighbors}}
    named_edges = [
        {
            "from_name": name_by_id.get(e["node_a_id"], e["node_a_id"]),
            "to_name": name_by_id.get(e["node_b_id"], e["node_b_id"]),
            "is_directed": bool(e.get("is_directed", False)),
            "relation_type": e.get("relation_type") or "related",
            "source": e.get("source", "manual"),
        }
        for e in result["edges"]
    ]
    lines = [f"# Neighbors of [[{center['name']}]] (depth={depth}, direction={direction}, total={len(neighbors)})"]
    for nb in neighbors:
        brief = " ".join((nb.get("brief") or "").split())[:140]
        lines.append(f"- [[{nb['name']}]]: {brief or '(không có tóm tắt)'}")
    if named_edges:
        lines.append("\n## Edges")
        for e in named_edges:
            lines.append(
                "- "
                + _format_edge_arrow(
                    e["from_name"],
                    e["to_name"],
                    is_directed=e["is_directed"],
                    relation_type=e["relation_type"],
                )
            )
    structured = {
        "repository_id": rid,
        "depth": depth,
        "direction": direction,
        **result,
    }
    return structured, _trim_to_token_budget(lines, token_budget)


def _tool_find_path(conn, mcp_ctx: dict, rid: str, args: dict, _request_id: str):
    source = args.get("source") or args.get("source_ref") or args.get("from")
    target = args.get("target") or args.get("target_ref") or args.get("to")
    if not isinstance(source, str) or not source.strip() or not isinstance(target, str) or not target.strip():
        raise AppError(400, "validation_error", "Cần cung cấp source và target hợp lệ.")
    max_hops = args.get("max_hops", 5)
    if type(max_hops) is not int:
        max_hops = 5
    max_hops = max(1, min(max_hops, 5))
    direction = str(args.get("direction") or "both").strip().lower()
    if direction not in {"both", "upstream", "downstream"}:
        raise AppError(400, "validation_error", "Tham số direction phải là 'both', 'upstream' hoặc 'downstream'.")

    result = graph_service.find_shortest_path(
        conn, mcp_ctx["actor"], rid, source.strip(), target.strip(), max_hops=max_hops, direction=direction
    )
    if result.get("found"):
        chain = " -> ".join(f"[[{n['name']}]]" for n in result.get("path") or [])
        md = f"# Shortest Path ({result.get('hops', 0)} hops, direction={direction})\n{chain}"
    else:
        md = f"# Shortest Path\nKhông tìm thấy đường nối giữa '{source}' và '{target}' trong tối đa {max_hops} bước."
    return result, md


def _extract_incoming_metadata(args: dict, existing_meta: dict | None = None) -> dict | None:
    meta_fields = ("node_type", "files", "symbols", "endpoints", "commit_sha", "file_hashes", "last_synced_at")
    has_meta = "metadata" in args or any(k in args for k in meta_fields)
    if not has_meta:
        return None
    merged: dict[str, Any] = dict(existing_meta) if isinstance(existing_meta, dict) else {}
    if isinstance(args.get("metadata"), dict):
        merged.update(args["metadata"])
    for key in meta_fields:
        if key in args and args[key] is not None:
            merged[key] = args[key]
    return graph_service.normalize_node_metadata(merged)


def _tool_upsert_node(conn, mcp_ctx: dict, rid: str, args: dict, request_id: str):
    existing: dict | None = None
    if args.get("node_id"):
        resolved = graph_service.resolve_node_ref(conn, rid, str(args["node_id"]))
        existing = graph_service.get_node(conn, mcp_ctx["actor"], rid, resolved["id"])
    elif isinstance(args.get("name"), str) and args["name"].strip():
        try:
            resolved = graph_service.resolve_node_ref(conn, rid, args["name"].strip())
            existing = graph_service.get_node(conn, mcp_ctx["actor"], rid, resolved["id"])
        except AppError as exc:
            if exc.status != 404:
                raise
            existing = None
    else:
        raise AppError(400, "validation_error", "Cần cung cấp name hoặc node_id để tạo/cập nhật Node.")

    clean_data = {
        k: v
        for k, v in args.items()
        if k
        not in (
            "repository_id",
            "node_id",
            "node_type",
            "files",
            "symbols",
            "endpoints",
            "commit_sha",
            "file_hashes",
            "last_synced_at",
        )
    }
    incoming_meta = _extract_incoming_metadata(args, existing.get("metadata") if existing else None)
    if incoming_meta is not None:
        clean_data["metadata"] = incoming_meta
    if "neighbors" in clean_data and isinstance(clean_data["neighbors"], list):
        clean_data["neighbors"] = _resolve_neighbor_refs(conn, rid, clean_data["neighbors"])

    if existing is None:
        def _exec_create():
            created = graph_service.create_node(conn, mcp_ctx["actor"], rid, clean_data)
            return created["id"], None, created, created

        def _prop_create():
            return ai_service.create_proposal(
                conn,
                mcp_ctx["actor"],
                rid,
                {**clean_data, "op": "create_node"},
                authorization_id=mcp_ctx["authorization_id"],
                source="mcp",
                request_id=request_id,
            )

        res = _dispatch_mutation(conn, mcp_ctx, rid, operation="create_node", execute_fn=_exec_create, proposal_fn=_prop_create)
    else:
        nid = existing["id"]

        def _exec_update():
            updated = graph_service.update_node(
                conn, mcp_ctx["actor"], rid, nid, {**clean_data, "version": existing["version"]}
            )
            return nid, existing, updated, updated

        def _prop_update():
            return ai_service.create_proposal(
                conn,
                mcp_ctx["actor"],
                rid,
                {**clean_data, "op": "update_node", "node_id": nid},
                authorization_id=mcp_ctx["authorization_id"],
                source="mcp",
                request_id=request_id,
            )

        res = _dispatch_mutation(conn, mcp_ctx, rid, operation="update_node", execute_fn=_exec_update, proposal_fn=_prop_update)

    md = (
        f"Mode: `{res['mode']}`"
        + (f" | revision_id: `{res['revision_id']}`" if res.get("revision_id") else "")
        + (f" | proposal_id: `{res['proposal']['id']}`" if res.get("proposal") else "")
    )
    return res, md


def _resolve_section_title(patch_data: dict) -> str:
    """Extract section title with fallback order: section_title -> title -> heading."""
    for key in ("section_title", "title", "heading"):
        val = patch_data.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


def _apply_section_entry(sections: list[dict[str, Any]], entry: dict) -> bool:
    sec_title = _resolve_section_title(entry)
    if not sec_title:
        return False
    action = str(entry.get("action") or "upsert").strip().lower()
    target_norm = normalize_text(sec_title)
    if action == "delete":
        sections[:] = [s for s in sections if normalize_text(s.get("title") or "") != target_norm]
        return True
    raw_content = entry.get("content")
    content = str(raw_content) if raw_content is not None else ""
    for s in sections:
        if normalize_text(s.get("title") or "") == target_norm:
            s["title"] = sec_title
            s["content"] = content
            return True
    sections.append({"title": sec_title, "content": content})
    return True


def _compute_patched_node_fields(current: dict, patch_data: dict) -> dict[str, Any]:
    """Preview section/description patch fields for review-mode update_node proposals."""
    updates: dict[str, Any] = {}
    append_desc = patch_data.get("append_description")
    if isinstance(append_desc, str) and append_desc.strip():
        base_desc = (current.get("description") or "").rstrip()
        updates["description"] = f"{base_desc}\n\n{append_desc.strip()}" if base_desc else append_desc.strip()

    sections = [dict(s) for s in (current.get("sections") or [])]
    sections_changed = False
    if _apply_section_entry(sections, patch_data):
        sections_changed = True

    raw_sections = patch_data.get("sections")
    if isinstance(raw_sections, list):
        if patch_data.get("replace_sections"):
            replaced_secs: list[dict[str, Any]] = []
            for entry in raw_sections:
                if isinstance(entry, dict):
                    t = _resolve_section_title(entry)
                    c = str(entry.get("content")) if entry.get("content") is not None else ""
                    if t or c.strip():
                        replaced_secs.append({"title": t, "content": c})
            sections = replaced_secs
            sections_changed = True
        else:
            for entry in raw_sections:
                if isinstance(entry, dict) and _apply_section_entry(sections, entry):
                    sections_changed = True

    if sections_changed:
        updates["sections"] = sections
    return updates


def _tool_patch_node_section(conn, mcp_ctx: dict, rid: str, args: dict, request_id: str):
    ref = _extract_node_ref(args)
    resolved = graph_service.resolve_node_ref(conn, rid, ref)
    current = graph_service.get_node(conn, mcp_ctx["actor"], rid, resolved["id"])
    patch_data = {k: v for k, v in args.items() if k not in ("repository_id", "node_id", "name", "node_ref", "node")}

    def _exec():
        updated = graph_service.patch_node_section(conn, mcp_ctx["actor"], rid, current["id"], patch_data)
        return current["id"], current, updated, updated

    def _prop():
        updates = _compute_patched_node_fields(current, patch_data)
        return ai_service.create_proposal(
            conn,
            mcp_ctx["actor"],
            rid,
            {"op": "update_node", "node_id": current["id"], **updates},
            authorization_id=mcp_ctx["authorization_id"],
            source="mcp",
            request_id=request_id,
        )

    res = _dispatch_mutation(conn, mcp_ctx, rid, operation="patch_node_section", execute_fn=_exec, proposal_fn=_prop)
    md = f"Patched [[{current['name']}]] | mode=`{res['mode']}`"
    return res, md


def _delete_matching_edges(
    conn,
    rid: str,
    src_id: str,
    dst_id: str,
    *,
    is_directed: bool,
    relation_type: str,
    match_relation: bool,
) -> None:
    if match_relation:
        if is_directed:
            conn.execute(
                """
                DELETE FROM edges
                WHERE repository_id = %s
                  AND node_a_id = %s AND node_b_id = %s
                  AND is_directed = true
                  AND lower(btrim(relation_type)) = lower(%s)
                """,
                (rid, src_id, dst_id, relation_type),
            )
        else:
            a, b = (src_id, dst_id) if str(src_id) < str(dst_id) else (dst_id, src_id)
            conn.execute(
                """
                DELETE FROM edges
                WHERE repository_id = %s
                  AND least(node_a_id, node_b_id) = %s
                  AND greatest(node_a_id, node_b_id) = %s
                  AND is_directed = false
                  AND lower(btrim(relation_type)) = lower(%s)
                """,
                (rid, a, b, relation_type),
            )
    else:
        conn.execute(
            """
            DELETE FROM edges
            WHERE repository_id = %s
              AND ((node_a_id = %s AND node_b_id = %s) OR (node_a_id = %s AND node_b_id = %s))
            """,
            (rid, src_id, dst_id, dst_id, src_id),
        )


def _tool_manage_edges(conn, mcp_ctx: dict, rid: str, args: dict, request_id: str):
    raw_edges = args.get("edges") or []
    if not isinstance(raw_edges, list):
        raise AppError(400, "validation_error", "Tham số edges phải là danh sách.")
    auto_link_node = args.get("auto_link_node")

    resolved_ops: list[tuple[dict, dict, str, bool, str, bool]] = []
    for item in raw_edges:
        if not isinstance(item, dict):
            raise AppError(400, "validation_error", "Mỗi phần tử trong edges phải là đối tượng.")
        src = item.get("from") or item.get("source")
        dst = item.get("to") or item.get("target")
        action = (item.get("action") or "create").strip().lower()
        if action not in ("create", "remove"):
            raise AppError(400, "validation_error", "Hành động cạnh phải là 'create' hoặc 'remove'.")
        if not isinstance(src, str) or not src.strip() or not isinstance(dst, str) or not dst.strip():
            raise AppError(400, "validation_error", "Mỗi cạnh phải có 'from' và 'to'.")
        src_node = graph_service.resolve_node_ref(conn, rid, src.strip())
        dst_node = graph_service.resolve_node_ref(conn, rid, dst.strip())
        is_directed, relation_type = _extract_edge_direction_and_relation(item, default_directed=False)
        has_explicit_rel = bool(item.get("relation_type") or item.get("relation") or item.get("label"))
        resolved_ops.append((src_node, dst_node, action, is_directed, relation_type, has_explicit_rel))

    def _exec():
        applied: list[dict] = []
        for src_node, dst_node, action, is_directed, relation_type, has_explicit_rel in resolved_ops:
            if action == "create":
                graph_service.upsert_edge(
                    conn,
                    rid,
                    src_node["id"],
                    dst_node["id"],
                    source="manual",
                    is_directed=is_directed,
                    relation_type=relation_type,
                )
            else:
                _delete_matching_edges(
                    conn,
                    rid,
                    src_node["id"],
                    dst_node["id"],
                    is_directed=is_directed,
                    relation_type=relation_type,
                    match_relation=has_explicit_rel,
                )
            applied.append(
                {
                    "from": src_node["name"],
                    "to": dst_node["name"],
                    "action": action,
                    "is_directed": is_directed,
                    "relation_type": relation_type,
                }
            )
        if applied:
            cache.invalidate_repo(rid)
        auto_result = None
        if isinstance(auto_link_node, str) and auto_link_node.strip():
            target = graph_service.resolve_node_ref(conn, rid, auto_link_node.strip())
            auto_result = graph_service.auto_link_node(conn, mcp_ctx["actor"], rid, target["id"])
        summary = {"applied_edges": applied, "auto_link": auto_result}
        return None, None, summary, summary

    def _prop():
        proposals: list[dict] = []
        for src_node, dst_node, action, is_directed, relation_type, _has_explicit_rel in resolved_ops:
            proposals.append(
                ai_service.create_proposal(
                    conn,
                    mcp_ctx["actor"],
                    rid,
                    {
                        "op": "create_edge" if action == "create" else "remove_edge",
                        "source_node_id": src_node["id"],
                        "target_node_id": dst_node["id"],
                        "is_directed": is_directed,
                        "relation_type": relation_type,
                    },
                    authorization_id=mcp_ctx["authorization_id"],
                    source="mcp",
                    request_id=request_id,
                )
            )
        return proposals[0] if len(proposals) == 1 else {"proposals": proposals}

    res = _dispatch_mutation(conn, mcp_ctx, rid, operation="manage_edges", execute_fn=_exec, proposal_fn=_prop)
    md = f"Managed {len(resolved_ops)} edge(s) | mode=`{res['mode']}`"
    return res, md


def _tool_batch_merge_graph(conn, mcp_ctx: dict, rid: str, args: dict, request_id: str):
    conflict_strategy = args.get("conflict_strategy", "merge_append")
    auto_link = bool(args.get("auto_link", False))
    dry_run = bool(args.get("dry_run", False))
    payload = args["payload"] if isinstance(args.get("payload"), dict) else {
        "schema_version": args.get("schema_version", "1.0"),
        "categories": args.get("categories", []),
        "nodes": args.get("nodes", []),
        "edges": args.get("edges", []),
    }

    preview = io_service.merge_graph_batch(
        conn,
        mcp_ctx["actor"],
        rid,
        payload,
        conflict_strategy=conflict_strategy,
        auto_link=auto_link,
        dry_run=True,
        request_id=request_id,
    )
    if dry_run:
        md = (
            f"# Merge Preview ({conflict_strategy})\n"
            f"- valid={preview['valid']} | create={preview['to_create']} | merge={preview['to_merge']} | skip={preview['to_skip']} | new_edges={preview['new_edges']}"
        )
        return preview, md

    # Safety guardrail: overwriting > effective threshold existing nodes requires human approval even in auto mode.
    overwrite_limit = _effective_auto_overwrite_max_nodes()
    force_review = conflict_strategy == "overwrite" and int(preview.get("to_merge") or 0) > overwrite_limit
    guardrail_reason = (
        f"Ghi đè {preview['to_merge']} Node vượt ngưỡng an toàn ({overwrite_limit}), chuyển sang đề xuất duyệt."
        if force_review
        else ""
    )

    def _exec():
        merged = io_service.merge_graph_batch(
            conn,
            mcp_ctx["actor"],
            rid,
            payload,
            conflict_strategy=conflict_strategy,
            auto_link=auto_link,
            dry_run=False,
            request_id=request_id,
        )
        return None, None, merged, merged

    def _prop():
        return ai_service.create_proposal(
            conn,
            mcp_ctx["actor"],
            rid,
            {
                "op": "batch_merge_graph",
                "payload": payload,
                "conflict_strategy": conflict_strategy,
                "auto_link": auto_link,
            },
            authorization_id=mcp_ctx["authorization_id"],
            source="mcp",
            request_id=request_id,
        )

    res = _dispatch_mutation(
        conn,
        mcp_ctx,
        rid,
        operation="batch_merge_graph",
        execute_fn=_exec,
        proposal_fn=_prop,
        force_review=force_review,
        force_review_reason=guardrail_reason,
    )
    md = f"Batch merge ({conflict_strategy}) | mode=`{res['mode']}`"
    if guardrail_reason:
        md += f" | guardrail: {guardrail_reason}"
    return res, md


def _tool_delete_node(conn, mcp_ctx: dict, rid: str, args: dict, request_id: str):
    ref = _extract_node_ref(args)
    resolved = graph_service.resolve_node_ref(conn, rid, ref)
    current = graph_service.get_node(conn, mcp_ctx["actor"], rid, resolved["id"])

    reconnect_id: str | None = None
    if args.get("reconnect_to"):
        target = graph_service.resolve_node_ref(conn, rid, str(args["reconnect_to"]).strip())
        reconnect_id = target["id"]

    def _exec():
        del_payload: dict[str, Any] = {"version": current["version"]}
        if reconnect_id is not None:
            del_payload["reconnect_to"] = reconnect_id
        deleted = graph_service.delete_node(conn, mcp_ctx["actor"], rid, current["id"], del_payload)
        return current["id"], current, None, deleted

    def _prop():
        prop_payload: dict[str, Any] = {"op": "delete_node", "node_id": current["id"]}
        if reconnect_id is not None:
            prop_payload["reconnect_to"] = reconnect_id
        return ai_service.create_proposal(
            conn,
            mcp_ctx["actor"],
            rid,
            prop_payload,
            authorization_id=mcp_ctx["authorization_id"],
            source="mcp",
            request_id=request_id,
        )

    res = _dispatch_mutation(conn, mcp_ctx, rid, operation="delete_node", execute_fn=_exec, proposal_fn=_prop)
    md = f"Delete [[{current['name']}]] | mode=`{res['mode']}`"
    return res, md


def _tool_list_proposals(conn, mcp_ctx: dict, rid: str, _args: dict, _request_id: str):
    items = ai_service.list_proposals(conn, mcp_ctx["actor"], rid)
    lines = [f"# Proposals ({len(items)})"]
    for p in items[:20]:
        op = (p.get("payload") or {}).get("op", "?")
        lines.append(f"- `{p['id']}` [{p['status']}] op={op}")
    return {"repository_id": rid, "total": len(items), "proposals": items}, "\n".join(lines)


def _tool_list_revisions(conn, mcp_ctx: dict, rid: str, args: dict, _request_id: str):
    limit = args.get("limit", 30)
    if type(limit) is not int or limit < 1:
        limit = 30
    limit = min(limit, 100)
    items = graph_service.list_revisions(conn, mcp_ctx["actor"], rid, limit=limit)
    lines = [f"# Revisions ({len(items)})"]
    for r in items:
        rev_flag = " (reverted)" if r.get("reverted_at") else ""
        lines.append(f"- `{r['id']}` [{r.get('source')}] {r.get('operation')}{rev_flag}")
    return {"repository_id": rid, "total": len(items), "revisions": items}, "\n".join(lines)


# --- Project P Workflow Handlers ---
def _update_repo_metadata(conn, repo_id: str, incoming_meta: dict) -> dict:
    row = conn.execute(
        "SELECT COALESCE(metadata, '{}'::jsonb) AS metadata FROM repositories WHERE id = %s",
        (repo_id,),
    ).fetchone()
    current = dict(row["metadata"]) if row and isinstance(row["metadata"], dict) else {}
    current.update({k: v for k, v in incoming_meta.items() if v is not None})
    conn.execute(
        "UPDATE repositories SET metadata = %s::jsonb, updated_at = now() WHERE id = %s",
        (json.dumps(current, ensure_ascii=False, default=str), repo_id),
    )
    cache.invalidate_repo(repo_id)
    return current


def _tool_create_or_update_repository(conn, mcp_ctx: dict, rid: str | None, args: dict, _request_id: str):
    actor = mcp_ctx["actor"]
    create_new = bool(args.get("create_new", False))
    bind_auth = bool(args.get("bind_authorization", True))
    bound_authorization = False

    if rid is None or (create_new and mcp_ctx.get("bound_repository_id") is None):
        repo_name = args.get("name")
        if not isinstance(repo_name, str) or not repo_name.strip():
            raise AppError(400, "validation_error", "Cần cung cấp tên kho (name) khi tạo kho tri thức mới.")
        repo = repo_service.create_repo(
            conn,
            actor,
            {
                "name": repo_name.strip(),
                "description": args.get("description", ""),
                "visibility": args.get("visibility", "private"),
            },
        )
        action = "created"
        if bind_auth and mcp_ctx.get("bound_repository_id") is None and mcp_ctx.get("authorization_id"):
            mcp_access_service.bind_authorization_repository(conn, mcp_ctx["authorization_id"], repo["id"])
            bound_authorization = True
    else:
        current = repo_service.get_repo_for_write(conn, rid, actor)
        update_payload: dict[str, Any] = {"version": current["version"]}
        for field in ("name", "description", "visibility", "home_node_id"):
            if field in args and args[field] is not None:
                update_payload[field] = args[field]
        repo = repo_service.update_repo(conn, actor, rid, update_payload)
        action = "updated"

    repo_meta: dict[str, Any] = {}
    if isinstance(args.get("metadata"), dict) and args["metadata"]:
        repo_meta = _update_repo_metadata(conn, repo["id"], args["metadata"])
    else:
        row = conn.execute(
            "SELECT COALESCE(metadata, '{}'::jsonb) AS metadata FROM repositories WHERE id = %s",
            (repo["id"],),
        ).fetchone()
        if row and isinstance(row["metadata"], dict):
            repo_meta = dict(row["metadata"])

    structured = {
        "action": action,
        "repository_id": repo["id"],
        "repository": repo,
        "metadata": repo_meta,
        "bound_authorization": bound_authorization,
    }
    md = (
        f"# Repository {action.title()}: **{repo['name']}**\n"
        f"- ID: `{repo['id']}` | visibility=`{repo.get('visibility')}` | v{repo.get('version')}\n"
        f"- Bound Authorization: `{bound_authorization}`"
    )
    return structured, md


def _tool_get_project_digest(conn, mcp_ctx: dict, rid: str, args: dict, _request_id: str):
    since_version = args.get("since_version")
    if since_version is not None and type(since_version) is not int:
        raise AppError(400, "validation_error", "Tham số since_version phải là số nguyên.")
    token_budget = args.get("token_budget", 750)
    if type(token_budget) is not int or token_budget < 200:
        token_budget = 750
    token_budget = min(token_budget, 2000)
    current_commit_sha = args.get("current_commit_sha")
    if current_commit_sha is not None and not isinstance(current_commit_sha, str):
        raise AppError(400, "validation_error", "Tham số current_commit_sha phải là chuỗi.")
    current_file_hashes = args.get("current_file_hashes")
    if current_file_hashes is not None and not isinstance(current_file_hashes, dict):
        raise AppError(400, "validation_error", "Tham số current_file_hashes phải là đối tượng JSON.")

    digest = graph_service.get_project_digest(
        conn,
        mcp_ctx["actor"],
        rid,
        since_version=since_version,
        token_budget=token_budget,
        current_commit_sha=current_commit_sha,
        current_file_hashes=current_file_hashes,
    )
    repo = digest["repository"]
    meta = repo.get("metadata") if isinstance(repo.get("metadata"), dict) else {}
    freshness = digest.get("freshness") if isinstance(digest.get("freshness"), dict) else {}
    lines: list[str] = [
        f"# Project Digest: {repo['name']} (v{repo.get('version', 1)} | {repo.get('node_count', 0)} nodes, {repo.get('edge_count', 0)} edges)"
    ]
    if repo.get("description"):
        lines.append(" ".join(str(repo["description"]).split())[:160])

    meta_bits: list[str] = []
    if meta.get("project_root_name"):
        meta_bits.append(f"Root: `{meta['project_root_name']}`")
    if meta.get("tech_stack") and isinstance(meta["tech_stack"], list):
        meta_bits.append("Stack: " + ", ".join(str(x) for x in meta["tech_stack"][:8]))
    if meta.get("last_synced_commit"):
        meta_bits.append(f"Commit: `{meta['last_synced_commit']}`")
    if meta.get("last_synced_at"):
        synced_short = str(meta["last_synced_at"])[:10]
        if synced_short:
            meta_bits.append(f"Synced: `{synced_short}`")
    tracked_files = int(freshness.get("tracked_file_count") or 0)
    hashed_files = int(freshness.get("hashed_file_count") or 0)
    if tracked_files:
        anchor_stat = f"Anchors: {tracked_files} files" + (f" ({hashed_files} hashed)" if hashed_files else "")
        meta_bits.append(anchor_stat)
    if meta_bits:
        lines.append(" | ".join(meta_bits))

    if freshness.get("commit_drift"):
        lines.append(
            f"Drift warning: graph commit `{freshness.get('last_synced_commit')}` != current `{freshness.get('current_commit_sha')}`."
        )
    stale_nodes = freshness.get("stale_nodes") or []
    if stale_nodes:
        stale_preview = ", ".join(f"[[{s['name']}]]" for s in stale_nodes[:5])
        lines.append(f"Stale nodes ({len(stale_nodes)}): {stale_preview}")

    home = digest.get("home_node")
    if home:
        lines.append(f"Home: [[{home['name']}]] — {home.get('brief') or ''}".rstrip(" —"))

    cats = list(digest.get("categories") or [])
    if cats:
        canonical_idx = {normalize_text(name): idx for idx, name in enumerate(_CANONICAL_PROJECT_ORDER)}
        cats.sort(key=lambda c: (canonical_idx.get(normalize_text(c.get("name") or ""), 99), normalize_text(c.get("name") or "")))
        cat_summary = ", ".join(f"{c['name']} ({c.get('node_count', 0)})" for c in cats[:10])
        lines.append(f"\n## Categories\n{cat_summary}")

    hubs = digest.get("hub_nodes") or []
    if hubs:
        snapshot = graph_service.get_snapshot(conn, mcp_ctx["actor"], rid)
        name_by_id = {n["id"]: n["name"] for n in snapshot.get("nodes") or []}
        snap_edges = snapshot.get("edges") or []
        lines.append("\n## Top Hubs")
        for h in hubs:
            h_meta = h.get("metadata") or {}
            h_files = (h_meta.get("files") or [])[:2]
            h_syms = (h_meta.get("symbols") or [])[:3]
            f_tag = " [" + ", ".join(f"`{f}`" for f in h_files) + "]" if h_files else ""
            s_tag = " {" + ", ".join(f"`{s}`" for s in h_syms) + "}" if h_syms else ""
            deg = h.get("neighbor_count", 0)
            brief = (h.get("brief") or "")[:90]
            lines.append(f"- [[{h['name']}]] ({deg} links){f_tag}{s_tag}: {brief or '(chưa có tóm tắt)'}")
            hid = h.get("id")
            if hid:
                incident: list[str] = []
                for e in snap_edges:
                    fmt = _format_incident_edge(hid, e, name_by_id)
                    if fmt:
                        incident.append(fmt)
                        if len(incident) >= 4:
                            break
                if incident:
                    lines.append("  Edges: " + ", ".join(incident))

    deltas = digest.get("delta_nodes") or []
    if deltas:
        delta_hdr = f"## Changed Since v{since_version}" if since_version is not None else "## Recently Updated"
        lines.append(f"\n{delta_hdr}")
        for d in deltas[:6]:
            lines.append(f"- [[{d['name']}]] (v{d.get('version', 1)}): {(d.get('brief') or '')[:80]}")

    md = _trim_to_token_budget(lines, token_budget)
    return digest, md


def _tool_ingest_project_blueprint(conn, mcp_ctx: dict, rid: str | None, args: dict, request_id: str):
    actor = mcp_ctx["actor"]
    approval_mode = mcp_ctx.get("approval_mode", "review")
    granted_scopes = set(mcp_ctx.get("scopes") or ())
    dry_run = bool(args.get("dry_run", False))
    conflict_strategy = args.get("conflict_strategy", "merge_append")
    auto_link = bool(args.get("auto_link", True))
    normalized_edges = _normalize_blueprint_edges(args.get("edges"))
    normalized_args = {**args, "edges": normalized_edges}

    if dry_run:
        if rid is None:
            raise AppError(400, "validation_error", "Chế độ dry_run yêu cầu kho tri thức đã tồn tại.")
        preview = io_service.ingest_project_blueprint(
            conn,
            actor,
            rid,
            normalized_args,
            authorization_id=mcp_ctx.get("authorization_id"),
            request_id=request_id,
        )
        md = (
            f"# Blueprint Preview ({conflict_strategy})\n"
            f"- valid={preview.get('valid')} | create={preview.get('to_create')} | merge={preview.get('to_merge')} | new_edges={preview.get('new_edges')}"
        )
        return preview, md

    if approval_mode == "auto" and "graph:write" in granted_scopes:
        if rid is None and "repository:write" not in granted_scopes:
            raise AppError(403, "forbidden", "Thiếu quyền MCP: repository:write để tự tạo kho tri thức mới.")
        ingested = io_service.ingest_project_blueprint(
            conn,
            actor,
            rid,
            normalized_args,
            authorization_id=mcp_ctx.get("authorization_id"),
            request_id=request_id,
        )
        target_rid = ingested["repository_id"]
        revision = graph_service.record_revision(
            conn,
            repo_id=target_rid,
            node_id=None,
            actor_id=actor["id"],
            authorization_id=mcp_ctx.get("authorization_id"),
            source="mcp",
            operation="ingest_project_blueprint",
            before_snapshot=None,
            after_snapshot=ingested,
        )
        res = {
            "mode": "auto_applied",
            "repository_id": target_rid,
            "revision_id": revision["id"],
            "result": ingested,
        }
        md = (
            f"# Project Blueprint Ingested (`auto_applied`)\n"
            f"- Repository ID: `{target_rid}` (created={ingested.get('created_repository')}, bound={ingested.get('bound_authorization')})\n"
            f"- Created: {ingested.get('created_nodes', 0)} | Merged: {ingested.get('merged_nodes', 0)} | Edges: {ingested.get('created_edges', 0)} | Categories: {ingested.get('imported_categories', 0)}\n"
            f"- Revision ID: `{revision['id']}`"
        )
        return res, md

    # Review mode: ensure a target repository exists to attach the BR-17 proposal.
    target_rid = rid
    created_repo = False
    if target_rid is None:
        if "repository:write" not in granted_scopes:
            raise AppError(
                403,
                "forbidden",
                "Token ở chế độ review chưa gắn kho tri thức và thiếu quyền repository:write để tạo kho mới.",
            )
        raw_repo = args.get("repository") if isinstance(args.get("repository"), dict) else {}
        repo_name = (
            raw_repo.get("name")
            or args.get("project_name")
            or args.get("project_root_name")
            or "Project Knowledge Graph"
        )
        new_repo = repo_service.create_repo(
            conn,
            actor,
            {
                "name": repo_name,
                "description": raw_repo.get("description") or args.get("description") or "",
                "visibility": raw_repo.get("visibility") or args.get("visibility") or "private",
            },
        )
        target_rid = new_repo["id"]
        created_repo = True
        if mcp_ctx.get("bound_repository_id") is None and mcp_ctx.get("authorization_id"):
            mcp_access_service.bind_authorization_repository(conn, mcp_ctx["authorization_id"], target_rid)

    proposal_payload = {
        "op": "batch_merge_graph",
        "payload": {
            "schema_version": "1.0",
            "categories": args.get("categories") or [],
            "nodes": args.get("nodes") or [],
            "edges": normalized_edges,
        },
        "conflict_strategy": conflict_strategy,
        "auto_link": auto_link,
    }
    proposal = ai_service.create_proposal(
        conn,
        actor,
        target_rid,
        proposal_payload,
        authorization_id=mcp_ctx["authorization_id"],
        source="mcp",
        request_id=request_id,
    )
    res = {
        "mode": "proposal_created",
        "repository_id": target_rid,
        "created_repository": created_repo,
        "proposal": proposal,
    }
    md = (
        f"# Project Blueprint Proposal Created (`proposal_created`)\n"
        f"- Repository ID: `{target_rid}` | Proposal ID: `{proposal['id']}`"
    )
    return res, md


def _tool_analyze_change_impact(conn, mcp_ctx: dict, rid: str, args: dict, _request_id: str):
    targets = args.get("targets")
    files = args.get("files")
    symbols = args.get("symbols")
    if targets is not None and not isinstance(targets, list):
        raise AppError(400, "validation_error", "Tham số targets phải là danh sách chuỗi.")
    if files is not None and not isinstance(files, list):
        raise AppError(400, "validation_error", "Tham số files phải là danh sách chuỗi.")
    if symbols is not None and not isinstance(symbols, list):
        raise AppError(400, "validation_error", "Tham số symbols phải là danh sách chuỗi.")
    depth = args.get("depth", 2)
    if type(depth) is not int or depth not in (1, 2):
        depth = 2
    direction = str(args.get("direction") or "both").strip().lower()
    if direction not in {"both", "upstream", "downstream"}:
        raise AppError(400, "validation_error", "Tham số direction phải là 'both', 'upstream' hoặc 'downstream'.")
    token_budget = args.get("token_budget", 1800)
    if type(token_budget) is not int or token_budget < 300:
        token_budget = 1800

    impact = graph_service.analyze_change_impact(
        conn,
        mcp_ctx["actor"],
        rid,
        targets=targets,
        files=files,
        symbols=symbols,
        depth=depth,
        direction=direction,
    )
    seeds = impact.get("seed_nodes") or []
    impacted_nodes = impact.get("impacted_nodes") or []
    unresolved = impact.get("unresolved_targets") or []

    hops: dict[str, int] = dict(impact.get("hops") or {})
    if not hops:
        for item in impacted_nodes:
            if item.get("id") and item.get("hop"):
                hops[item["id"]] = int(item["hop"])
    upstream_ids: list[str] = list(impact.get("upstream_ids") or [])
    downstream_ids: list[str] = list(impact.get("downstream_ids") or [])
    traversed_edges: list[dict] = list(impact.get("edges") or [])

    node_by_id: dict[str, dict] = {}
    for item in (*seeds, *impacted_nodes):
        if item.get("id") and item["id"] not in node_by_id:
            node_by_id[item["id"]] = item

    def _render_impact_node(nid: str) -> str:
        item = node_by_id.get(nid)
        if not item:
            return f"- `{nid}` (hop {hops.get(nid, 1)})"
        cats = ", ".join(item.get("categories") or [])
        cat_tag = f" [{cats}]" if cats else ""
        meta = item.get("metadata") or {}
        i_files = (meta.get("files") or [])[:3]
        i_syms = (meta.get("symbols") or [])[:4]
        f_tag = " [" + ", ".join(f"`{f}`" for f in i_files) + "]" if i_files else ""
        s_tag = " {" + ", ".join(f"`{sy}`" for sy in i_syms) + "}" if i_syms else ""
        hop = hops.get(nid, 1)
        return f"- [[{item['name']}]] (hop {hop}){cat_tag}{f_tag}{s_tag}: {item.get('brief') or '(chưa có tóm tắt)'}"

    lines: list[str] = [f"# Change Impact Analysis (depth={impact.get('depth', depth)}, direction={direction})"]
    if seeds:
        lines.append(f"\n## Seed Nodes ({len(seeds)})")
        for s in seeds:
            s_meta = s.get("metadata") or {}
            s_files = (s_meta.get("files") or [])[:3]
            s_syms = (s_meta.get("symbols") or [])[:4]
            f_tag = " [" + ", ".join(f"`{f}`" for f in s_files) + "]" if s_files else ""
            sy_tag = " {" + ", ".join(f"`{sy}`" for sy in s_syms) + "}" if s_syms else ""
            lines.append(f"- **[[{s['name']}]]**{f_tag}{sy_tag}: {s.get('brief') or '(chưa có tóm tắt)'}")
    else:
        lines.append("\n(Không tìm thấy Node khớp với targets/files đã cung cấp.)")

    if direction in ("both", "upstream"):
        up_sorted = sorted(
            [nid for nid in upstream_ids if nid in node_by_id],
            key=lambda nid: (hops.get(nid, 99), node_by_id[nid]["name"]),
        )
        lines.append(f"\n## Upstream (Callers / Dependents) ({len(up_sorted)})")
        if up_sorted:
            for nid in up_sorted:
                lines.append(_render_impact_node(nid))
        else:
            lines.append("- (Không có node upstream bị ảnh hưởng)")

    if direction in ("both", "downstream"):
        down_sorted = sorted(
            [nid for nid in downstream_ids if nid in node_by_id],
            key=lambda nid: (hops.get(nid, 99), node_by_id[nid]["name"]),
        )
        lines.append(f"\n## Downstream (Dependencies) ({len(down_sorted)})")
        if down_sorted:
            for nid in down_sorted:
                lines.append(_render_impact_node(nid))
        else:
            lines.append("- (Không có node downstream phụ thuộc)")

    named_edges: list[dict] = []
    if traversed_edges:
        lines.append(f"\n## Impacted Edges ({len(traversed_edges)})")
        seen_edge_lines: set[str] = set()
        for e in traversed_edges:
            a_id = e.get("node_a_id")
            b_id = e.get("node_b_id")
            from_name = node_by_id[a_id]["name"] if a_id in node_by_id else str(a_id)
            to_name = node_by_id[b_id]["name"] if b_id in node_by_id else str(b_id)
            is_directed = bool(e.get("is_directed", False))
            rel = str(e.get("relation_type") or "related").strip() or "related"
            edge_str = _format_edge_arrow(from_name, to_name, is_directed=is_directed, relation_type=rel)
            if edge_str not in seen_edge_lines:
                seen_edge_lines.add(edge_str)
                lines.append(f"- {edge_str}")
            named_edges.append(
                {
                    **e,
                    "from_name": from_name,
                    "to_name": to_name,
                    "is_directed": is_directed,
                    "relation_type": rel,
                }
            )

    if unresolved:
        lines.append("\n## Unresolved Targets")
        lines.append(", ".join(f"`{u}`" for u in unresolved))

    structured = {
        **impact,
        "direction": direction,
        "hops": hops,
        "upstream_ids": upstream_ids,
        "downstream_ids": downstream_ids,
        "edges": named_edges,
    }
    return structured, _trim_to_token_budget(lines, token_budget)


def _merge_anchor_metadata(existing: dict | None, incoming: dict | None, *, commit_sha: str = "") -> dict:
    base = dict(existing) if isinstance(existing, dict) else {}
    inc = dict(incoming) if isinstance(incoming, dict) else {}
    merged: dict[str, Any] = {}
    for scalar in ("node_type", "commit_sha", "last_synced_at"):
        val = inc.get(scalar) or base.get(scalar)
        if val:
            merged[scalar] = val
    if commit_sha:
        merged["commit_sha"] = commit_sha
    for list_key in ("files", "symbols", "endpoints"):
        combined: list[str] = []
        seen: set[str] = set()
        for src in (base.get(list_key), inc.get(list_key)):
            if isinstance(src, list):
                for val in src:
                    if isinstance(val, str) and val.strip() and val not in seen:
                        seen.add(val)
                        combined.append(val)
        if combined:
            merged[list_key] = combined
    merged_hashes: dict[str, str] = {}
    if isinstance(base.get("file_hashes"), dict):
        merged_hashes.update(base["file_hashes"])
    if isinstance(inc.get("file_hashes"), dict):
        merged_hashes.update(inc["file_hashes"])
    if merged_hashes:
        merged["file_hashes"] = merged_hashes
    return graph_service.normalize_node_metadata(merged)


def _tool_sync_project_delta(conn, mcp_ctx: dict, rid: str, args: dict, request_id: str):
    actor = mcp_ctx["actor"]
    raw_nodes = args.get("nodes") or []
    raw_sections = args.get("sections") or []
    raw_edges = args.get("edges") or []
    if not isinstance(raw_nodes, list):
        raise AppError(400, "validation_error", "Tham số nodes phải là danh sách.")
    if not isinstance(raw_sections, list):
        raise AppError(400, "validation_error", "Tham số sections phải là danh sách.")
    if not isinstance(raw_edges, list):
        raise AppError(400, "validation_error", "Tham số edges phải là danh sách.")

    approval_mode = mcp_ctx.get("approval_mode", "review")
    granted_scopes = set(mcp_ctx.get("scopes") or ())

    if approval_mode == "auto" and "graph:write" in granted_scopes:
        res = graph_service.sync_project_delta(
            conn,
            actor,
            rid,
            args,
            authorization_id=mcp_ctx.get("authorization_id"),
            source="mcp",
            request_id=request_id,
            default_directed=True,
        )
        md = (
            f"# Project Delta Synced (`auto_applied`)\n"
            f"- Commit: `{res.get('commit_sha') or '(none)'}` | Updated: {len(res.get('updated_nodes') or [])} "
            f"| Created: {len(res.get('created_nodes') or [])} | Edges: {len(res.get('applied_edges') or [])} "
            f"| Revisions: {len(res.get('revision_ids') or [])}"
        )
        return res, md

    # Review mode: create BR-17 proposals for each delta item.
    proposals: list[dict] = []
    for item in raw_nodes:
        if not isinstance(item, dict):
            continue
        ref = item.get("node_id") or item.get("node_ref") or item.get("name") or item.get("node")
        if not isinstance(ref, str) or not ref.strip():
            continue
        existing = None
        try:
            resolved = graph_service.resolve_node_ref(conn, rid, ref.strip())
            existing = graph_service.get_node(conn, actor, rid, resolved["id"])
        except AppError as exc:
            if exc.status != 404:
                raise
        inline_sec_title = _resolve_section_title(item)
        if existing is None:
            payload = {k: v for k, v in item.items() if k != "repository_id"}
            if not inline_sec_title and item.get("description") is None and item.get("content") is not None:
                payload["description"] = item["content"]
            if isinstance(payload.get("sections"), list):
                normalized_sections = []
                for sec_entry in payload["sections"]:
                    if isinstance(sec_entry, dict):
                        sec_copy = dict(sec_entry)
                        has_canon_title = any(
                            isinstance(sec_copy.get(k), str) and sec_copy.get(k).strip()
                            for k in ("section_title", "title")
                        )
                        if not has_canon_title:
                            heading_title = _resolve_section_title(sec_copy)
                            if heading_title:
                                sec_copy["title"] = heading_title
                        normalized_sections.append(sec_copy)
                    else:
                        normalized_sections.append(sec_entry)
                payload["sections"] = normalized_sections
            payload["op"] = "create_node"
            proposals.append(
                ai_service.create_proposal(
                    conn, actor, rid, payload, authorization_id=mcp_ctx["authorization_id"], source="mcp", request_id=request_id
                )
            )
        else:
            updates = _compute_patched_node_fields(existing, item)
            has_explicit_ref = any(
                isinstance(item.get(k), str) and item.get(k).strip()
                for k in ("node_id", "node_ref", "node")
            )
            for opt in ("name", "brief", "description", "aliases", "categories", "metadata"):
                if opt == "name" and not has_explicit_ref:
                    continue
                if item.get(opt) is not None and opt not in updates:
                    updates[opt] = item[opt]
            if (
                not inline_sec_title
                and item.get("description") is None
                and "description" not in updates
                and item.get("content") is not None
            ):
                updates["description"] = item["content"]
            if updates:
                proposals.append(
                    ai_service.create_proposal(
                        conn,
                        actor,
                        rid,
                        {"op": "update_node", "node_id": existing["id"], **updates},
                        authorization_id=mcp_ctx["authorization_id"],
                        source="mcp",
                        request_id=request_id,
                    )
                )
    for sec in raw_sections:
        if not isinstance(sec, dict):
            continue
        ref = sec.get("node_id") or sec.get("node_ref") or sec.get("name") or sec.get("node")
        if not isinstance(ref, str) or not ref.strip():
            continue
        try:
            resolved = graph_service.resolve_node_ref(conn, rid, ref.strip())
            existing = graph_service.get_node(conn, actor, rid, resolved["id"])
        except AppError as exc:
            if exc.status != 404:
                raise
            continue
        updates = _compute_patched_node_fields(existing, sec)
        if updates:
            proposals.append(
                ai_service.create_proposal(
                    conn,
                    actor,
                    rid,
                    {"op": "update_node", "node_id": existing["id"], **updates},
                    authorization_id=mcp_ctx["authorization_id"],
                    source="mcp",
                    request_id=request_id,
                )
            )
    for edge in raw_edges:
        if not isinstance(edge, dict):
            continue
        src = edge.get("from") or edge.get("source")
        dst = edge.get("to") or edge.get("target")
        action = (edge.get("action") or "create").strip().lower()
        if not isinstance(src, str) or not isinstance(dst, str) or action not in ("create", "remove"):
            continue
        try:
            src_node = graph_service.resolve_node_ref(conn, rid, src.strip())
            dst_node = graph_service.resolve_node_ref(conn, rid, dst.strip())
        except AppError as exc:
            if exc.status != 404:
                raise
            continue
        is_directed, relation_type = _extract_edge_direction_and_relation(edge, default_directed=True)
        proposals.append(
            ai_service.create_proposal(
                conn,
                actor,
                rid,
                {
                    "op": "create_edge" if action == "create" else "remove_edge",
                    "source_node_id": src_node["id"],
                    "target_node_id": dst_node["id"],
                    "is_directed": is_directed,
                    "relation_type": relation_type,
                },
                authorization_id=mcp_ctx["authorization_id"],
                source="mcp",
                request_id=request_id,
            )
        )
    res = {"mode": "proposal_created", "repository_id": rid, "proposals": proposals}
    md = f"# Project Delta Proposals Created (`proposal_created`)\n- Proposals: {len(proposals)}"
    return res, md


# --- Backward-Compatible Legacy Handlers ---
def _tool_get_repository(conn, mcp_ctx: dict, rid: str, _args: dict, _request_id: str):
    return repo_service.get_repo_for_read(conn, rid, mcp_ctx["actor"])


def _tool_get_graph_context(conn, mcp_ctx: dict, rid: str, args: dict, request_id: str):
    structured, md = _tool_query_context(conn, mcp_ctx, rid, args, request_id)
    compat = {
        "repository": structured["repository"],
        "nodes": structured["matched_nodes"],
        "neighbor_briefs": structured["neighbor_briefs"],
        "edges": structured["edges"],
    }
    return compat, md


def _tool_propose_node(conn, mcp_ctx: dict, rid: str, args: dict, request_id: str):
    payload = {k: v for k, v in args.items() if k != "repository_id"}
    payload["op"] = "create_node"
    return ai_service.create_proposal(
        conn,
        mcp_ctx["actor"],
        rid,
        payload,
        authorization_id=mcp_ctx["authorization_id"],
        source="mcp",
        request_id=request_id,
    )


def _tool_propose_node_update(conn, mcp_ctx: dict, rid: str, args: dict, request_id: str):
    payload = {k: v for k, v in args.items() if k != "repository_id"}
    payload["op"] = "update_node"
    return ai_service.create_proposal(
        conn,
        mcp_ctx["actor"],
        rid,
        payload,
        authorization_id=mcp_ctx["authorization_id"],
        source="mcp",
        request_id=request_id,
    )


def _tool_propose_edge(conn, mcp_ctx: dict, rid: str, args: dict, request_id: str):
    action = args.get("action", "create")
    if action not in ("create", "remove"):
        raise AppError(400, "validation_error", "Tham số action phải là 'create' hoặc 'remove'.")
    is_directed = bool(args.get("is_directed", False))
    raw_rel = args.get("relation_type") or args.get("relation") or args.get("label")
    relation_type = graph_service.normalize_relation_type(
        raw_rel if isinstance(raw_rel, str) else None,
        default="depends_on" if is_directed else "related",
    )
    payload = {
        "op": "create_edge" if action == "create" else "remove_edge",
        "source_node_id": args.get("source_node_id") or args.get("node_a_id"),
        "target_node_id": args.get("target_node_id") or args.get("node_b_id"),
        "is_directed": is_directed,
        "relation_type": relation_type,
    }
    return ai_service.create_proposal(
        conn,
        mcp_ctx["actor"],
        rid,
        payload,
        authorization_id=mcp_ctx["authorization_id"],
        source="mcp",
        request_id=request_id,
    )


_TOOL_HANDLERS = {
    "list_repositories": _tool_list_repositories,
    "get_knowledge_map": _tool_get_knowledge_map,
    "query_context": _tool_query_context,
    "search_nodes": _tool_search_nodes,
    "get_node": _tool_get_node,
    "get_neighbors": _tool_get_neighbors,
    "find_path": _tool_find_path,
    "upsert_node": _tool_upsert_node,
    "patch_node_section": _tool_patch_node_section,
    "manage_edges": _tool_manage_edges,
    "batch_merge_graph": _tool_batch_merge_graph,
    "delete_node": _tool_delete_node,
    "list_proposals": _tool_list_proposals,
    "list_revisions": _tool_list_revisions,
    # Project P workflow tools
    "create_or_update_repository": _tool_create_or_update_repository,
    "get_project_digest": _tool_get_project_digest,
    "ingest_project_blueprint": _tool_ingest_project_blueprint,
    "analyze_change_impact": _tool_analyze_change_impact,
    "sync_project_delta": _tool_sync_project_delta,
    # Legacy aliases
    "get_repository": _tool_get_repository,
    "get_graph_context": _tool_get_graph_context,
    "propose_node": _tool_propose_node,
    "propose_node_update": _tool_propose_node_update,
    "propose_edge": _tool_propose_edge,
}


def _check_tool_scope(required_scope: str, granted_scopes: set[str]) -> None:
    if required_scope == "mutation":
        if not ({"proposal:create", "graph:write"} & granted_scopes):
            raise AppError(403, "forbidden", "Thiếu quyền MCP: proposal:create hoặc graph:write.")
        return
    if required_scope not in granted_scopes:
        raise AppError(403, "forbidden", f"Thiếu quyền MCP: {required_scope}.")


def handle_mcp_rpc(conn, mcp_ctx: dict, rpc_body: dict, *, request_id: str = "") -> dict:
    if not isinstance(rpc_body, dict):
        raise AppError(400, "validation_error", "JSON-RPC payload phải là đối tượng.")

    rpc_id = rpc_body.get("id")
    method = rpc_body.get("method")
    params = rpc_body.get("params")
    if params is None:
        params = {}
    if not isinstance(method, str) or not method:
        return {
            "jsonrpc": "2.0",
            "id": rpc_id,
            "error": {"code": -32600, "message": "Invalid Request: missing method"},
        }
    if not isinstance(params, dict):
        return {
            "jsonrpc": "2.0",
            "id": rpc_id,
            "error": {"code": -32602, "message": "Invalid params: expected object"},
        }

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": rpc_id,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "serverInfo": SERVER_INFO,
                "capabilities": {"tools": {}, "prompts": {}},
            },
        }

    if method in ("ping", "notifications/initialized"):
        return {"jsonrpc": "2.0", "id": rpc_id, "result": {}}

    if method == "prompts/list":
        return {
            "jsonrpc": "2.0",
            "id": rpc_id,
            "result": {"prompts": PROMPT_DEFINITIONS},
        }

    if method == "prompts/get":
        prompt_name = params.get("name")
        prompt_args = params.get("arguments") or {}
        if not isinstance(prompt_name, str) or not prompt_name.strip():
            raise AppError(400, "validation_error", "Thiếu tên prompt.")
        if not isinstance(prompt_args, dict):
            raise AppError(400, "validation_error", "Tham số arguments của prompt phải là đối tượng JSON.")
        return {
            "jsonrpc": "2.0",
            "id": rpc_id,
            "result": _render_prompt(prompt_name.strip(), prompt_args),
        }

    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": rpc_id,
            "result": {"tools": _list_tools_for_context(mcp_ctx)},
        }

    if method == "tools/call":
        tool_name = params.get("name")
        arguments = params.get("arguments")
        if arguments is None:
            arguments = {}
        if not isinstance(tool_name, str) or tool_name not in _TOOL_HANDLERS:
            raise AppError(404, "not_found", f"Không tìm thấy MCP tool: {tool_name}")
        if not isinstance(arguments, dict):
            raise AppError(400, "validation_error", "Tham số tool phải là đối tượng JSON.")

        required_scope = _TOOL_SCOPES[tool_name]
        granted_scopes = set(mcp_ctx.get("scopes") or ())
        _check_tool_scope(required_scope, granted_scopes)

        rid = _enforce_repo_scope(mcp_ctx, arguments, allow_none=tool_name in _TOOLS_ALLOWING_NO_REPO)
        handler_out = _TOOL_HANDLERS[tool_name](conn, mcp_ctx, rid, arguments, request_id)
        if isinstance(handler_out, tuple) and len(handler_out) == 2 and isinstance(handler_out[1], str):
            raw_result, compact_text = handler_out
        else:
            raw_result = handler_out
            compact_text = None

        profile = normalize_mcp_profile(mcp_ctx.get("profile"))
        raw_inc = mcp_ctx.get("include_structured_content")
        include_structured = (profile == "full") if raw_inc is None else bool(raw_inc)

        structured: Any = None
        if include_structured or compact_text is None:
            structured = _json_safe(raw_result)
            wire_text = compact_text if compact_text is not None else json.dumps(structured, ensure_ascii=False, default=str)
        else:
            wire_text = compact_text

        audit_rid = rid
        source_for_rid = structured if isinstance(structured, dict) else (raw_result if isinstance(raw_result, dict) else None)
        if audit_rid is None and isinstance(source_for_rid, dict):
            audit_rid = (
                source_for_rid.get("repository_id")
                or (source_for_rid.get("repository") or {}).get("id")
                or (source_for_rid.get("result") or {}).get("repository_id")
            )

        write_audit(
            conn,
            actor_id=mcp_ctx["actor"]["id"],
            action=f"mcp.tool.{tool_name}",
            resource_type="repository",
            resource_id=audit_rid,
            source="mcp",
            result="success",
            request_id=request_id,
            metadata={
                "authorization_id": mcp_ctx["authorization_id"],
                "client_id": mcp_ctx["client_id"],
                "tool": tool_name,
                "approval_mode": mcp_ctx.get("approval_mode", "review"),
                "profile": profile,
            },
        )

        result_payload: dict[str, Any] = {
            "content": [
                {
                    "type": "text",
                    "text": wire_text,
                }
            ],
        }
        if include_structured:
            result_payload["structuredContent"] = structured

        return {
            "jsonrpc": "2.0",
            "id": rpc_id,
            "result": result_payload,
        }

    return {
        "jsonrpc": "2.0",
        "id": rpc_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }
