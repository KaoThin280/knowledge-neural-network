"""Knowledge Graph module: nodes, aliases, sections, categories, undirected edges, auto-link, and snapshots."""

import re

from psycopg.errors import UniqueViolation

from knn.core.config import settings
from knn.core.errors import AppError
from knn.core.normalization import match_term_in_text, normalize_text, parse_uuid, validate_text
from knn.infrastructure.cache.redis_cache import cache
from knn.modules.repositories.service import get_repo_for_read, get_repo_for_write

_INLINE_NEW_RE = re.compile(r"(?:#)?\bnew\(\s*([^()\r\n]+?)\s*\)", re.IGNORECASE)
_INLINE_WIKILINK_RE = re.compile(r"\[\[\s*([^\[\]\r\n]+?)\s*\]\]")

_NODES_SELECT = """
    SELECT n.id::text, n.name, coalesce(n.brief, '') AS brief, n.description, n.version,
           ARRAY(SELECT a.alias FROM node_aliases a
                 WHERE a.node_id = n.id ORDER BY a.normalized_alias, a.id) AS aliases,
           COALESCE(
               (SELECT json_agg(json_build_object('title', coalesce(s.title, ''), 'content', s.content)
                                ORDER BY s.position)
                FROM node_sections s WHERE s.node_id = n.id),
               '[]'::json
           ) AS sections,
           ARRAY(SELECT c.name FROM node_categories nc JOIN categories c ON nc.category_id = c.id
                 WHERE nc.node_id = n.id ORDER BY nc.is_primary DESC, c.name) AS categories,
           ARRAY(SELECT (CASE WHEN e.node_a_id = n.id THEN e.node_b_id ELSE e.node_a_id END)::text
                 FROM edges e WHERE e.repository_id = n.repository_id
                 AND (e.node_a_id = n.id OR e.node_b_id = n.id) ORDER BY 1) AS neighbors
    FROM nodes n WHERE n.repository_id = %s
"""


def _check_version(current: dict, data: dict) -> None:
    version = data.get("version")
    if type(version) is not int or version < 1:
        raise AppError(400, "validation_error", "Thiếu phiên bản hợp lệ.")
    if version != current["version"]:
        raise AppError(409, "conflict", "Node đã được cập nhật trước đó. Vui lòng tải lại.")


def _fetch_node(conn, rid: str, nid: str) -> dict:
    row = conn.execute(_NODES_SELECT + " AND n.id = %s", (rid, parse_uuid(nid, "Node ID"))).fetchone()
    if row is None:
        raise AppError(404, "not_found", "Không tìm thấy Node trong kho.")
    return dict(row)


def _set_aliases(conn, nid: str, aliases: object) -> None:
    if not isinstance(aliases, list):
        raise AppError(400, "validation_error", "Danh sách alias không hợp lệ.")
    unique_aliases = {}
    for item in aliases:
        label = validate_text(item, field_name="Alias", max_len=120).strip()
        if label:
            unique_aliases.setdefault(normalize_text(label), label)
    conn.execute("DELETE FROM node_aliases WHERE node_id = %s", (nid,))
    for norm, label in unique_aliases.items():
        conn.execute(
            "INSERT INTO node_aliases (node_id, alias, normalized_alias) VALUES (%s, %s, %s)",
            (nid, label, norm),
        )


def _set_sections(conn, nid: str, sections: object) -> None:
    if not isinstance(sections, list):
        raise AppError(400, "validation_error", "Danh sách nội dung phụ không hợp lệ.")
    cleaned = []
    for item in sections:
        if not isinstance(item, dict):
            raise AppError(400, "validation_error", "Mỗi phần nội dung phụ phải là đối tượng.")
        title = validate_text(item.get("title", ""), field_name="Tiêu đề phần phụ", max_len=160).strip()
        content = validate_text(item.get("content", ""), field_name="Nội dung phụ", max_len=20000)
        if title or content.strip():
            cleaned.append((title or None, content))
    conn.execute("DELETE FROM node_sections WHERE node_id = %s", (nid,))
    for pos, (title, content) in enumerate(cleaned):
        conn.execute(
            "INSERT INTO node_sections (node_id, position, title, content) VALUES (%s, %s, %s, %s)",
            (nid, pos, title, content),
        )


