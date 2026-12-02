"""Import/Export module: versioned JSON export, atomic bulk graph merge, and CSV/XLSX streaming import."""

from __future__ import annotations

import csv
from datetime import datetime, timezone
import io
import json
import re
import zipfile

from knn.core.audit import write_audit
from knn.core.config import settings
from knn.core.errors import AppError
from knn.core.normalization import normalize_text
from knn.infrastructure.cache.redis_cache import cache
from knn.modules.knowledge_graph.service import (
    _effective_node_quota,
    _run_auto_link,
    normalize_node_metadata,
    normalize_relation_type,
    upsert_edge,
)
from knn.modules.mcp_access import service as mcp_access_service
from knn.modules.repositories import service as repo_service
from knn.modules.repositories.service import get_repo_for_read, get_repo_for_write

_VALID_CONFLICT_STRATEGIES = {"fail", "skip", "merge_append", "overwrite"}

# Zip-bomb guard limits for uploaded .xlsx archives.
_XLSX_MAX_ENTRIES = 200
_XLSX_MAX_UNCOMPRESSED_BYTES = 25 * 1024 * 1024

# Flexible Vietnamese & English tabular header aliases mapped to canonical fields.
_TABULAR_HEADER_MAP: dict[str, set[str]] = {
    "ref": {"ref", "id", "mã", "ma"},
    "name": {"name", "tên", "tên thẻ", "tên node", "title", "node"},
    "description": {"description", "mô tả", "nội dung", "desc", "content"},
    "brief": {"brief", "tóm tắt", "summary"},
    "categories": {"categories", "category", "phân loại", "danh mục", "tag", "tags", "category_refs"},
    "other_names": {"other_names", "aliases", "alias", "tên khác", "bí danh"},
    "links": {"neighbors", "links", "edges", "liên kết", "kết nối"},
}


def export_repository_json(conn, actor: dict | None, repo_id: str) -> dict:
    """Export a readable repository to schema_version 1.0 JSON without any secrets."""
    repo = get_repo_for_read(conn, repo_id, actor, lock_share=True)
    rid = repo["id"]

    cat_rows = conn.execute(
        """
        SELECT id::text, name, color
        FROM categories
        WHERE repository_id = %s
        ORDER BY normalized_name, id
        """,
        (rid,),
    ).fetchall()
    cat_ref_map: dict[str, str] = {}
    exported_categories: list[dict] = []
    for idx, row in enumerate(cat_rows, start=1):
        ref = f"cat_{idx}"
        cat_ref_map[row["id"]] = ref
        exported_categories.append(
            {
                "ref": ref,
                "name": row["name"],
                "color": row["color"],
            }
        )

    node_rows = conn.execute(
        """
        SELECT id::text, name, brief, description, COALESCE(metadata, '{}'::jsonb) AS metadata
        FROM nodes
        WHERE repository_id = %s
        ORDER BY normalized_name, id
        """,
        (rid,),
    ).fetchall()
    node_ref_map: dict[str, str] = {}
    for idx, row in enumerate(node_rows, start=1):
        node_ref_map[row["id"]] = f"node_{idx}"

    aliases_by_node: dict[str, list[str]] = {}
    for row in conn.execute(
        """
        SELECT a.node_id::text, a.alias
        FROM node_aliases a
        JOIN nodes n ON n.id = a.node_id
        WHERE n.repository_id = %s
        ORDER BY a.node_id, a.normalized_alias, a.id
        """,
        (rid,),
    ).fetchall():
        aliases_by_node.setdefault(row["node_id"], []).append(row["alias"])

    sections_by_node: dict[str, list[dict]] = {}
    for row in conn.execute(
        """
        SELECT s.node_id::text, s.title, s.content
        FROM node_sections s
        JOIN nodes n ON n.id = s.node_id
        WHERE n.repository_id = %s
        ORDER BY s.node_id, s.position
        """,
        (rid,),
    ).fetchall():
        sections_by_node.setdefault(row["node_id"], []).append(
            {
                "title": row["title"] or "",
                "content": row["content"] or "",
            }
        )

    cat_refs_by_node: dict[str, list[str]] = {}
    for row in conn.execute(
        """
        SELECT nc.node_id::text, nc.category_id::text
        FROM node_categories nc
        JOIN categories c ON c.id = nc.category_id
        WHERE nc.repository_id = %s
        ORDER BY nc.node_id, nc.is_primary DESC, c.normalized_name, c.id
        """,
        (rid,),
    ).fetchall():
        cref = cat_ref_map.get(row["category_id"])
        if cref:
            cat_refs_by_node.setdefault(row["node_id"], []).append(cref)

    exported_nodes: list[dict] = []
    for row in node_rows:
        nid = row["id"]
        exported_nodes.append(
            {
                "ref": node_ref_map[nid],
                "name": row["name"],
                "other_names": aliases_by_node.get(nid, []),
                "category_refs": cat_refs_by_node.get(nid, []),
                "brief": row["brief"] or "",
                "description": row["description"] or "",
                "metadata": row.get("metadata") or {},
                "sections": sections_by_node.get(nid, []),
            }
        )

    exported_edges: list[dict] = []
    for row in conn.execute(
        """
        SELECT node_a_id::text, node_b_id::text, source, is_directed, relation_type
        FROM edges
        WHERE repository_id = %s
        ORDER BY node_a_id, node_b_id, is_directed, relation_type
        """,
        (rid,),
    ).fetchall():
        ref_a = node_ref_map.get(row["node_a_id"])
        ref_b = node_ref_map.get(row["node_b_id"])
        if ref_a and ref_b and ref_a != ref_b:
            exported_edges.append(
                {
                    "from": ref_a,
                    "to": ref_b,
                    "source": row["source"],
                    "is_directed": bool(row["is_directed"]),
                    "relation_type": row["relation_type"],
                }
            )

    home_node_ref = node_ref_map.get(repo["home_node_id"]) if repo.get("home_node_id") else None
    return {
        "schema_version": "1.0",
        "repository": {
            "name": repo["name"],
            "description": repo["description"] or "",
            "visibility": repo["visibility"],
            "home_node_ref": home_node_ref,
        },
        "categories": exported_categories,
        "nodes": exported_nodes,
        "edges": exported_edges,
    }


def _clean_str(value: object, *, field_name: str, required: bool, max_len: int, errors: list[str]) -> str | None:
    if not isinstance(value, str) or "\0" in value:
        errors.append(f"{field_name} phải là văn bản hợp lệ.")
        return None
    cleaned = value.strip() if required else value
    if required and not cleaned:
        errors.append(f"{field_name} không được để trống.")
        return None
    if len(cleaned) > max_len:
        errors.append(f"{field_name} vượt quá {max_len} ký tự.")
        return None
    return cleaned


def _empty_dry_run(conflict_strategy: str, errors: list[str], warnings: list[str] | None = None) -> dict:
    return {
        "dry_run": True,
        "valid": False,
        "conflict_strategy": conflict_strategy,
        "node_count": 0,
        "edge_count": 0,
        "category_count": 0,
        "to_create": 0,
        "to_merge": 0,
        "to_skip": 0,
        "new_edges": 0,
        "cross_links": 0,
        "errors": errors,
        "warnings": warnings or [],
    }


