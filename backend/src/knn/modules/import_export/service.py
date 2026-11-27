"""Import/Export module: versioned JSON export and atomic JSON/CSV import with dry-run support."""

from __future__ import annotations

import csv
import io

from knn.core.audit import write_audit
from knn.core.config import settings
from knn.core.errors import AppError
from knn.core.normalization import normalize_text
from knn.infrastructure.cache.redis_cache import cache
from knn.modules.repositories.service import get_repo_for_read, get_repo_for_write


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
        SELECT id::text, name, brief, description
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
                "sections": sections_by_node.get(nid, []),
            }
        )

    exported_edges: list[dict] = []
    for row in conn.execute(
        """
        SELECT node_a_id::text, node_b_id::text, source
        FROM edges
        WHERE repository_id = %s
        ORDER BY node_a_id, node_b_id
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


def import_repository_json(
    conn,
    actor: dict,
    repo_id: str,
    payload: dict,
    *,
    dry_run: bool = False,
    request_id: str = "",
) -> dict:
    """Validate and atomically import a schema_version 1.0 JSON payload into an existing repository."""
    repo = get_repo_for_write(conn, repo_id, actor)
    rid = repo["id"]

    errors: list[str] = []
    warnings: list[str] = []
    quota_exceeded = False

    if not isinstance(payload, dict):
        errors.append("Dữ liệu import phải là đối tượng JSON.")
        if dry_run:
            return {
                "dry_run": True,
                "valid": False,
                "node_count": 0,
                "edge_count": 0,
                "category_count": 0,
                "errors": errors,
                "warnings": warnings,
            }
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
        "SELECT normalized_name FROM nodes WHERE repository_id = %s",
        (rid,),
    ).fetchall()
    existing_norm_names = {row["normalized_name"] for row in existing_rows}
    existing_count = len(existing_rows)

    if existing_count + len(raw_nodes) > settings.node_quota:
        quota_exceeded = True
        errors.append(
            f"Tổng số Node sau khi import ({existing_count + len(raw_nodes)}) "
            f"vượt quá hạn mức {settings.node_quota} Node mỗi kho."
        )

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

    # Parse nodes
    payload_norm_names: set[str] = set()
    node_refs: set[str] = set()
    parsed_nodes: list[dict] = []
    for idx, item in enumerate(raw_nodes):
        if not isinstance(item, dict):
            errors.append(f"nodes[{idx}] phải là đối tượng JSON.")
            continue
        name = _clean_str(item.get("name"), field_name=f"nodes[{idx}].name", required=True, max_len=120, errors=errors)
        raw_ref = item.get("ref")
        if raw_ref is None:
            ref = f"node_{idx + 1}"
        else:
            ref = _clean_str(raw_ref, field_name=f"nodes[{idx}].ref", required=True, max_len=120, errors=errors)

        if name is not None:
            norm = normalize_text(name)
            if norm in existing_norm_names:
                errors.append(f"Node '{name}' đã tồn tại trong kho.")
            elif norm in payload_norm_names:
                errors.append(f"Node '{name}' bị trùng tên trong dữ liệu import.")
            else:
                payload_norm_names.add(norm)
        else:
            norm = ""

        if ref is not None:
            if ref in node_refs:
                errors.append(f"Trùng ref Node '{ref}'.")
            else:
                node_refs.add(ref)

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

        raw_cat_refs = item.get("category_refs", [])
        cat_norms: list[str] = []
        if raw_cat_refs is None:
            raw_cat_refs = []
        if not isinstance(raw_cat_refs, list):
            errors.append(f"nodes[{idx}].category_refs phải là danh sách.")
        else:
            seen_cnorms: set[str] = set()
            for c_idx, cref in enumerate(raw_cat_refs):
                if not isinstance(cref, str) or cref not in cat_by_ref:
                    errors.append(f"nodes[{idx}].category_refs[{c_idx}] tham chiếu phân loại không tồn tại: {cref!r}.")
                    continue
                cnorm = cat_by_ref[cref]["normalized_name"]
                if cnorm not in seen_cnorms:
                    seen_cnorms.add(cnorm)
                    cat_norms.append(cnorm)

        raw_brief = item.get("brief", "")
        brief = ""
        if raw_brief is not None:
            cleaned_brief = _clean_str(raw_brief, field_name=f"nodes[{idx}].brief", required=False, max_len=500, errors=errors)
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

        if name is not None and ref is not None:
            parsed_nodes.append(
                {
                    "ref": ref,
                    "name": name,
                    "normalized_name": norm,
                    "brief": brief or None,
                    "description": description,
                    "aliases": aliases,
                    "category_norms": cat_norms,
                    "sections": sections,
                }
            )

    # Parse edges
    parsed_edges: list[tuple[str, str]] = []
    seen_edges: set[tuple[str, str]] = set()
    for idx, item in enumerate(raw_edges):
        if not isinstance(item, dict):
            errors.append(f"edges[{idx}] phải là đối tượng JSON.")
            continue
        src = item.get("from")
        dst = item.get("to")
        if not isinstance(src, str) or not src.strip() or not isinstance(dst, str) or not dst.strip():
            errors.append(f"edges[{idx}] phải có 'from' và 'to' hợp lệ.")
            continue
        if src == dst:
            errors.append(f"edges[{idx}] không được tự nối chính mình ({src!r}).")
            continue
        if src not in node_refs or dst not in node_refs:
            errors.append(f"edges[{idx}] tham chiếu Node không tồn tại ({src!r} -> {dst!r}).")
            continue
        pair = (src, dst) if src < dst else (dst, src)
        if pair in seen_edges:
            warnings.append(f"edges[{idx}] trùng cạnh ({src} <-> {dst}), sẽ bỏ qua bản sao.")
            continue
        seen_edges.add(pair)
        parsed_edges.append(pair)

    home_node_ref = raw_repo.get("home_node_ref")
    if home_node_ref is not None and home_node_ref != "":
        if not isinstance(home_node_ref, str) or home_node_ref not in node_refs:
            warnings.append(f"home_node_ref '{home_node_ref}' không khớp với Node nào trong payload.")
            home_node_ref = None
    else:
        home_node_ref = None

    if dry_run:
        return {
            "dry_run": True,
            "valid": len(errors) == 0,
            "node_count": len(parsed_nodes),
            "edge_count": len(parsed_edges),
            "category_count": len(parsed_categories),
            "errors": errors,
            "warnings": warnings,
        }

    if errors:
        if quota_exceeded:
            raise AppError(409, "conflict", errors[0])
        raise AppError(400, "validation_error", "; ".join(errors[:5]))

    # Atomic import writes inside the caller's transaction.
    imported_categories = 0
    cat_norm_to_id: dict[str, str] = {}
    for cat in parsed_categories:
        inserted = conn.execute(
            """
            INSERT INTO categories (repository_id, name, normalized_name, color)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (repository_id, normalized_name) DO NOTHING
            RETURNING id::text
            """,
            (rid, cat["name"], cat["normalized_name"], cat["color"]),
        ).fetchone()
        if inserted is not None:
            imported_categories += 1
            cat_norm_to_id[cat["normalized_name"]] = inserted["id"]
        else:
            existing_cat = conn.execute(
                "SELECT id::text FROM categories WHERE repository_id = %s AND normalized_name = %s",
                (rid, cat["normalized_name"]),
            ).fetchone()
            cat_norm_to_id[cat["normalized_name"]] = existing_cat["id"]

    ref_to_node_id: dict[str, str] = {}
    for node in parsed_nodes:
        created = conn.execute(
            """
            INSERT INTO nodes (
                repository_id, name, normalized_name, brief, description, created_by, updated_by
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            RETURNING id::text
            """,
            (
                rid,
                node["name"],
                node["normalized_name"],
                node["brief"],
                node["description"],
                actor["id"],
                actor["id"],
            ),
        ).fetchone()
        nid = created["id"]
        ref_to_node_id[node["ref"]] = nid

        for alias, norm_alias in node["aliases"]:
            conn.execute(
                "INSERT INTO node_aliases (node_id, alias, normalized_alias) VALUES (%s, %s, %s)",
                (nid, alias, norm_alias),
            )

        for pos, (s_title, s_content) in enumerate(node["sections"]):
            conn.execute(
                "INSERT INTO node_sections (node_id, position, title, content) VALUES (%s, %s, %s, %s)",
                (nid, pos, s_title, s_content),
            )

        for c_idx, cnorm in enumerate(node["category_norms"]):
            cid = cat_norm_to_id[cnorm]
            conn.execute(
                """
                INSERT INTO node_categories (repository_id, node_id, category_id, is_primary)
                VALUES (%s, %s, %s, %s)
                """,
                (rid, nid, cid, c_idx == 0),
            )

    imported_edges = 0
    for src_ref, dst_ref in parsed_edges:
        nid_a = ref_to_node_id[src_ref]
        nid_b = ref_to_node_id[dst_ref]
        edge_row = conn.execute(
            """
            INSERT INTO edges (repository_id, node_a_id, node_b_id, source)
            VALUES (%s, least(%s::uuid, %s::uuid), greatest(%s::uuid, %s::uuid), 'import')
            ON CONFLICT (repository_id, node_a_id, node_b_id) DO NOTHING
            RETURNING id::text
            """,
            (rid, nid_a, nid_b, nid_a, nid_b),
        ).fetchone()
        if edge_row is not None:
            imported_edges += 1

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
            "imported_nodes": len(parsed_nodes),
            "imported_edges": imported_edges,
            "imported_categories": imported_categories,
        },
    )

    return {
        "imported_nodes": len(parsed_nodes),
        "imported_edges": imported_edges,
        "imported_categories": imported_categories,
        "job_id": job_id,
    }


def import_repository_csv(
    conn,
    actor: dict,
    repo_id: str,
    csv_text: str,
    *,
    dry_run: bool = False,
    request_id: str = "",
) -> dict:
    """Parse UTF-8 CSV (name,other_names,categories,brief,description) into v1.0 JSON and import."""
    if not isinstance(csv_text, str) or "\0" in csv_text:
        raise AppError(400, "validation_error", "Nội dung CSV không hợp lệ.")

    cleaned_csv = csv_text.lstrip("\ufeff")
    reader = csv.DictReader(io.StringIO(cleaned_csv))
    if not reader.fieldnames:
        if dry_run:
            get_repo_for_write(conn, repo_id, actor)
            return {
                "dry_run": True,
                "valid": False,
                "node_count": 0,
                "edge_count": 0,
                "category_count": 0,
                "errors": ["File CSV không có dòng tiêu đề."],
                "warnings": [],
            }
        raise AppError(400, "validation_error", "File CSV không có dòng tiêu đề.")

    normalized_headers = {h.strip().lower(): h for h in reader.fieldnames if h is not None}
    if "name" not in normalized_headers:
        if dry_run:
            get_repo_for_write(conn, repo_id, actor)
            return {
                "dry_run": True,
                "valid": False,
                "node_count": 0,
                "edge_count": 0,
                "category_count": 0,
                "errors": ["File CSV phải có cột 'name'."],
                "warnings": [],
            }
        raise AppError(400, "validation_error", "File CSV phải có cột 'name'.")

    categories: list[dict] = []
    cat_norm_to_ref: dict[str, str] = {}
    nodes: list[dict] = []

    def _cell(row: dict, key: str) -> str:
        orig_key = normalized_headers.get(key)
        if orig_key is None:
            return ""
        val = row.get(orig_key)
        return val if isinstance(val, str) else ""

    for row in reader:
        name = _cell(row, "name").strip()
        other_names_raw = _cell(row, "other_names")
        categories_raw = _cell(row, "categories")
        brief = _cell(row, "brief").strip()
        description = _cell(row, "description")

        # Skip completely blank lines in CSV.
        if not any([name, other_names_raw.strip(), categories_raw.strip(), brief, description.strip()]):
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

        nodes.append(
            {
                "ref": f"node_{len(nodes) + 1}",
                "name": name,
                "other_names": other_names,
                "category_refs": cat_refs,
                "brief": brief,
                "description": description,
                "sections": [],
            }
        )

    payload = {
        "schema_version": "1.0",
        "repository": {},
        "categories": categories,
        "nodes": nodes,
        "edges": [],
    }
    return import_repository_json(
        conn,
        actor,
        repo_id,
        payload,
        dry_run=dry_run,
        request_id=request_id,
    )