def _set_categories(conn, rid: str, nid: str, names: object) -> None:
    if not isinstance(names, list):
        raise AppError(400, "validation_error", "Danh sách phân loại không hợp lệ.")
    cats = {}
    for item in names:
        label = validate_text(item, field_name="Phân loại", max_len=80).strip()
        if label:
            cats.setdefault(normalize_text(label), label)
    conn.execute("DELETE FROM node_categories WHERE node_id = %s", (nid,))
    for index, (norm, label) in enumerate(cats.items()):
        conn.execute(
            """
            INSERT INTO categories (repository_id, name, normalized_name) VALUES (%s, %s, %s)
            ON CONFLICT (repository_id, normalized_name) DO NOTHING
            """,
            (rid, label, norm),
        )
        conn.execute(
            """
            INSERT INTO node_categories (repository_id, node_id, category_id, is_primary)
            SELECT repository_id, %s, id, %s FROM categories WHERE repository_id = %s AND normalized_name = %s
            """,
            (nid, index == 0, rid, norm),
        )


def _bump_nodes(conn, rid: str, actor_id: str, ids: set[str]) -> None:
    if ids:
        conn.execute(
            """
            UPDATE nodes SET version = version + 1, updated_at = now(), updated_by = %s
            WHERE repository_id = %s AND id = ANY(%s::uuid[])
            """,
            (actor_id, rid, list(ids)),
        )


def _set_neighbors(conn, rid: str, nid: str, actor_id: str, old: set[str], values: object) -> None:
    if not isinstance(values, list):
        raise AppError(400, "validation_error", "Danh sách liên kết không hợp lệ.")
    neighbors = {parse_uuid(v, "Neighbor Node ID") for v in values}
    if nid in neighbors:
        raise AppError(400, "validation_error", "Node không thể tự liên kết.")
    added = neighbors - old
    removed = old - neighbors
    if added:
        found = conn.execute(
            "SELECT count(*) AS n FROM nodes WHERE repository_id = %s AND id = ANY(%s::uuid[])",
            (rid, list(added)),
        ).fetchone()["n"]
        if found != len(added):
            raise AppError(400, "validation_error", "Mọi Node liên kết phải thuộc cùng kho.")
        conn.execute(
            """
            INSERT INTO edges (repository_id, node_a_id, node_b_id, source)
            SELECT %s, least(%s::uuid, target), greatest(%s::uuid, target), 'manual'
            FROM unnest(%s::uuid[]) AS targets(target)
            ON CONFLICT (repository_id, node_a_id, node_b_id) DO NOTHING
            """,
            (rid, nid, nid, list(added)),
        )
    if removed:
        conn.execute(
            """
            DELETE FROM edges WHERE repository_id = %s AND
                ((node_a_id = %s AND node_b_id = ANY(%s::uuid[])) OR
                 (node_b_id = %s AND node_a_id = ANY(%s::uuid[])))
            """,
            (rid, nid, list(removed), nid, list(removed)),
        )
    _bump_nodes(conn, rid, actor_id, added | removed)


def _run_auto_link(conn, rid: str, nid: str, actor_id: str, description: str) -> tuple[list[str], list[dict]]:
    norm_text = normalize_text(description or "")
    if not norm_text:
        return [], []
    other_nodes = conn.execute(
        "SELECT id::text, name, normalized_name FROM nodes WHERE repository_id = %s AND id <> %s",
        (rid, nid),
    ).fetchall()
    alias_rows = conn.execute(
        """
        SELECT a.node_id::text, a.normalized_alias, n.name
        FROM node_aliases a JOIN nodes n ON a.node_id = n.id
        WHERE n.repository_id = %s AND n.id <> %s
        """,
        (rid, nid),
    ).fetchall()

    term_targets: dict[str, set[str]] = {}
    node_names: dict[str, str] = {}
    for row in other_nodes:
        node_names[row["id"]] = row["name"]
        term_targets.setdefault(row["normalized_name"], set()).add(row["id"])
    for row in alias_rows:
        node_names[row["node_id"]] = row["name"]
        term_targets.setdefault(row["normalized_alias"], set()).add(row["node_id"])

    existing = {
        row["other_id"]
        for row in conn.execute(
            """
            SELECT (CASE WHEN node_a_id = %s THEN node_b_id ELSE node_a_id END)::text AS other_id
            FROM edges WHERE repository_id = %s AND (node_a_id = %s OR node_b_id = %s)
            """,
            (nid, rid, nid, nid),
        ).fetchall()
    }

    matched: set[str] = set()
    ambiguous: list[dict] = []
    for term in sorted(term_targets, key=len, reverse=True):
        if not term or not match_term_in_text(term, norm_text):
            continue
        targets = term_targets[term]
        if len(targets) == 1:
            tid = next(iter(targets))
            if tid not in existing:
                matched.add(tid)
        else:
            ambiguous.append(
                {
                    "term": term,
                    "candidates": sorted(
                        [{"id": tid, "name": node_names[tid]} for tid in targets],
                        key=lambda item: item["name"],
                    ),
                }
            )

    if matched:
        conn.execute(
            """
            INSERT INTO edges (repository_id, node_a_id, node_b_id, source)
            SELECT %s, least(%s::uuid, target), greatest(%s::uuid, target), 'auto'
            FROM unnest(%s::uuid[]) AS targets(target)
            ON CONFLICT (repository_id, node_a_id, node_b_id) DO NOTHING
            """,
            (rid, nid, nid, list(matched)),
        )
        _bump_nodes(conn, rid, actor_id, matched)
    return sorted(matched), ambiguous