def merge_graph_batch(
    conn,
    actor: dict,
    repo_id: str,
    payload: dict,
    *,
    conflict_strategy: str = "merge_append",
    auto_link: bool = False,
    dry_run: bool = False,
    request_id: str = "",
) -> dict:
    """Validate and atomically merge/import a schema_version 1.0 payload into an existing repository."""
    if conflict_strategy not in _VALID_CONFLICT_STRATEGIES:
        raise AppError(
            400,
            "validation_error",
            "Chiến lược xung đột phải là fail, skip, merge_append hoặc overwrite.",
        )

    repo = get_repo_for_write(conn, repo_id, actor)
    rid = repo["id"]

    errors: list[str] = []
    warnings: list[str] = []
    quota_exceeded = False

    if not isinstance(payload, dict):
        errors.append("Dữ liệu import phải là đối tượng JSON.")
        if dry_run:
            return _empty_dry_run(conflict_strategy, errors, warnings)
        raise AppError(400, "validation_error", errors[0])

    if payload.get("schema_version") != "1.0":
        errors.append("schema_version phải là '1.0'.")

    raw_repo = payload.get("repository", {})
    if raw_repo is None:
        raw_repo = {}
    elif not isinstance(raw_repo, dict):
        errors.append("Trường repository phải là đối tượng JSON.")
        raw_repo = {}

    raw_categories = payload.get("categories", [])
    if raw_categories is None:
        raw_categories = []
    elif not isinstance(raw_categories, list):
        errors.append("Trường categories phải là danh sách.")
        raw_categories = []

    raw_nodes = payload.get("nodes")
    if not isinstance(raw_nodes, list):
        errors.append("Trường nodes phải là danh sách.")
        raw_nodes = []

    raw_edges = payload.get("edges", [])
    if raw_edges is None:
        raw_edges = []
    elif not isinstance(raw_edges, list):
        errors.append("Trường edges phải là danh sách.")
        raw_edges = []

    existing_rows = conn.execute(
        """
        SELECT id::text, name, normalized_name, coalesce(brief, '') AS brief, description,
               COALESCE(metadata, '{}'::jsonb) AS metadata
        FROM nodes
        WHERE repository_id = %s
        """,
        (rid,),
    ).fetchall()
    existing_by_norm: dict[str, dict] = {row["normalized_name"]: dict(row) for row in existing_rows}
    existing_count = len(existing_by_norm)

    # Parse categories
    cat_by_ref: dict[str, dict] = {}
    cat_by_norm: dict[str, dict] = {}
    parsed_categories: list[dict] = []
    for idx, item in enumerate(raw_categories):
        if not isinstance(item, dict):
            errors.append(f"categories[{idx}] phải là đối tượng JSON.")
            continue
        name = _clean_str(item.get("name"), field_name=f"categories[{idx}].name", required=True, max_len=80, errors=errors)
        raw_ref = item.get("ref")
        if raw_ref is None:
            ref = f"cat_{idx + 1}"
        else:
            ref = _clean_str(raw_ref, field_name=f"categories[{idx}].ref", required=True, max_len=120, errors=errors)
        raw_color = item.get("color")
        color: str | None = None
        if raw_color is not None and raw_color != "":
            color = _clean_str(raw_color, field_name=f"categories[{idx}].color", required=False, max_len=32, errors=errors)
            if color is not None:
                color = color.strip() or None
        if name is None or ref is None:
            continue
        if ref in cat_by_ref:
            errors.append(f"Trùng ref phân loại '{ref}'.")
            continue
        norm = normalize_text(name)
        if norm in cat_by_norm:
            warnings.append(f"Phân loại '{name}' bị trùng tên trong payload, sẽ dùng lại định nghĩa trước đó.")
            cat_by_ref[ref] = cat_by_norm[norm]
        else:
            entry = {"ref": ref, "name": name, "normalized_name": norm, "color": color}
            cat_by_ref[ref] = entry
            cat_by_norm[norm] = entry
            parsed_categories.append(entry)

    # Parse nodes and classify create / merge / skip actions
    payload_norm_names: set[str] = set()
    payload_norm_to_ref: dict[str, str] = {}
    node_refs: dict[str, dict] = {}
    parsed_nodes: list[dict] = []
    to_create = 0
    to_merge = 0
    to_skip = 0

    for idx, item in enumerate(raw_nodes):
        if not isinstance(item, dict):
            errors.append(f"nodes[{idx}] phải là đối tượng JSON.")
            continue
        name = _clean_str(item.get("name"), field_name=f"nodes[{idx}].name", required=True, max_len=160, errors=errors)
        raw_ref = item.get("ref")
        if raw_ref is None:
            ref = f"node_{idx + 1}"
        else:
            ref = _clean_str(raw_ref, field_name=f"nodes[{idx}].ref", required=True, max_len=120, errors=errors)

        action = "create"
        existing_node: dict | None = None
        if name is not None:
            norm = normalize_text(name)
            if norm in payload_norm_names:
                errors.append(f"Node '{name}' bị trùng tên trong dữ liệu import.")
            else:
                payload_norm_names.add(norm)
                if norm in existing_by_norm:
                    existing_node = existing_by_norm[norm]
                    if conflict_strategy == "fail":
                        errors.append(f"Node '{name}' đã tồn tại trong kho.")
                    elif conflict_strategy == "skip":
                        action = "skip"
                        to_skip += 1
                    else:
                        action = conflict_strategy
                        to_merge += 1
                else:
                    to_create += 1
        else:
            norm = ""

        if ref is not None and ref in node_refs:
            errors.append(f"Trùng ref Node '{ref}'.")

        raw_aliases = item.get("other_names")
        if raw_aliases is None:
            raw_aliases = item.get("aliases", [])
        aliases: list[tuple[str, str]] = []
        if not isinstance(raw_aliases, list):
            errors.append(f"nodes[{idx}].other_names phải là danh sách.")
        else:
            seen_alias_norms: set[str] = set()
            for a_idx, a_val in enumerate(raw_aliases):
                cleaned_alias = _clean_str(
                    a_val,
                    field_name=f"nodes[{idx}].other_names[{a_idx}]",
                    required=False,
                    max_len=120,
                    errors=errors,
                )
                if cleaned_alias is not None:
                    label = cleaned_alias.strip()
                    if label:
                        anorm = normalize_text(label)
                        if anorm not in seen_alias_norms:
                            seen_alias_norms.add(anorm)
                            aliases.append((label, anorm))

        raw_cat_refs = item.get("category_refs")
        cat_norms: list[str] = []
        seen_cnorms: set[str] = set()
        if raw_cat_refs is not None:
            if not isinstance(raw_cat_refs, list):
                errors.append(f"nodes[{idx}].category_refs phải là danh sách.")
            else:
                for c_idx, cref in enumerate(raw_cat_refs):
                    if not isinstance(cref, str) or cref not in cat_by_ref:
                        errors.append(f"nodes[{idx}].category_refs[{c_idx}] tham chiếu phân loại không tồn tại: {cref!r}.")
                        continue
                    cnorm = cat_by_ref[cref]["normalized_name"]
                    if cnorm not in seen_cnorms:
                        seen_cnorms.add(cnorm)
                        cat_norms.append(cnorm)
        elif isinstance(item.get("categories"), list):
            for c_idx, cname_raw in enumerate(item["categories"]):
                cname = _clean_str(
                    cname_raw,
                    field_name=f"nodes[{idx}].categories[{c_idx}]",
                    required=False,
                    max_len=80,
                    errors=errors,
                )
                if cname is not None and cname.strip():
                    label = cname.strip()
                    cnorm = normalize_text(label)
                    if cnorm not in cat_by_norm:
                        auto_ref = f"cat_{len(parsed_categories) + 1}"
                        entry = {"ref": auto_ref, "name": label, "normalized_name": cnorm, "color": None}
                        cat_by_ref[auto_ref] = entry
                        cat_by_norm[cnorm] = entry
                        parsed_categories.append(entry)
                    if cnorm not in seen_cnorms:
                        seen_cnorms.add(cnorm)
                        cat_norms.append(cnorm)

        raw_brief = item.get("brief", "")
        brief = ""
        if raw_brief is not None:
            cleaned_brief = _clean_str(raw_brief, field_name=f"nodes[{idx}].brief", required=False, max_len=600, errors=errors)
            if cleaned_brief is not None:
                brief = cleaned_brief.strip()

        raw_desc = item.get("description", "")
        description = ""
        if raw_desc is not None:
            cleaned_desc = _clean_str(
                raw_desc,
                field_name=f"nodes[{idx}].description",
                required=False,
                max_len=50000,
                errors=errors,
            )
            if cleaned_desc is not None:
                description = cleaned_desc

        raw_sections = item.get("sections", [])
        sections: list[tuple[str | None, str]] = []
        if raw_sections is None:
            raw_sections = []
        if not isinstance(raw_sections, list):
            errors.append(f"nodes[{idx}].sections phải là danh sách.")
        else:
            for s_idx, sec in enumerate(raw_sections):
                if not isinstance(sec, dict):
                    errors.append(f"nodes[{idx}].sections[{s_idx}] phải là đối tượng JSON.")
                    continue
                s_title = _clean_str(
                    sec.get("title", "") if sec.get("title") is not None else "",
                    field_name=f"nodes[{idx}].sections[{s_idx}].title",
                    required=False,
                    max_len=160,
                    errors=errors,
                )
                s_content = _clean_str(
                    sec.get("content", "") if sec.get("content") is not None else "",
                    field_name=f"nodes[{idx}].sections[{s_idx}].content",
                    required=False,
                    max_len=20000,
                    errors=errors,
                )
                if s_title is not None and s_content is not None:
                    title_clean = s_title.strip()
                    if title_clean or s_content.strip():
                        sections.append((title_clean or None, s_content))

        node_metadata: dict = {}
        if "metadata" in item and item.get("metadata") is not None:
            try:
                node_metadata = normalize_node_metadata(item.get("metadata"))
            except AppError as exc:
                errors.append(f"nodes[{idx}].metadata: {exc.message}")

        if name is not None and ref is not None and ref not in node_refs:
            entry = {
                "ref": ref,
                "name": name,
                "normalized_name": norm,
                "brief": brief,
                "description": description,
                "metadata": node_metadata,
                "aliases": aliases,
                "category_norms": cat_norms,
                "sections": sections,
                "action": action,
                "existing_node": existing_node,
            }
            node_refs[ref] = entry
            if norm:
                payload_norm_to_ref.setdefault(norm, ref)
            parsed_nodes.append(entry)

    # Quota check counts only net-new nodes; merged/overwritten/skipped nodes do not consume quota.
    node_quota = _effective_node_quota()
    if node_quota > 0 and existing_count + to_create > node_quota:
        quota_exceeded = True
        errors.append(
            f"Tổng số Node sau khi import ({existing_count + to_create}) "
            f"vượt quá hạn mức {node_quota} Node mỗi kho."
        )

    def _resolve_edge_endpoint(raw_val: str) -> tuple[str, str, bool] | None:
        """Resolve an edge endpoint to (kind, target_key, is_external_existing)."""
        cleaned = raw_val.strip()
        if cleaned in node_refs:
            node_entry = node_refs[cleaned]
            if node_entry["existing_node"] is not None:
                return ("uuid", node_entry["existing_node"]["id"], False)
            return ("ref", cleaned, False)
        norm_val = normalize_text(cleaned)
        if norm_val in payload_norm_to_ref:
            mapped_ref = payload_norm_to_ref[norm_val]
            node_entry = node_refs[mapped_ref]
            if node_entry["existing_node"] is not None:
                return ("uuid", node_entry["existing_node"]["id"], False)
            return ("ref", mapped_ref, False)
        if norm_val in existing_by_norm:
            return ("uuid", existing_by_norm[norm_val]["id"], True)
        return None

    # Parse edges (supports internal refs, payload names, cross-batch existing node names, direction & relation_type).
    parsed_edges: list[tuple[tuple[str, str], tuple[str, str], bool, str]] = []
    seen_edges: set[tuple[tuple[str, str], tuple[str, str], bool, str]] = set()
    cross_links = 0
    existing_uuid_edges: list[tuple[str, str, bool, str]] = []

    for idx, item in enumerate(raw_edges):
        if not isinstance(item, dict):
            errors.append(f"edges[{idx}] phải là đối tượng JSON.")
            continue
        src = (
            item.get("from")
            if item.get("from") is not None
            else (
                item.get("from_name")
                if item.get("from_name") is not None
                else (item.get("source_ref") if item.get("source_ref") is not None else item.get("source"))
            )
        )
        dst = (
            item.get("to")
            if item.get("to") is not None
            else (
                item.get("to_name")
                if item.get("to_name") is not None
                else (item.get("target_ref") if item.get("target_ref") is not None else item.get("target"))
            )
        )
        if not isinstance(src, str) or not src.strip() or not isinstance(dst, str) or not dst.strip():
            errors.append(f"edges[{idx}] phải có 'from' và 'to' hợp lệ.")
            continue
        res_a = _resolve_edge_endpoint(src)
        res_b = _resolve_edge_endpoint(dst)
        if res_a is None or res_b is None:
            errors.append(f"edges[{idx}] tham chiếu Node không tồn tại ({src!r} -> {dst!r}).")
            continue
        key_a = (res_a[0], res_a[1])
        key_b = (res_b[0], res_b[1])
        if key_a == key_b:
            errors.append(f"edges[{idx}] không được tự nối chính mình ({src!r}).")
            continue
        is_directed = bool(item.get("is_directed", False))
        try:
            rel_type = normalize_relation_type(item.get("relation_type"), default="related")
        except AppError as exc:
            errors.append(f"edges[{idx}].relation_type: {exc.message}")
            continue

        if is_directed:
            dedup_key = (key_a, key_b, True, rel_type.lower())
        else:
            ord_a, ord_b = (key_a, key_b) if key_a < key_b else (key_b, key_a)
            dedup_key = (ord_a, ord_b, False, rel_type.lower())

        if dedup_key in seen_edges:
            arrow = "->" if is_directed else "<->"
            warnings.append(f"edges[{idx}] trùng cạnh ({src} {arrow} {dst} [{rel_type}]), sẽ bỏ qua bản sao.")
            continue
        seen_edges.add(dedup_key)
        parsed_edges.append((key_a, key_b, is_directed, rel_type))
        if res_a[2] or res_b[2]:
            cross_links += 1
        if key_a[0] == "uuid" and key_b[0] == "uuid":
            existing_uuid_edges.append((key_a[1], key_b[1], is_directed, rel_type))

    home_node_ref = raw_repo.get("home_node_ref")
    if home_node_ref is not None and home_node_ref != "":
        if not isinstance(home_node_ref, str) or home_node_ref not in node_refs:
            warnings.append(f"home_node_ref '{home_node_ref}' không khớp với Node nào trong payload.")
            home_node_ref = None
    else:
        home_node_ref = None

    if dry_run:
        existing_edge_hits = 0
        if existing_uuid_edges:
            u_a = [p[0] for p in existing_uuid_edges]
            u_b = [p[1] for p in existing_uuid_edges]
            u_dir = [p[2] for p in existing_uuid_edges]
            u_rel = [p[3] for p in existing_uuid_edges]
            hit_row = conn.execute(
                """
                SELECT count(*) AS n
                FROM unnest(%s::uuid[], %s::uuid[], %s::boolean[], %s::text[]) AS u(a, b, is_dir, rel)
                WHERE EXISTS (
                    SELECT 1 FROM edges e
                    WHERE e.repository_id = %s
                      AND e.is_directed = u.is_dir
                      AND lower(btrim(e.relation_type)) = lower(btrim(u.rel))
                      AND (
                          (u.is_dir AND e.node_a_id = u.a AND e.node_b_id = u.b)
                          OR
                          (NOT u.is_dir
                           AND least(e.node_a_id, e.node_b_id) = least(u.a, u.b)
                           AND greatest(e.node_a_id, e.node_b_id) = greatest(u.a, u.b))
                      )
                )
                """,
                (u_a, u_b, u_dir, u_rel, rid),
            ).fetchone()
            existing_edge_hits = hit_row["n"] if hit_row else 0
        return {
            "dry_run": True,
            "valid": len(errors) == 0,
            "conflict_strategy": conflict_strategy,
            "node_count": len(parsed_nodes),
            "edge_count": len(parsed_edges),
            "category_count": len(parsed_categories),
            "to_create": to_create,
            "to_merge": to_merge,
            "to_skip": to_skip,
            "new_edges": max(0, len(parsed_edges) - existing_edge_hits),
            "cross_links": cross_links,
            "errors": errors,
            "warnings": warnings,
        }

    if errors:
        if quota_exceeded:
            raise AppError(409, "conflict", errors[0])
        raise AppError(400, "validation_error", "; ".join(errors[:5]))

    # Atomic set-based bulk writes inside the caller's transaction.
    imported_categories = 0
    cat_norm_to_id: dict[str, str] = {}
    if parsed_categories:
        cat_names = [c["name"] for c in parsed_categories]
        cat_norms = [c["normalized_name"] for c in parsed_categories]
        cat_colors = [c["color"] for c in parsed_categories]
        inserted_cats = conn.execute(
            """
            INSERT INTO categories (repository_id, name, normalized_name, color)
            SELECT %s, u.name, u.norm, u.color
            FROM unnest(%s::text[], %s::text[], %s::text[]) AS u(name, norm, color)
            ON CONFLICT (repository_id, normalized_name) DO NOTHING
            RETURNING id::text, normalized_name
            """,
            (rid, cat_names, cat_norms, cat_colors),
        ).fetchall()
        imported_categories = len(inserted_cats)
        all_cats = conn.execute(
            "SELECT id::text, normalized_name FROM categories WHERE repository_id = %s AND normalized_name = ANY(%s::text[])",
            (rid, cat_norms),
        ).fetchall()
        cat_norm_to_id = {r["normalized_name"]: r["id"] for r in all_cats}

    ref_to_node_id: dict[str, str] = {}
    nodes_to_create = [n for n in parsed_nodes if n["action"] == "create"]
    nodes_to_merge = [n for n in parsed_nodes if n["action"] == "merge_append"]
    nodes_to_overwrite = [n for n in parsed_nodes if n["action"] == "overwrite"]
    nodes_to_skip = [n for n in parsed_nodes if n["action"] == "skip"]

    # Track (node_id, final_description) for optional auto-link pass.
    auto_link_targets: list[tuple[str, str]] = []

    # 1) Bulk-create net-new nodes and their child rows.
    if nodes_to_create:
        created_rows = conn.execute(
            """
            INSERT INTO nodes (
                repository_id, name, normalized_name, brief, description, metadata, created_by, updated_by
            )
            SELECT %s, u.name, u.norm, u.brief, u.description, u.metadata, %s, %s
            FROM unnest(%s::text[], %s::text[], %s::text[], %s::text[], %s::jsonb[])
                 AS u(name, norm, brief, description, metadata)
            RETURNING id::text, normalized_name
            """,
            (
                rid,
                actor["id"],
                actor["id"],
                [n["name"] for n in nodes_to_create],
                [n["normalized_name"] for n in nodes_to_create],
                [n["brief"] or None for n in nodes_to_create],
                [n["description"] for n in nodes_to_create],
                [json.dumps(n.get("metadata") or {}, ensure_ascii=False) for n in nodes_to_create],
            ),
        ).fetchall()
        created_by_norm = {r["normalized_name"]: r["id"] for r in created_rows}

        alias_nids: list[str] = []
        alias_vals: list[str] = []
        alias_norms: list[str] = []
        sec_nids: list[str] = []
        sec_pos: list[int] = []
        sec_titles: list[str | None] = []
        sec_contents: list[str] = []
        nc_nids: list[str] = []
        nc_cids: list[str] = []
        nc_prim: list[bool] = []

        for node in nodes_to_create:
            nid = created_by_norm[node["normalized_name"]]
            ref_to_node_id[node["ref"]] = nid
            if node["description"].strip():
                auto_link_targets.append((nid, node["description"]))
            for alias, norm_alias in node["aliases"]:
                alias_nids.append(nid)
                alias_vals.append(alias)
                alias_norms.append(norm_alias)
            for pos, (s_title, s_content) in enumerate(node["sections"]):
                sec_nids.append(nid)
                sec_pos.append(pos)
                sec_titles.append(s_title)
                sec_contents.append(s_content)
            for c_idx, cnorm in enumerate(node["category_norms"]):
                nc_nids.append(nid)
                nc_cids.append(cat_norm_to_id[cnorm])
                nc_prim.append(c_idx == 0)

        if alias_nids:
            conn.execute(
                """
                INSERT INTO node_aliases (node_id, alias, normalized_alias)
                SELECT u.nid, u.alias, u.norm
                FROM unnest(%s::uuid[], %s::text[], %s::text[]) AS u(nid, alias, norm)
                """,
                (alias_nids, alias_vals, alias_norms),
            )
        if sec_nids:
            conn.execute(
                """
                INSERT INTO node_sections (node_id, position, title, content)
                SELECT u.nid, u.pos, u.title, u.content
                FROM unnest(%s::uuid[], %s::int[], %s::text[], %s::text[]) AS u(nid, pos, title, content)
                """,
                (sec_nids, sec_pos, sec_titles, sec_contents),
            )
        if nc_nids:
            conn.execute(
                """
                INSERT INTO node_categories (repository_id, node_id, category_id, is_primary)
                SELECT %s, u.nid, u.cid, u.is_primary
                FROM unnest(%s::uuid[], %s::uuid[], %s::boolean[]) AS u(nid, cid, is_primary)
                ON CONFLICT DO NOTHING
                """,
                (rid, nc_nids, nc_cids, nc_prim),
            )

    # 2) Map skipped nodes to existing UUIDs so edges still connect.
    for node in nodes_to_skip:
        ref_to_node_id[node["ref"]] = node["existing_node"]["id"]

    # 3) Merge-append existing nodes: union aliases & categories, append sections, preserve existing text.
    if nodes_to_merge:
        merge_ids = [n["existing_node"]["id"] for n in nodes_to_merge]
        existing_aliases_by_node: dict[str, set[str]] = {}
        for row in conn.execute(
            "SELECT node_id::text, normalized_alias FROM node_aliases WHERE node_id = ANY(%s::uuid[])",
            (merge_ids,),
        ).fetchall():
            existing_aliases_by_node.setdefault(row["node_id"], set()).add(row["normalized_alias"])

        existing_cats_by_node: dict[str, set[str]] = {}
        for row in conn.execute(
            "SELECT node_id::text, category_id::text FROM node_categories WHERE repository_id = %s AND node_id = ANY(%s::uuid[])",
            (rid, merge_ids),
        ).fetchall():
            existing_cats_by_node.setdefault(row["node_id"], set()).add(row["category_id"])

        max_pos_by_node: dict[str, int] = {}
        for row in conn.execute(
            "SELECT node_id::text, max(position) AS max_pos FROM node_sections WHERE node_id = ANY(%s::uuid[]) GROUP BY node_id",
            (merge_ids,),
        ).fetchall():
            max_pos_by_node[row["node_id"]] = int(row["max_pos"])

        alias_nids = []
        alias_vals = []
        alias_norms = []
        sec_nids = []
        sec_pos = []
        sec_titles = []
        sec_contents = []
        nc_nids = []
        nc_cids = []
        nc_prim = []

        for node in nodes_to_merge:
            ex = node["existing_node"]
            nid = ex["id"]
            ref_to_node_id[node["ref"]] = nid

            ex_brief = ex["brief"] or ""
            ex_desc = ex["description"] or ""
            inc_brief = node["brief"] or ""
            inc_desc = node["description"] or ""

            final_brief = ex_brief if ex_brief.strip() else inc_brief
            final_desc = ex_desc
            appended_sections = list(node["sections"])
            if not ex_desc.strip():
                final_desc = inc_desc
            elif inc_desc.strip() and normalize_text(inc_desc) != normalize_text(ex_desc):
                # Preserve distinct incoming description as an appended section so no data is lost.
                appended_sections.insert(0, ("Nội dung bổ sung", inc_desc))

            merged_meta = _merge_node_metadata(ex.get("metadata"), node.get("metadata"))
            conn.execute(
                """
                UPDATE nodes
                SET brief = %s, description = %s, metadata = %s::jsonb,
                    version = version + 1, updated_at = now(), updated_by = %s
                WHERE repository_id = %s AND id = %s
                """,
                (
                    final_brief or None,
                    final_desc,
                    json.dumps(merged_meta, ensure_ascii=False),
                    actor["id"],
                    rid,
                    nid,
                ),
            )
            if final_desc.strip():
                auto_link_targets.append((nid, final_desc))

            seen_a = existing_aliases_by_node.setdefault(nid, set())
            for alias, norm_alias in node["aliases"]:
                if norm_alias not in seen_a:
                    seen_a.add(norm_alias)
                    alias_nids.append(nid)
                    alias_vals.append(alias)
                    alias_norms.append(norm_alias)

            next_pos = max_pos_by_node.get(nid, -1) + 1
            for s_title, s_content in appended_sections:
                sec_nids.append(nid)
                sec_pos.append(next_pos)
                sec_titles.append(s_title)
                sec_contents.append(s_content)
                next_pos += 1

            seen_c = existing_cats_by_node.setdefault(nid, set())
            had_cats = len(seen_c) > 0
            for c_idx, cnorm in enumerate(node["category_norms"]):
                cid = cat_norm_to_id[cnorm]
                if cid not in seen_c:
                    seen_c.add(cid)
                    nc_nids.append(nid)
                    nc_cids.append(cid)
                    nc_prim.append((not had_cats) and c_idx == 0)

        if alias_nids:
            conn.execute(
                """
                INSERT INTO node_aliases (node_id, alias, normalized_alias)
                SELECT u.nid, u.alias, u.norm
                FROM unnest(%s::uuid[], %s::text[], %s::text[]) AS u(nid, alias, norm)
                """,
                (alias_nids, alias_vals, alias_norms),
            )
        if sec_nids:
            conn.execute(
                """
                INSERT INTO node_sections (node_id, position, title, content)
                SELECT u.nid, u.pos, u.title, u.content
                FROM unnest(%s::uuid[], %s::int[], %s::text[], %s::text[]) AS u(nid, pos, title, content)
                """,
                (sec_nids, sec_pos, sec_titles, sec_contents),
            )
        if nc_nids:
            conn.execute(
                """
                INSERT INTO node_categories (repository_id, node_id, category_id, is_primary)
                SELECT %s, u.nid, u.cid, u.is_primary
                FROM unnest(%s::uuid[], %s::uuid[], %s::boolean[]) AS u(nid, cid, is_primary)
                ON CONFLICT DO NOTHING
                """,
                (rid, nc_nids, nc_cids, nc_prim),
            )

    # 4) Overwrite existing nodes while preserving UUID and existing edges.
    if nodes_to_overwrite:
        overwrite_ids = [n["existing_node"]["id"] for n in nodes_to_overwrite]
        conn.execute("DELETE FROM node_aliases WHERE node_id = ANY(%s::uuid[])", (overwrite_ids,))
        conn.execute("DELETE FROM node_sections WHERE node_id = ANY(%s::uuid[])", (overwrite_ids,))
        conn.execute(
            "DELETE FROM node_categories WHERE repository_id = %s AND node_id = ANY(%s::uuid[])",
            (rid, overwrite_ids),
        )

        alias_nids = []
        alias_vals = []
        alias_norms = []
        sec_nids = []
        sec_pos = []
        sec_titles = []
        sec_contents = []
        nc_nids = []
        nc_cids = []
        nc_prim = []

        for node in nodes_to_overwrite:
            nid = node["existing_node"]["id"]
            ref_to_node_id[node["ref"]] = nid
            conn.execute(
                """
                UPDATE nodes
                SET name = %s, brief = %s, description = %s, metadata = %s::jsonb,
                    version = version + 1, updated_at = now(), updated_by = %s
                WHERE repository_id = %s AND id = %s
                """,
                (
                    node["name"],
                    node["brief"] or None,
                    node["description"],
                    json.dumps(node.get("metadata") or {}, ensure_ascii=False),
                    actor["id"],
                    rid,
                    nid,
                ),
            )
            if node["description"].strip():
                auto_link_targets.append((nid, node["description"]))
            for alias, norm_alias in node["aliases"]:
                alias_nids.append(nid)
                alias_vals.append(alias)
                alias_norms.append(norm_alias)
            for pos, (s_title, s_content) in enumerate(node["sections"]):
                sec_nids.append(nid)
                sec_pos.append(pos)
                sec_titles.append(s_title)
                sec_contents.append(s_content)
            for c_idx, cnorm in enumerate(node["category_norms"]):
                nc_nids.append(nid)
                nc_cids.append(cat_norm_to_id[cnorm])
                nc_prim.append(c_idx == 0)

        if alias_nids:
            conn.execute(
                """
                INSERT INTO node_aliases (node_id, alias, normalized_alias)
                SELECT u.nid, u.alias, u.norm
                FROM unnest(%s::uuid[], %s::text[], %s::text[]) AS u(nid, alias, norm)
                """,
                (alias_nids, alias_vals, alias_norms),
            )
        if sec_nids:
            conn.execute(
                """
                INSERT INTO node_sections (node_id, position, title, content)
                SELECT u.nid, u.pos, u.title, u.content
                FROM unnest(%s::uuid[], %s::int[], %s::text[], %s::text[]) AS u(nid, pos, title, content)
                """,
                (sec_nids, sec_pos, sec_titles, sec_contents),
            )
        if nc_nids:
            conn.execute(
                """
                INSERT INTO node_categories (repository_id, node_id, category_id, is_primary)
                SELECT %s, u.nid, u.cid, u.is_primary
                FROM unnest(%s::uuid[], %s::uuid[], %s::boolean[]) AS u(nid, cid, is_primary)
                ON CONFLICT DO NOTHING
                """,
                (rid, nc_nids, nc_cids, nc_prim),
            )

    # 5) Insert edges (including cross-batch edges) via upsert_edge.
    imported_edges = 0
    if parsed_edges:
        for (kind_a, val_a), (kind_b, val_b), is_directed, rel_type in parsed_edges:
            nid_a = val_a if kind_a == "uuid" else ref_to_node_id[val_a]
            nid_b = val_b if kind_b == "uuid" else ref_to_node_id[val_b]
            if nid_a != nid_b:
                inserted = upsert_edge(
                    conn,
                    rid,
                    nid_a,
                    nid_b,
                    source="import",
                    is_directed=is_directed,
                    relation_type=rel_type,
                )
                if inserted is not None:
                    imported_edges += 1

    # 6) Optional auto-link pass for newly created/merged/overwritten nodes.
    auto_linked_edges = 0
    if auto_link and auto_link_targets:
        for nid, desc in auto_link_targets:
            added, _ambiguous = _run_auto_link(conn, rid, nid, actor["id"], desc)
            auto_linked_edges += len(added)

    new_home_id = repo.get("home_node_id")
    if new_home_id is None and parsed_nodes:
        if home_node_ref and home_node_ref in ref_to_node_id:
            new_home_id = ref_to_node_id[home_node_ref]
        else:
            new_home_id = ref_to_node_id[parsed_nodes[0]["ref"]]

    conn.execute(
        """
        UPDATE repositories
        SET home_node_id = %s, version = version + 1, updated_at = now()
        WHERE id = %s
        """,
        (new_home_id, rid),
    )

    job = conn.execute(
        """
        INSERT INTO import_jobs (user_id, repository_id, status, error_summary)
        VALUES (%s, %s, 'completed', NULL)
        RETURNING id::text
        """,
        (actor["id"], rid),
    ).fetchone()
    job_id = job["id"]

    created_count = len(nodes_to_create)
    merged_count = len(nodes_to_merge) + len(nodes_to_overwrite)
    skipped_count = len(nodes_to_skip)

    cache.invalidate_repo(rid)
    write_audit(
        conn,
        actor_id=actor["id"],
        action="repository.import",
        resource_type="repository",
        resource_id=rid,
        source="web",
        result="success",
        request_id=request_id,
        metadata={
            "job_id": job_id,
            "conflict_strategy": conflict_strategy,
            "imported_nodes": created_count + merged_count,
            "created_nodes": created_count,
            "merged_nodes": merged_count,
            "skipped_nodes": skipped_count,
            "imported_edges": imported_edges + auto_linked_edges,
            "cross_links": cross_links,
            "auto_linked_edges": auto_linked_edges,
            "imported_categories": imported_categories,
        },
    )

    return {
        "imported_nodes": created_count + merged_count,
        "imported_edges": imported_edges + auto_linked_edges,
        "imported_categories": imported_categories,
        "created_nodes": created_count,
        "merged_nodes": merged_count,
        "skipped_nodes": skipped_count,
        "cross_links": cross_links,
        "auto_linked_edges": auto_linked_edges,
        "conflict_strategy": conflict_strategy,
        "job_id": job_id,
    }