def _ensure_manual_edge(conn, rid: str, nid: str, target_id: str) -> bool:
    row = conn.execute(
        """
        INSERT INTO edges (repository_id, node_a_id, node_b_id, source)
        VALUES (%s, least(%s::uuid, %s::uuid), greatest(%s::uuid, %s::uuid), 'manual')
        ON CONFLICT (repository_id, node_a_id, node_b_id) DO NOTHING
        RETURNING id
        """,
        (rid, nid, target_id, nid, target_id),
    ).fetchone()
    return row is not None


def _process_inline_references(
    conn,
    rid: str,
    nid: str,
    current_name: str,
    actor_id: str,
    description: str,
) -> tuple[str, list[dict]]:
    if not description:
        return description, []

    current_norm = normalize_text(current_name)
    created_nodes: list[dict] = []
    bumped_ids: set[str] = set()

    def _replace_new(match: re.Match) -> str:
        raw_target = match.group(1).strip()
        if not raw_target:
            return match.group(0)
        target_norm = normalize_text(raw_target)
        if not target_norm or target_norm == current_norm:
            return match.group(0)

        existing = conn.execute(
            "SELECT id::text, name FROM nodes WHERE repository_id = %s AND normalized_name = %s",
            (rid, target_norm),
        ).fetchone()
        if existing is not None:
            target_id = existing["id"]
            actual_name = existing["name"]
        else:
            validated_name = validate_text(raw_target, field_name="Tên Node", required=True, max_len=160)
            count = conn.execute("SELECT count(*) AS n FROM nodes WHERE repository_id = %s", (rid,)).fetchone()["n"]
            if count >= settings.node_quota:
                raise AppError(409, "conflict", f"Mỗi kho chứa tối đa {settings.node_quota} Node.")
            new_row = conn.execute(
                """
                INSERT INTO nodes (repository_id, name, normalized_name, brief, description, created_by, updated_by)
                VALUES (%s, %s, %s, '', '', %s, %s) RETURNING id::text, name
                """,
                (rid, validated_name, target_norm, actor_id, actor_id),
            ).fetchone()
            target_id = new_row["id"]
            actual_name = new_row["name"]
            created_nodes.append({"id": target_id, "name": actual_name})

        if target_id != nid and _ensure_manual_edge(conn, rid, nid, target_id):
            bumped_ids.add(target_id)
        return f"[[{actual_name}]]"

    rewritten = _INLINE_NEW_RE.sub(_replace_new, description)

    for match in _INLINE_WIKILINK_RE.finditer(rewritten):
        ref_name = match.group(1).strip()
        ref_norm = normalize_text(ref_name)
        if not ref_norm or ref_norm == current_norm:
            continue
        target = conn.execute(
            "SELECT id::text FROM nodes WHERE repository_id = %s AND normalized_name = %s AND id <> %s",
            (rid, ref_norm, nid),
        ).fetchone()
        target_id = target["id"] if target is not None else None
        if target_id is None:
            alias_rows = conn.execute(
                """
                SELECT DISTINCT a.node_id::text AS id
                FROM node_aliases a
                JOIN nodes n ON n.id = a.node_id
                WHERE n.repository_id = %s AND a.normalized_alias = %s AND n.id <> %s
                """,
                (rid, ref_norm, nid),
            ).fetchall()
            if len(alias_rows) == 1:
                target_id = alias_rows[0]["id"]
        if target_id and _ensure_manual_edge(conn, rid, nid, target_id):
            bumped_ids.add(target_id)

    if bumped_ids:
        _bump_nodes(conn, rid, actor_id, bumped_ids)

    if rewritten != description:
        conn.execute(
            "UPDATE nodes SET description = %s WHERE repository_id = %s AND id = %s",
            (rewritten, rid, nid),
        )

    return rewritten, created_nodes


def get_snapshot(conn, actor: dict | None, repo_id: str) -> dict:
    """Return full graph snapshot for 2D/3D views, backed by Redis cache."""
    repo = get_repo_for_read(conn, repo_id, actor)
    cache_key = f"knn:snapshot:{repo['id']}"
    cached = cache.get_json(cache_key)
    if cached is not None:
        cached["repository"]["editable"] = repo["editable"]
        return {**cached, "cache_hit": True}

    nodes = [dict(r) for r in conn.execute(_NODES_SELECT + " ORDER BY n.normalized_name, n.id", (repo["id"],)).fetchall()]
    categories = [
        dict(r)
        for r in conn.execute(
            "SELECT id::text, name, color FROM categories WHERE repository_id = %s ORDER BY normalized_name",
            (repo["id"],),
        ).fetchall()
    ]
    edges = [
        dict(r)
        for r in conn.execute(
            "SELECT id::text, node_a_id::text, node_b_id::text, source FROM edges WHERE repository_id = %s ORDER BY created_at",
            (repo["id"],),
        ).fetchall()
    ]
    payload = {
        "repository": repo,
        "categories": categories,
        "nodes": nodes,
        "edges": edges,
        "home_node_id": repo["home_node_id"],
    }
    cache.set_json(cache_key, payload)
    return {**payload, "cache_hit": False}


def create_node(conn, actor: dict, repo_id: str, data: dict) -> dict:
    repo = get_repo_for_write(conn, repo_id, actor)
    rid = repo["id"]
    count = conn.execute("SELECT count(*) AS n FROM nodes WHERE repository_id = %s", (rid,)).fetchone()["n"]
    if count >= settings.node_quota:
        raise AppError(409, "conflict", f"Mỗi kho chứa tối đa {settings.node_quota} Node.")

    name = validate_text(data.get("name"), field_name="Tên Node", required=True, max_len=160)
    brief = validate_text(data.get("brief", ""), field_name="Tóm tắt", max_len=600)
    description = validate_text(data.get("description", ""), field_name="Mô tả chính", max_len=30000)

    try:
        created = conn.execute(
            """
            INSERT INTO nodes (repository_id, name, normalized_name, brief, description, created_by, updated_by)
            VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id::text
            """,
            (rid, name, normalize_text(name), brief, description, actor["id"], actor["id"]),
        ).fetchone()
    except UniqueViolation:
        raise AppError(409, "conflict", "Tên Node đã tồn tại trong kho.") from None

    nid = created["id"]
    if count == 0:
        conn.execute("UPDATE repositories SET home_node_id = %s WHERE id = %s", (nid, rid))
    if "aliases" in data:
        _set_aliases(conn, nid, data["aliases"])
    if "sections" in data:
        _set_sections(conn, nid, data["sections"])
    if "categories" in data:
        _set_categories(conn, rid, nid, data["categories"])
    if "neighbors" in data:
        _set_neighbors(conn, rid, nid, actor["id"], set(), data["neighbors"])
    description, created_nodes = _process_inline_references(conn, rid, nid, name, actor["id"], description)
    auto_added, ambiguous = ([], [])
    if data.get("auto_link"):
        auto_added, ambiguous = _run_auto_link(conn, rid, nid, actor["id"], description)

    conn.execute("UPDATE repositories SET version = version + 1, updated_at = now() WHERE id = %s", (rid,))
    cache.invalidate_repo(rid)
    result = _fetch_node(conn, rid, nid)
    if created_nodes:
        result["created_nodes"] = created_nodes
    if data.get("auto_link"):
        result["auto_linked"] = auto_added
        result["ambiguous_links"] = ambiguous
    return result


def update_node(conn, actor: dict, repo_id: str, node_id: str, data: dict) -> dict:
    repo = get_repo_for_write(conn, repo_id, actor)
    rid = repo["id"]
    current = _fetch_node(conn, rid, node_id)
    _check_version(current, data)

    name = validate_text(data.get("name", current["name"]), field_name="Tên Node", required=True, max_len=160)
    brief = validate_text(data.get("brief", current["brief"]), field_name="Tóm tắt", max_len=600)
    description = validate_text(data.get("description", current["description"]), field_name="Mô tả chính", max_len=30000)
    try:
        conn.execute(
            """
            UPDATE nodes SET name = %s, normalized_name = %s, brief = %s, description = %s,
                version = version + 1, updated_at = now(), updated_by = %s
            WHERE repository_id = %s AND id = %s
            """,
            (name, normalize_text(name), brief, description, actor["id"], rid, current["id"]),
        )
    except UniqueViolation:
        raise AppError(409, "conflict", "Tên Node đã tồn tại trong kho.") from None

    if "aliases" in data:
        _set_aliases(conn, current["id"], data["aliases"])
    if "sections" in data:
        _set_sections(conn, current["id"], data["sections"])
    if "categories" in data:
        _set_categories(conn, rid, current["id"], data["categories"])
    if "neighbors" in data:
        _set_neighbors(conn, rid, current["id"], actor["id"], set(current["neighbors"]), data["neighbors"])
    description, created_nodes = _process_inline_references(conn, rid, current["id"], name, actor["id"], description)
    auto_added, ambiguous = ([], [])
    if data.get("auto_link"):
        auto_added, ambiguous = _run_auto_link(conn, rid, current["id"], actor["id"], description)

    conn.execute("UPDATE repositories SET version = version + 1, updated_at = now() WHERE id = %s", (rid,))
    cache.invalidate_repo(rid)
    result = _fetch_node(conn, rid, current["id"])
    if created_nodes:
        result["created_nodes"] = created_nodes
    if data.get("auto_link"):
        result["auto_linked"] = auto_added
        result["ambiguous_links"] = ambiguous
    return result