def import_repository_json(
    conn,
    actor: dict,
    repo_id: str,
    payload: dict,
    *,
    conflict_strategy: str = "fail",
    auto_link: bool = False,
    dry_run: bool = False,
    request_id: str = "",
) -> dict:
    """Validate and atomically import a schema_version 1.0 JSON payload into an existing repository."""
    return merge_graph_batch(
        conn,
        actor,
        repo_id,
        payload,
        conflict_strategy=conflict_strategy,
        auto_link=auto_link,
        dry_run=dry_run,
        request_id=request_id,
    )


def _detect_csv_delimiter(cleaned_csv: str) -> str:
    """Auto-detect delimiter among comma, semicolon, and tab."""
    sample = cleaned_csv[:4096]
    first_line = next((line for line in sample.splitlines() if line.strip()), "")
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
        if dialect.delimiter in {",", ";", "\t"}:
            return dialect.delimiter
    except csv.Error:
        pass
    counts = {delim: first_line.count(delim) for delim in ("\t", ";", ",")}
    best = max(counts, key=lambda d: counts[d])
    return best if counts[best] > 0 else ","


def _map_tabular_headers(raw_headers: list[object]) -> dict[str, int]:
    """Map flexible Vietnamese/English column headers to column indices."""
    col_map: dict[str, int] = {}
    for idx, raw_header in enumerate(raw_headers):
        if raw_header is None:
            continue
        norm = " ".join(normalize_text(str(raw_header)).split())
        if not norm:
            continue
        for canonical, aliases in _TABULAR_HEADER_MAP.items():
            if norm in aliases and canonical not in col_map:
                col_map[canonical] = idx
                break
    return col_map