def auto_link_node(conn, actor: dict, repo_id: str, node_id: str) -> dict:
    repo = get_repo_for_write(conn, repo_id, actor)
    rid = repo["id"]
    current = _fetch_node(conn, rid, node_id)
    added, ambiguous = _run_auto_link(conn, rid, current["id"], actor["id"], current["description"])
    if added:
        conn.execute(
            "UPDATE nodes SET version = version + 1, updated_at = now(), updated_by = %s WHERE repository_id = %s AND id = %s",
            (actor["id"], rid, current["id"]),
        )
        conn.execute("UPDATE repositories SET version = version + 1, updated_at = now() WHERE id = %s", (rid,))
        cache.invalidate_repo(rid)
    return {"node": _fetch_node(conn, rid, current["id"]), "added_neighbors": added, "ambiguous_links": ambiguous}


def delete_node(conn, actor: dict, repo_id: str, node_id: str, data: dict) -> dict:
    repo = get_repo_for_write(conn, repo_id, actor)
    rid = repo["id"]
    current = _fetch_node(conn, rid, node_id)
    _check_version(current, data)

    reconnect_to = data.get("reconnect_to")
    reconnected = []
    if reconnect_to is not None:
        reconnect_to = parse_uuid(reconnect_to, "Target Node ID")
        if reconnect_to == current["id"]:
            raise AppError(400, "validation_error", "Node nhận liên kết phải khác Node đang xóa.")
        if not conn.execute("SELECT 1 FROM nodes WHERE repository_id = %s AND id = %s", (rid, reconnect_to)).fetchone():
            raise AppError(400, "validation_error", "Node nhận liên kết phải thuộc cùng kho.")
        targets = [nb for nb in current["neighbors"] if nb != reconnect_to]
        if targets:
            conn.execute(
                """
                INSERT INTO edges (repository_id, node_a_id, node_b_id, source)
                SELECT %s, least(%s::uuid, target), greatest(%s::uuid, target), 'manual'
                FROM unnest(%s::uuid[]) AS targets(target)
                ON CONFLICT (repository_id, node_a_id, node_b_id) DO NOTHING
                """,
                (rid, reconnect_to, reconnect_to, targets),
            )
            reconnected = targets

    affected = set(current["neighbors"])
    if reconnect_to:
        affected.add(reconnect_to)
    _bump_nodes(conn, rid, actor["id"], affected)
    conn.execute("DELETE FROM nodes WHERE repository_id = %s AND id = %s", (rid, current["id"]))

    new_home = repo["home_node_id"]
    if repo["home_node_id"] == current["id"]:
        if reconnect_to:
            new_home = reconnect_to
        else:
            fallback = conn.execute(
                "SELECT id::text FROM nodes WHERE repository_id = %s ORDER BY normalized_name, id LIMIT 1",
                (rid,),
            ).fetchone()
            new_home = fallback["id"] if fallback else None
        conn.execute("UPDATE repositories SET home_node_id = %s WHERE id = %s", (new_home, rid))

    conn.execute("UPDATE repositories SET version = version + 1, updated_at = now() WHERE id = %s", (rid,))
    cache.invalidate_repo(rid)
    return {"reconnected_neighbors": reconnected, "home_node_id": new_home}


def unlink_edges(conn, actor: dict, repo_id: str, data: dict) -> dict:
    repo = get_repo_for_write(conn, repo_id, actor)
    rid = repo["id"]
    scope = data.get("scope")
    if scope == "node":
        nid = parse_uuid(data.get("node_id"), "Node ID")
        _fetch_node(conn, rid, nid)
        rows = conn.execute(
            """
            DELETE FROM edges WHERE repository_id = %s AND (node_a_id = %s OR node_b_id = %s)
            RETURNING node_a_id::text, node_b_id::text
            """,
            (rid, nid, nid),
        ).fetchall()
    elif scope == "category":
        cat_name = validate_text(data.get("category"), field_name="Phân loại", required=True)
        cat = conn.execute(
            "SELECT id::text FROM categories WHERE repository_id = %s AND normalized_name = %s",
            (rid, normalize_text(cat_name)),
        ).fetchone()
        if cat is None:
            raise AppError(404, "not_found", "Không tìm thấy phân loại trong kho.")
        rows = conn.execute(
            """
            DELETE FROM edges e
            WHERE e.repository_id = %s AND (
                EXISTS (SELECT 1 FROM node_categories nc WHERE nc.node_id = e.node_a_id AND nc.category_id = %s)
                OR EXISTS (SELECT 1 FROM node_categories nc WHERE nc.node_id = e.node_b_id AND nc.category_id = %s)
            )
            RETURNING e.node_a_id::text, e.node_b_id::text
            """,
            (rid, cat["id"], cat["id"]),
        ).fetchall()
    elif scope == "all":
        rows = conn.execute(
            "DELETE FROM edges WHERE repository_id = %s RETURNING node_a_id::text, node_b_id::text",
            (rid,),
        ).fetchall()
    else:
        raise AppError(400, "validation_error", "Phạm vi hủy liên kết phải là node, category hoặc all.")

    affected = set()
    for row in rows:
        affected.add(row["node_a_id"])
        affected.add(row["node_b_id"])
    _bump_nodes(conn, rid, actor["id"], affected)
    if rows:
        conn.execute("UPDATE repositories SET version = version + 1, updated_at = now() WHERE id = %s", (rid,))
        cache.invalidate_repo(rid)
    return {"removed_edges": len(rows)}


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def search_nodes(conn, actor: dict | None, repo_id: str, q: str, *, limit: int = 50) -> list[dict]:
    repo = get_repo_for_read(conn, repo_id, actor)
    rid = repo["id"]
    limit = max(1, min(int(limit), 200))
    norm_q = normalize_text(q or "")
    if not norm_q:
        rows = conn.execute(
            _NODES_SELECT + " ORDER BY n.normalized_name, n.id LIMIT %s",
            (rid, limit),
        ).fetchall()
        return [dict(r) for r in rows]

    escaped = _escape_like(norm_q)
    pattern = f"%{escaped}%"
    prefix_pattern = f"{escaped}%"
    rows = conn.execute(
        _NODES_SELECT
        + """
        AND (
            n.normalized_name LIKE %s ESCAPE '\\'
            OR lower(coalesce(n.brief, '')) LIKE %s ESCAPE '\\'
            OR EXISTS (
                SELECT 1 FROM node_aliases a
                WHERE a.node_id = n.id AND a.normalized_alias LIKE %s ESCAPE '\\'
            )
            OR EXISTS (
                SELECT 1 FROM node_categories nc
                JOIN categories c ON c.id = nc.category_id
                WHERE nc.node_id = n.id AND c.normalized_name LIKE %s ESCAPE '\\'
            )
        )
        ORDER BY (n.normalized_name = %s) DESC,
                 (n.normalized_name LIKE %s ESCAPE '\\') DESC,
                 n.normalized_name, n.id
        LIMIT %s
        """,
        (rid, pattern, pattern, pattern, pattern, norm_q, prefix_pattern, limit),
    ).fetchall()
    return [dict(r) for r in rows]


def get_node(conn, actor: dict | None, repo_id: str, node_id: str) -> dict:
    repo = get_repo_for_read(conn, repo_id, actor)
    return _fetch_node(conn, repo["id"], node_id)


def get_neighbors(conn, actor: dict | None, repo_id: str, node_id: str, *, depth: int = 1) -> dict:
    repo = get_repo_for_read(conn, repo_id, actor)
    rid = repo["id"]
    if depth not in (1, 2):
        raise AppError(400, "validation_error", "Độ sâu lân cận phải là 1 hoặc 2.")

    node = _fetch_node(conn, rid, node_id)
    nid = node["id"]
    frontier: set[str] = {nid}
    visited: set[str] = {nid}
    for _ in range(depth):
        if not frontier:
            break
        edge_rows = conn.execute(
            """
            SELECT node_a_id::text, node_b_id::text
            FROM edges
            WHERE repository_id = %s
              AND (node_a_id = ANY(%s::uuid[]) OR node_b_id = ANY(%s::uuid[]))
            """,
            (rid, list(frontier), list(frontier)),
        ).fetchall()
        next_frontier: set[str] = set()
        for row in edge_rows:
            a, b = row["node_a_id"], row["node_b_id"]
            if a in frontier and b not in visited:
                next_frontier.add(b)
            if b in frontier and a not in visited:
                next_frontier.add(a)
        visited.update(next_frontier)
        frontier = next_frontier

    neighbor_ids = sorted(visited - {nid})
    neighbors = (
        [
            dict(r)
            for r in conn.execute(
                _NODES_SELECT + " AND n.id = ANY(%s::uuid[]) ORDER BY n.normalized_name, n.id",
                (rid, neighbor_ids),
            ).fetchall()
        ]
        if neighbor_ids
        else []
    )
    all_ids = [nid, *neighbor_ids]
    edges = [
        dict(r)
        for r in conn.execute(
            """
            SELECT id::text, node_a_id::text, node_b_id::text, source
            FROM edges
            WHERE repository_id = %s
              AND node_a_id = ANY(%s::uuid[])
              AND node_b_id = ANY(%s::uuid[])
            ORDER BY created_at
            """,
            (rid, all_ids, all_ids),
        ).fetchall()
    ]
    return {"node": node, "neighbors": neighbors, "edges": edges}