def _cell_str(row: list[object] | tuple[object, ...], idx: int | None) -> str:
    if idx is None or idx < 0 or idx >= len(row):
        return ""
    val = row[idx]
    if val is None:
        return ""
    return val if isinstance(val, str) else str(val)


def _build_payload_from_tabular_rows(raw_headers: list[object], data_rows: list[list[object] | tuple[object, ...]]) -> dict | None:
    """Convert flexible tabular rows (minimal Name+Description or full columns) into v1.0 JSON payload."""
    col_map = _map_tabular_headers(raw_headers)
    if "name" not in col_map:
        return None

    categories: list[dict] = []
    cat_norm_to_ref: dict[str, str] = {}
    nodes: list[dict] = []
    edges: list[dict] = []

    for row in data_rows:
        name = _cell_str(row, col_map.get("name")).strip()
        other_names_raw = _cell_str(row, col_map.get("other_names"))
        categories_raw = _cell_str(row, col_map.get("categories"))
        brief = _cell_str(row, col_map.get("brief")).strip()
        description = _cell_str(row, col_map.get("description"))
        links_raw = _cell_str(row, col_map.get("links"))
        explicit_ref = _cell_str(row, col_map.get("ref")).strip()

        if not any([name, other_names_raw.strip(), categories_raw.strip(), brief, description.strip(), links_raw.strip()]):
            continue

        other_names = [part.strip() for part in other_names_raw.split(";") if part.strip()]
        cat_refs: list[str] = []
        for raw_cat in categories_raw.split(";"):
            cname = raw_cat.strip()
            if not cname:
                continue
            cnorm = normalize_text(cname)
            cref = cat_norm_to_ref.get(cnorm)
            if cref is None:
                cref = f"cat_{len(categories) + 1}"
                cat_norm_to_ref[cnorm] = cref
                categories.append({"ref": cref, "name": cname, "color": None})
            if cref not in cat_refs:
                cat_refs.append(cref)

        node_ref = explicit_ref or f"node_{len(nodes) + 1}"
        nodes.append(
            {
                "ref": node_ref,
                "name": name,
                "other_names": other_names,
                "category_refs": cat_refs,
                "brief": brief,
                "description": description,
                "sections": [],
            }
        )
        if links_raw.strip():
            for raw_target in re.split(r"[;,]", links_raw):
                target = raw_target.strip()
                if target:
                    edges.append({"from": node_ref, "to": target})

    return {
        "schema_version": "1.0",
        "repository": {},
        "categories": categories,
        "nodes": nodes,
        "edges": edges,
    }


def import_repository_csv(
    conn,
    actor: dict,
    repo_id: str,
    csv_text: str,
    *,
    conflict_strategy: str = "fail",
    auto_link: bool = False,
    dry_run: bool = False,
    request_id: str = "",
) -> dict:
    """Parse UTF-8 CSV (flexible Vietnamese/English headers, auto delimiter) into v1.0 JSON and merge/import."""
    if not isinstance(csv_text, str) or "\0" in csv_text:
        raise AppError(400, "validation_error", "Nội dung CSV không hợp lệ.")

    cleaned_csv = csv_text.lstrip("\ufeff")
    delimiter = _detect_csv_delimiter(cleaned_csv)
    rows = list(csv.reader(io.StringIO(cleaned_csv), delimiter=delimiter))
    if not rows or not any(cell.strip() for cell in rows[0]):
        if dry_run:
            get_repo_for_write(conn, repo_id, actor)
            return _empty_dry_run(conflict_strategy, ["File CSV không có dòng tiêu đề."])
        raise AppError(400, "validation_error", "File CSV không có dòng tiêu đề.")

    payload = _build_payload_from_tabular_rows(rows[0], rows[1:])
    if payload is None:
        if dry_run:
            get_repo_for_write(conn, repo_id, actor)
            return _empty_dry_run(conflict_strategy, ["File CSV phải có cột tên Node (ví dụ: name, tên, tên thẻ)."])
        raise AppError(400, "validation_error", "File CSV phải có cột tên Node (ví dụ: name, tên, tên thẻ).")

    return merge_graph_batch(
        conn,
        actor,
        repo_id,
        payload,
        conflict_strategy=conflict_strategy,
        auto_link=auto_link,
        dry_run=dry_run,
        request_id=request_id,
    )