def list_categories(conn, actor: dict | None, repo_id: str) -> list[dict]:
    repo = get_repo_for_read(conn, repo_id, actor)
    rows = conn.execute(
        """
        SELECT c.id::text, c.name, c.color,
               (SELECT count(*) FROM node_categories nc WHERE nc.category_id = c.id) AS node_count
        FROM categories c
        WHERE c.repository_id = %s
        ORDER BY c.normalized_name, c.id
        """,
        (repo["id"],),
    ).fetchall()
    return [dict(r) for r in rows]


def get_graph_context(conn, actor: dict | None, repo_id: str, *, query: str = "", limit: int = 20) -> dict:
    repo = get_repo_for_read(conn, repo_id, actor)
    rid = repo["id"]
    limit = max(1, min(int(limit), 100))

    node_count = conn.execute("SELECT count(*) AS n FROM nodes WHERE repository_id = %s", (rid,)).fetchone()["n"]
    edge_count = conn.execute("SELECT count(*) AS n FROM edges WHERE repository_id = %s", (rid,)).fetchone()["n"]
    categories = list_categories(conn, actor, rid)
    matched_nodes = search_nodes(conn, actor, rid, query, limit=limit)

    matched_ids = [n["id"] for n in matched_nodes]
    edges = (
        [
            dict(r)
            for r in conn.execute(
                """
                SELECT id::text, node_a_id::text, node_b_id::text, source
                FROM edges
                WHERE repository_id = %s
                  AND node_a_id = ANY(%s::uuid[])
                  AND node_b_id = ANY(%s::uuid[])
                ORDER BY created_at
                """,
                (rid, matched_ids, matched_ids),
            ).fetchall()
        ]
        if matched_ids
        else []
    )
    return {
        "repository": {
            "id": repo["id"],
            "name": repo["name"],
            "description": repo["description"],
            "visibility": repo["visibility"],
            "home_node_id": repo["home_node_id"],
            "version": repo["version"],
        },
        "node_count": node_count,
        "edge_count": edge_count,
        "categories": categories,
        "matched_nodes": matched_nodes,
        "edges": edges,
    }


def _validate_category_color(raw: object) -> str | None:
    if raw is None:
        return None
    color = validate_text(raw, field_name="Màu phân loại", max_len=32).strip()
    return color or None


def create_category(conn, actor: dict, repo_id: str, data: dict) -> dict:
    repo = get_repo_for_write(conn, repo_id, actor)
    rid = repo["id"]
    name = validate_text(data.get("name"), field_name="Tên phân loại", required=True, max_len=80)
    color = _validate_category_color(data.get("color"))
    try:
        row = conn.execute(
            """
            INSERT INTO categories (repository_id, name, normalized_name, color)
            VALUES (%s, %s, %s, %s)
            RETURNING id::text, name, color
            """,
            (rid, name, normalize_text(name), color),
        ).fetchone()
    except UniqueViolation:
        raise AppError(409, "conflict", "Phân loại đã tồn tại trong kho.") from None

    conn.execute("UPDATE repositories SET version = version + 1, updated_at = now() WHERE id = %s", (rid,))
    cache.invalidate_repo(rid)
    return {**dict(row), "node_count": 0}


def update_category(conn, actor: dict, repo_id: str, category_id: str, data: dict) -> dict:
    repo = get_repo_for_write(conn, repo_id, actor)
    rid = repo["id"]
    cid = parse_uuid(category_id, "Category ID")
    current = conn.execute(
        "SELECT id::text, name, color FROM categories WHERE repository_id = %s AND id = %s FOR UPDATE",
        (rid, cid),
    ).fetchone()
    if current is None:
        raise AppError(404, "not_found", "Không tìm thấy phân loại trong kho.")

    name = validate_text(data.get("name", current["name"]), field_name="Tên phân loại", required=True, max_len=80)
    color = _validate_category_color(data["color"]) if "color" in data else current["color"]
    try:
        conn.execute(
            """
            UPDATE categories
            SET name = %s, normalized_name = %s, color = %s
            WHERE repository_id = %s AND id = %s
            """,
            (name, normalize_text(name), color, rid, cid),
        )
    except UniqueViolation:
        raise AppError(409, "conflict", "Phân loại đã tồn tại trong kho.") from None

    node_count = conn.execute(
        "SELECT count(*) AS n FROM node_categories WHERE repository_id = %s AND category_id = %s",
        (rid, cid),
    ).fetchone()["n"]
    conn.execute("UPDATE repositories SET version = version + 1, updated_at = now() WHERE id = %s", (rid,))
    cache.invalidate_repo(rid)
    return {"id": cid, "name": name, "color": color, "node_count": node_count}