def _validate_xlsx_zip_guard(file_bytes: bytes) -> None:
    """Inspect .xlsx zip archive before openpyxl to block zip bombs and VBA macros."""
    if not isinstance(file_bytes, (bytes, bytearray)) or not file_bytes:
        raise AppError(400, "validation_error", "File Excel (.xlsx) trống hoặc không hợp lệ.")
    try:
        with zipfile.ZipFile(io.BytesIO(file_bytes)) as zf:
            infos = zf.infolist()
            if len(infos) > _XLSX_MAX_ENTRIES:
                raise AppError(
                    400,
                    "validation_error",
                    f"File Excel vượt quá giới hạn số thành phần cho phép (tối đa {_XLSX_MAX_ENTRIES}).",
                )
            total_uncompressed = 0
            for info in infos:
                if info.filename.lower().endswith("vbaproject.bin"):
                    raise AppError(400, "validation_error", "Không hỗ trợ file Excel có chứa macro (vbaProject.bin).")
                total_uncompressed += info.file_size
                if total_uncompressed > _XLSX_MAX_UNCOMPRESSED_BYTES:
                    raise AppError(
                        400,
                        "validation_error",
                        "File Excel vượt quá giới hạn dung lượng giải nén (tối đa 25MB).",
                    )
    except zipfile.BadZipFile:
        raise AppError(400, "validation_error", "File Excel (.xlsx) không hợp lệ hoặc bị hỏng.") from None


def _read_sheet_rows(ws) -> list[tuple[object, ...]]:
    return [tuple(row) for row in ws.iter_rows(values_only=True)]


def _parse_multisheet_xlsx(wb, sheet_map: dict[str, str]) -> dict | None:
    """Parse multi-sheet workbook (Nodes, Categories, Sections, Edges) into v1.0 JSON payload."""
    categories: list[dict] = []
    cat_by_ref: dict[str, dict] = {}
    cat_norm_to_ref: dict[str, str] = {}

    if "categories" in sheet_map:
        cat_rows = _read_sheet_rows(wb[sheet_map["categories"]])
        if cat_rows:
            h_map = {
                " ".join(normalize_text(str(h)).split()): i
                for i, h in enumerate(cat_rows[0])
                if h is not None and str(h).strip()
            }
            ref_idx = h_map.get("ref") if "ref" in h_map else h_map.get("id")
            name_idx = next((h_map[k] for k in ("name", "tên", "phân loại", "category") if k in h_map), None)
            color_idx = next((h_map[k] for k in ("color", "màu") if k in h_map), None)
            for row in cat_rows[1:]:
                cname = _cell_str(row, name_idx).strip()
                if not cname:
                    continue
                cref = _cell_str(row, ref_idx).strip() or f"cat_{len(categories) + 1}"
                color = _cell_str(row, color_idx).strip() or None
                cnorm = normalize_text(cname)
                if cnorm not in cat_norm_to_ref:
                    entry = {"ref": cref, "name": cname, "color": color}
                    categories.append(entry)
                    cat_by_ref[cref] = entry
                    cat_norm_to_ref[cnorm] = cref

    nodes_rows = _read_sheet_rows(wb[sheet_map["nodes"]])
    if not nodes_rows or not any(c is not None and str(c).strip() for c in nodes_rows[0]):
        return None
    col_map = _map_tabular_headers(list(nodes_rows[0]))
    if "name" not in col_map:
        return None

    nodes: list[dict] = []
    node_by_ref: dict[str, dict] = {}
    node_by_norm: dict[str, dict] = {}
    edges: list[dict] = []

    for row in nodes_rows[1:]:
        name = _cell_str(row, col_map.get("name")).strip()
        other_names_raw = _cell_str(row, col_map.get("other_names"))
        categories_raw = _cell_str(row, col_map.get("categories"))
        brief = _cell_str(row, col_map.get("brief")).strip()
        description = _cell_str(row, col_map.get("description"))
        links_raw = _cell_str(row, col_map.get("links"))
        explicit_ref = _cell_str(row, col_map.get("ref")).strip()

        if not any([name, other_names_raw.strip(), categories_raw.strip(), brief, description.strip(), links_raw.strip()]):
            continue

        other_names = [part.strip() for part in other_names_raw.split(";") if part.strip()]
        cat_refs: list[str] = []
        for raw_cat in categories_raw.split(";"):
            token = raw_cat.strip()
            if not token:
                continue
            if token in cat_by_ref:
                cref = token
            else:
                cnorm = normalize_text(token)
                cref = cat_norm_to_ref.get(cnorm)
                if cref is None:
                    cref = f"cat_{len(categories) + 1}"
                    entry = {"ref": cref, "name": token, "color": None}
                    categories.append(entry)
                    cat_by_ref[cref] = entry
                    cat_norm_to_ref[cnorm] = cref
            if cref not in cat_refs:
                cat_refs.append(cref)

        node_ref = explicit_ref or f"node_{len(nodes) + 1}"
        node_obj = {
            "ref": node_ref,
            "name": name,
            "other_names": other_names,
            "category_refs": cat_refs,
            "brief": brief,
            "description": description,
            "sections": [],
        }
        nodes.append(node_obj)
        node_by_ref[node_ref] = node_obj
        if name:
            node_by_norm.setdefault(normalize_text(name), node_obj)

        if links_raw.strip():
            for raw_target in re.split(r"[;,]", links_raw):
                target = raw_target.strip()
                if target:
                    edges.append({"from": node_ref, "to": target})

    if "sections" in sheet_map:
        sec_rows = _read_sheet_rows(wb[sheet_map["sections"]])
        if sec_rows:
            h_map = {
                " ".join(normalize_text(str(h)).split()): i
                for i, h in enumerate(sec_rows[0])
                if h is not None and str(h).strip()
            }
            node_idx = next(
                (h_map[k] for k in ("node_ref", "node", "node_name", "name", "tên", "tên thẻ") if k in h_map),
                None,
            )
            title_idx = next((h_map[k] for k in ("title", "tiêu đề") if k in h_map), None)
            content_idx = next((h_map[k] for k in ("content", "nội dung", "mô tả") if k in h_map), None)
            for row in sec_rows[1:]:
                node_key = _cell_str(row, node_idx).strip()
                s_title = _cell_str(row, title_idx).strip()
                s_content = _cell_str(row, content_idx)
                if not node_key or (not s_title and not s_content.strip()):
                    continue
                target_node = node_by_ref.get(node_key) or node_by_norm.get(normalize_text(node_key))
                if target_node is not None:
                    target_node["sections"].append({"title": s_title, "content": s_content})

    if "edges" in sheet_map:
        edge_rows = _read_sheet_rows(wb[sheet_map["edges"]])
        if edge_rows:
            h_map = {
                " ".join(normalize_text(str(h)).split()): i
                for i, h in enumerate(edge_rows[0])
                if h is not None and str(h).strip()
            }
            from_idx = next((h_map[k] for k in ("from", "from_name", "source", "từ", "node_a") if k in h_map), None)
            to_idx = next((h_map[k] for k in ("to", "to_name", "target", "đến", "node_b") if k in h_map), None)
            dir_idx = next((h_map[k] for k in ("is_directed", "directed", "có hướng") if k in h_map), None)
            rel_idx = next((h_map[k] for k in ("relation_type", "relation", "label", "quan hệ") if k in h_map), None)
            for row in edge_rows[1:]:
                src = _cell_str(row, from_idx).strip()
                dst = _cell_str(row, to_idx).strip()
                if src or dst:
                    edge_obj: dict[str, object] = {"from": src, "to": dst}
                    if dir_idx is not None:
                        raw_dir = _cell_str(row, dir_idx).strip().lower()
                        edge_obj["is_directed"] = raw_dir in ("true", "1", "yes", "có")
                    if rel_idx is not None:
                        raw_rel = _cell_str(row, rel_idx).strip()
                        if raw_rel:
                            edge_obj["relation_type"] = raw_rel
                    edges.append(edge_obj)

    return {
        "schema_version": "1.0",
        "repository": {},
        "categories": categories,
        "nodes": nodes,
        "edges": edges,
    }


def import_repository_xlsx(
    conn,
    actor: dict,
    repo_id: str,
    file_bytes: bytes,
    *,
    conflict_strategy: str = "merge_append",
    auto_link: bool = False,
    dry_run: bool = False,
    request_id: str = "",
) -> dict:
    """Validate zip safety, stream-parse .xlsx (single-sheet or multi-sheet), and merge into repository."""
    _validate_xlsx_zip_guard(file_bytes)

    try:
        import openpyxl
    except ImportError:
        raise AppError(
            503,
            "service_unavailable",
            "Máy chủ chưa cài đặt thư viện openpyxl để đọc file Excel (.xlsx).",
        ) from None

    wb = openpyxl.load_workbook(io.BytesIO(file_bytes), read_only=True, data_only=True)
    try:
        sheet_map = {normalize_text(name): name for name in wb.sheetnames}
        is_multisheet = "nodes" in sheet_map and any(k in sheet_map for k in ("edges", "categories", "sections"))
        if is_multisheet:
            payload = _parse_multisheet_xlsx(wb, sheet_map)
        else:
            ws = wb[sheet_map["nodes"]] if "nodes" in sheet_map else wb.worksheets[0]
            rows = _read_sheet_rows(ws)
            if not rows or not any(c is not None and str(c).strip() for c in rows[0]):
                if dry_run:
                    get_repo_for_write(conn, repo_id, actor)
                    return _empty_dry_run(conflict_strategy, ["File Excel không có dòng tiêu đề."])
                raise AppError(400, "validation_error", "File Excel không có dòng tiêu đề.")
            payload = _build_payload_from_tabular_rows(list(rows[0]), rows[1:])
    finally:
        wb.close()

    if payload is None:
        if dry_run:
            get_repo_for_write(conn, repo_id, actor)
            return _empty_dry_run(conflict_strategy, ["File Excel phải có cột tên Node (ví dụ: name, tên, tên thẻ)."])
        raise AppError(400, "validation_error", "File Excel phải có cột tên Node (ví dụ: name, tên, tên thẻ).")

    return merge_graph_batch(
        conn,
        actor,
        repo_id,
        payload,
        conflict_strategy=conflict_strategy,
        auto_link=auto_link,
        dry_run=dry_run,
        request_id=request_id,
    )