def delete_category(conn, actor: dict, repo_id: str, category_id: str) -> dict:
    repo = get_repo_for_write(conn, repo_id, actor)
    rid = repo["id"]
    cid = parse_uuid(category_id, "Category ID")
    current = conn.execute(
        "SELECT id::text, name FROM categories WHERE repository_id = %s AND id = %s FOR UPDATE",
        (rid, cid),
    ).fetchone()
    if current is None:
        raise AppError(404, "not_found", "Không tìm thấy phân loại trong kho.")

    unlinked = conn.execute(
        "DELETE FROM node_categories WHERE repository_id = %s AND category_id = %s RETURNING node_id::text",
        (rid, cid),
    ).fetchall()
    conn.execute("DELETE FROM categories WHERE repository_id = %s AND id = %s", (rid, cid))
    conn.execute("UPDATE repositories SET version = version + 1, updated_at = now() WHERE id = %s", (rid,))
    cache.invalidate_repo(rid)
    return {"deleted": True, "id": cid, "unlinked_nodes": len(unlinked)}


def delete_nodes_by_category(
    conn,
    actor: dict,
    repo_id: str,
    category_name: str,
    *,
    dry_run: bool = False,
) -> dict:
    repo = get_repo_for_write(conn, repo_id, actor)
    rid = repo["id"]
    cat_label = validate_text(category_name, field_name="Phân loại", required=True, max_len=80)
    cat = conn.execute(
        "SELECT id::text, name FROM categories WHERE repository_id = %s AND normalized_name = %s",
        (rid, normalize_text(cat_label)),
    ).fetchone()
    if cat is None:
        raise AppError(404, "not_found", "Không tìm thấy phân loại trong kho.")

    node_rows = conn.execute(
        """
        SELECT n.id::text, n.name
        FROM nodes n
        JOIN node_categories nc ON nc.node_id = n.id
        WHERE n.repository_id = %s AND nc.category_id = %s
        ORDER BY n.normalized_name, n.id
        """,
        (rid, cat["id"]),
    ).fetchall()
    node_ids = [r["id"] for r in node_rows]
    node_names = [r["name"] for r in node_rows]

    edge_count = 0
    external_neighbors: set[str] = set()
    if node_ids:
        edge_rows = conn.execute(
            """
            SELECT node_a_id::text, node_b_id::text
            FROM edges
            WHERE repository_id = %s
              AND (node_a_id = ANY(%s::uuid[]) OR node_b_id = ANY(%s::uuid[]))
            """,
            (rid, node_ids, node_ids),
        ).fetchall()
        edge_count = len(edge_rows)
        node_id_set = set(node_ids)
        for row in edge_rows:
            if row["node_a_id"] not in node_id_set:
                external_neighbors.add(row["node_a_id"])
            if row["node_b_id"] not in node_id_set:
                external_neighbors.add(row["node_b_id"])

    if dry_run:
        return {
            "dry_run": True,
            "category": cat["name"],
            "node_count": len(node_ids),
            "edge_count": edge_count,
            "node_names": node_names,
        }

    new_home = repo["home_node_id"]
    if node_ids:
        _bump_nodes(conn, rid, actor["id"], external_neighbors)
        conn.execute(
            "DELETE FROM nodes WHERE repository_id = %s AND id = ANY(%s::uuid[])",
            (rid, node_ids),
        )
        if repo["home_node_id"] in node_ids:
            fallback = conn.execute(
                "SELECT id::text FROM nodes WHERE repository_id = %s ORDER BY normalized_name, id LIMIT 1",
                (rid,),
            ).fetchone()
            new_home = fallback["id"] if fallback else None
            conn.execute("UPDATE repositories SET home_node_id = %s WHERE id = %s", (new_home, rid))
        conn.execute("UPDATE repositories SET version = version + 1, updated_at = now() WHERE id = %s", (rid,))
        cache.invalidate_repo(rid)

    return {
        "dry_run": False,
        "category": cat["name"],
        "node_count": len(node_ids),
        "edge_count": edge_count,
        "node_names": node_names,
        "deleted_nodes": len(node_ids),
        "deleted_edges": edge_count,
        "home_node_id": new_home,
    }