def generate_import_template(fmt: str = "csv") -> tuple[bytes, str, str]:
    """Generate a downloadable CSV (UTF-8 BOM) or XLSX import template."""
    kind = (fmt or "csv").strip().lower()
    headers = ["name", "description", "brief", "categories", "other_names", "links"]
    sample_rows = [
        [
            "Kiến trúc Tri thức",
            "Tổng quan cách tổ chức các khái niệm và liên kết trong kho tri thức.",
            "Khái niệm nền tảng về đồ thị tri thức",
            "Nền tảng;Kiến trúc",
            "Knowledge Architecture;KG",
            "Đồ thị Liên kết",
        ],
        [
            "Đồ thị Liên kết",
            "Mạng lưới các Node kết nối hai chiều giúp tra cứu nhanh theo ngữ cảnh.",
            "Cấu trúc liên kết giữa các Node",
            "Nền tảng",
            "Link Graph",
            "Kiến trúc Tri thức",
        ],
    ]

    if kind == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(headers)
        writer.writerows(sample_rows)
        content = ("\ufeff" + buf.getvalue()).encode("utf-8")
        return content, "text/csv; charset=utf-8", "knn-import-template.csv"

    if kind == "xlsx":
        try:
            import openpyxl
        except ImportError:
            raise AppError(
                503,
                "service_unavailable",
                "Máy chủ chưa cài đặt thư viện openpyxl để tạo file mẫu Excel (.xlsx).",
            ) from None

        wb = openpyxl.Workbook()
        ws_nodes = wb.active
        ws_nodes.title = "Nodes"
        ws_nodes.append(headers)
        for row in sample_rows:
            ws_nodes.append(row)

        ws_edges = wb.create_sheet(title="Edges")
        ws_edges.append(["from", "to"])
        ws_edges.append(["Kiến trúc Tri thức", "Đồ thị Liên kết"])

        out = io.BytesIO()
        wb.save(out)
        return (
            out.getvalue(),
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "knn-import-template.xlsx",
        )

    raise AppError(400, "validation_error", "Định dạng mẫu phải là 'csv' hoặc 'xlsx'.")


_PROJECT_CANONICAL_CATEGORIES: dict[str, tuple[str, str]] = {
    normalize_text("Architecture"): ("Architecture", "#6366F1"),
    normalize_text("Module"): ("Module", "#0EA5E9"),
    normalize_text("Data Model"): ("Data Model", "#10B981"),
    normalize_text("API & Contract"): ("API & Contract", "#F59E0B"),
    normalize_text("Workflow"): ("Workflow", "#8B5CF6"),
    normalize_text("Decision & Rule"): ("Decision & Rule", "#EF4444"),
    normalize_text("Task & Handoff"): ("Task & Handoff", "#EC4899"),
}


def _merge_node_metadata(existing: dict | None, incoming: dict | None) -> dict:
    """Merge node metadata for merge_append: union files/symbols/endpoints & file_hashes without duplicates."""
    base = dict(existing) if isinstance(existing, dict) else {}
    inc = dict(incoming) if isinstance(incoming, dict) else {}
    merged: dict = {}

    for scalar_key in ("node_type", "commit_sha", "last_synced_at"):
        val = inc.get(scalar_key) or base.get(scalar_key)
        if val:
            merged[scalar_key] = val

    for list_key in ("files", "symbols", "endpoints"):
        combined: list[str] = []
        seen: set[str] = set()
        for src in (base.get(list_key), inc.get(list_key)):
            if isinstance(src, list):
                for item in src:
                    if isinstance(item, str) and item and item not in seen:
                        seen.add(item)
                        combined.append(item)
        if combined:
            merged[list_key] = combined

    merged_hashes: dict[str, str] = {}
    if isinstance(base.get("file_hashes"), dict):
        merged_hashes.update(base["file_hashes"])
    if isinstance(inc.get("file_hashes"), dict):
        merged_hashes.update(inc["file_hashes"])
    if merged_hashes:
        merged["file_hashes"] = merged_hashes

    return merged


def ingest_project_blueprint(
    conn,
    actor: dict,
    repo_id: str | None,
    data: dict,
    *,
    authorization_id: str | None = None,
    request_id: str = "",
) -> dict:
    """Ingest a structured project blueprint into an existing or newly created repository."""
    if not isinstance(data, dict):
        raise AppError(400, "validation_error", "Dữ liệu blueprint phải là đối tượng JSON.")

    raw_repo = data.get("repository") if isinstance(data.get("repository"), dict) else {}
    effective_rid = repo_id.strip() if isinstance(repo_id, str) else repo_id
    created_repository = False
    bound_authorization = False

    if not effective_rid:
        repo_name = (
            raw_repo.get("name")
            or data.get("project_name")
            or data.get("project_root_name")
            or "Project Knowledge Graph"
        )
        repo_desc = raw_repo.get("description") or data.get("description") or ""
        repo_vis = raw_repo.get("visibility") or data.get("visibility") or "private"
        created_repo = repo_service.create_repo(
            conn,
            actor,
            {"name": repo_name, "description": repo_desc, "visibility": repo_vis},
        )
        effective_rid = created_repo["id"]
        created_repository = True
        if authorization_id:
            mcp_access_service.bind_authorization_repository(conn, authorization_id, effective_rid)
            bound_authorization = True
    else:
        repo = get_repo_for_write(conn, effective_rid, actor)
        effective_rid = repo["id"]

    # Normalize categories and inject clean colors for any referenced canonical project categories.
    raw_categories = list(data.get("categories") or []) if isinstance(data.get("categories"), list) else []
    raw_nodes = list(data.get("nodes") or []) if isinstance(data.get("nodes"), list) else []
    raw_edges = list(data.get("edges") or []) if isinstance(data.get("edges"), list) else []

    cat_by_norm: dict[str, dict] = {}
    normalized_categories: list[dict] = []
    for idx, item in enumerate(raw_categories):
        if not isinstance(item, dict):
            normalized_categories.append(item)
            continue
        entry = dict(item)
        cname = entry.get("name")
        if isinstance(cname, str) and cname.strip():
            cnorm = normalize_text(cname)
            canonical = _PROJECT_CANONICAL_CATEGORIES.get(cnorm)
            if canonical and not entry.get("color"):
                entry["color"] = canonical[1]
            cat_by_norm[cnorm] = entry
        normalized_categories.append(entry)

    for node in raw_nodes:
        if not isinstance(node, dict):
            continue
        node_cats = node.get("categories")
        if not isinstance(node_cats, list):
            continue
        for cname in node_cats:
            if not isinstance(cname, str) or not cname.strip():
                continue
            cnorm = normalize_text(cname)
            if cnorm in _PROJECT_CANONICAL_CATEGORIES and cnorm not in cat_by_norm:
                canon_name, canon_color = _PROJECT_CANONICAL_CATEGORIES[cnorm]
                entry = {
                    "ref": f"cat_{len(normalized_categories) + 1}",
                    "name": canon_name,
                    "color": canon_color,
                }
                cat_by_norm[cnorm] = entry
                normalized_categories.append(entry)

    payload = {
        "schema_version": data.get("schema_version") or "1.0",
        "repository": raw_repo,
        "categories": normalized_categories,
        "nodes": raw_nodes,
        "edges": raw_edges,
    }
    conflict_strategy = data.get("conflict_strategy", "merge_append")
    auto_link = bool(data.get("auto_link", True))
    dry_run = bool(data.get("dry_run", False))

    merge_result = merge_graph_batch(
        conn,
        actor,
        effective_rid,
        payload,
        conflict_strategy=conflict_strategy,
        auto_link=auto_link,
        dry_run=dry_run,
        request_id=request_id,
    )

    repo_meta_row = conn.execute(
        "SELECT COALESCE(metadata, '{}'::jsonb) AS metadata FROM repositories WHERE id = %s",
        (effective_rid,),
    ).fetchone()
    repo_metadata = dict(repo_meta_row["metadata"]) if repo_meta_row and isinstance(repo_meta_row["metadata"], dict) else {}

    if not dry_run:
        incoming_meta = raw_repo.get("metadata") if isinstance(raw_repo.get("metadata"), dict) else {}
        for key in ("tech_stack", "project_root_name", "last_synced_commit", "last_synced_at"):
            val = data.get(key)
            if val is None:
                val = incoming_meta.get(key)
            if val is not None:
                repo_metadata[key] = val
        if not repo_metadata.get("last_synced_at"):
            repo_metadata["last_synced_at"] = datetime.now(timezone.utc).isoformat()
        conn.execute(
            """
            UPDATE repositories
            SET metadata = %s::jsonb, updated_at = now()
            WHERE id = %s
            """,
            (json.dumps(repo_metadata, ensure_ascii=False, default=str), effective_rid),
        )
        cache.invalidate_repo(effective_rid)

    return {
        **merge_result,
        "repository_id": effective_rid,
        "created_repository": created_repository,
        "bound_authorization": bound_authorization,
        "repository_metadata": repo_metadata,
    }
