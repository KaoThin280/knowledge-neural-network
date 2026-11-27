"""Repositories module: ownership, visibility, quota policy, and public community listing."""

from knn.core.config import settings
from knn.core.errors import AppError
from knn.core.normalization import parse_uuid, validate_text
from knn.infrastructure.cache.redis_cache import cache

_REPO_SELECT = """
    SELECT r.id::text, r.owner_id::text, r.name, r.description, r.visibility,
           r.is_sample, r.home_node_id::text, r.version, r.created_at, r.updated_at,
           coalesce(p.username, 'system') AS owner_username,
           (SELECT count(*) FROM nodes n WHERE n.repository_id = r.id) AS node_count,
           (SELECT count(*) FROM repository_votes v WHERE v.repository_id = r.id AND v.value = 1) AS upvotes
    FROM repositories r
    LEFT JOIN user_profiles p ON p.user_id = r.owner_id
"""


def _validate_visibility(value: object) -> str:
    if value not in ("private", "public"):
        raise AppError(400, "validation_error", "Chế độ hiển thị phải là private hoặc public.")
    return value


def _check_version(current: dict, data: dict) -> None:
    version = data.get("version")
    if type(version) is not int or version < 1:
        raise AppError(400, "validation_error", "Thiếu phiên bản hợp lệ.")
    if version != current["version"]:
        raise AppError(409, "conflict", "Dữ liệu kho đã thay đổi. Tải lại rồi thử lại.")


def _is_admin(actor: dict | None) -> bool:
    return bool(actor and actor.get("role") in ("admin", "system_admin"))


def _can_edit(row: dict, actor: dict | None) -> bool:
    # Owners edit their own repos; admins manage and edit all sample repos (is_sample=true).
    if not actor:
        return False
    return row["owner_id"] == actor["id"] or (bool(row.get("is_sample")) and _is_admin(actor))


def _apply_vote_metrics(item: dict) -> dict:
    item["upvotes"] = int(item.get("upvotes") or 0)
    return item


def _decorate(row: dict, actor: dict | None) -> dict:
    item = _apply_vote_metrics(dict(row))
    item["editable"] = _can_edit(item, actor)
    return item


def get_repo_for_read(conn, repo_id: str, actor: dict | None, *, lock_share: bool = False) -> dict:
    rid = parse_uuid(repo_id, "Repository ID")
    suffix = " FOR SHARE OF r" if lock_share else ""
    row = conn.execute(_REPO_SELECT + " WHERE r.id = %s" + suffix, (rid,)).fetchone()
    if row is None:
        raise AppError(404, "not_found", "Không tìm thấy kho tri thức.")
    if row["visibility"] != "public" and not _can_edit(row, actor):
        raise AppError(404, "not_found", "Không tìm thấy kho tri thức.")
    return _decorate(row, actor)


def get_repo_for_write(conn, repo_id: str, actor: dict) -> dict:
    rid = parse_uuid(repo_id, "Repository ID")
    row = conn.execute(_REPO_SELECT + " WHERE r.id = %s FOR UPDATE OF r", (rid,)).fetchone()
    if row is None:
        raise AppError(404, "not_found", "Không tìm thấy kho tri thức.")
    if not _can_edit(row, actor):
        if row["visibility"] == "public":
            raise AppError(403, "forbidden", "Kho công khai của người khác chỉ cho phép xem.")
        raise AppError(404, "not_found", "Không tìm thấy kho tri thức.")
    return _decorate(row, actor)


def list_my_repos(conn, actor: dict) -> list[dict]:
    if _is_admin(actor):
        rows = conn.execute(
            _REPO_SELECT + " WHERE r.owner_id = %s OR r.is_sample = true ORDER BY r.is_sample DESC, r.updated_at DESC, r.id",
            (actor["id"],),
        ).fetchall()
    else:
        rows = conn.execute(
            _REPO_SELECT + " WHERE r.owner_id = %s ORDER BY r.updated_at DESC, r.id",
            (actor["id"],),
        ).fetchall()
    return [_decorate(row, actor) for row in rows]


def list_public_repos(conn, *, q: str = "", limit: int = 50, offset: int = 0) -> dict:
    limit = max(1, min(limit, 100))
    offset = max(0, offset)
    search = q.strip()
    cache_key = f"knn:community:q={search.lower()}:l={limit}:o={offset}"
    cached = cache.get_json(cache_key)
    if cached is not None:
        return {**cached, "cache_hit": True}

    if search:
        like = f"%{search}%"
        rows = conn.execute(
            _REPO_SELECT
            + " WHERE r.visibility = 'public' AND (r.name ILIKE %s OR r.description ILIKE %s OR coalesce(p.username,'') ILIKE %s)"
            + " ORDER BY r.is_sample DESC, r.updated_at DESC LIMIT %s OFFSET %s",
            (like, like, like, limit, offset),
        ).fetchall()
        total = conn.execute(
            """
            SELECT count(*) AS n FROM repositories r
            LEFT JOIN user_profiles p ON p.user_id = r.owner_id
            WHERE r.visibility = 'public' AND (r.name ILIKE %s OR r.description ILIKE %s OR coalesce(p.username,'') ILIKE %s)
            """,
            (like, like, like),
        ).fetchone()["n"]
    else:
        rows = conn.execute(
            _REPO_SELECT
            + " WHERE r.visibility = 'public' ORDER BY r.is_sample DESC, r.updated_at DESC LIMIT %s OFFSET %s",
            (limit, offset),
        ).fetchall()
        total = conn.execute("SELECT count(*) AS n FROM repositories WHERE visibility = 'public'").fetchone()["n"]

    items = [{**_apply_vote_metrics(dict(row)), "editable": False} for row in rows]
    payload = {"items": items, "total": total, "limit": limit, "offset": offset}
    cache.set_json(cache_key, payload)
    return {**payload, "cache_hit": False}


def create_repo(conn, actor: dict, data: dict, *, is_sample: bool = False) -> dict:
    name = validate_text(data.get("name"), field_name="Tên kho", required=True, max_len=120)
    description = validate_text(data.get("description", ""), field_name="Mô tả kho", max_len=2000)
    visibility = _validate_visibility(data.get("visibility", "private"))

    # Lock owner row before enforcing BR-01 quota inside the same transaction.
    conn.execute("SELECT id FROM users WHERE id = %s FOR UPDATE", (actor["id"],))
    if actor["role"] not in ("admin", "system_admin"):
        existing_count = conn.execute(
            "SELECT count(*) AS n FROM repositories WHERE owner_id = %s",
            (actor["id"],),
        ).fetchone()["n"]
        if existing_count >= settings.user_repo_quota:
            raise AppError(409, "conflict", f"Tài khoản thường chỉ được tạo tối đa {settings.user_repo_quota} kho tri thức.")
        is_sample = False

    row = conn.execute(
        """
        INSERT INTO repositories (owner_id, name, description, visibility, is_sample)
        VALUES (%s, %s, %s, %s, %s) RETURNING id::text
        """,
        (actor["id"], name, description, visibility, bool(is_sample)),
    ).fetchone()
    cache.invalidate_repo(row["id"])
    return get_repo_for_read(conn, row["id"], actor)


def update_repo(conn, actor: dict, repo_id: str, data: dict) -> dict:
    current = get_repo_for_write(conn, repo_id, actor)
    _check_version(current, data)
    name = validate_text(data.get("name", current["name"]), field_name="Tên kho", required=True, max_len=120)
    description = validate_text(data.get("description", current["description"]), field_name="Mô tả kho", max_len=2000)
    visibility = _validate_visibility(data.get("visibility", current["visibility"]))
    home_node_id = data.get("home_node_id", current["home_node_id"])
    if home_node_id is not None:
        home_node_id = parse_uuid(home_node_id, "Home Node ID")
        if not conn.execute(
            "SELECT 1 FROM nodes WHERE repository_id = %s AND id = %s",
            (current["id"], home_node_id),
        ).fetchone():
            raise AppError(400, "validation_error", "Home Node phải thuộc kho đang mở.")

    conn.execute(
        """
        UPDATE repositories
        SET name = %s, description = %s, visibility = %s, home_node_id = %s,
            version = version + 1, updated_at = now()
        WHERE id = %s
        """,
        (name, description, visibility, home_node_id, current["id"]),
    )
    cache.invalidate_repo(current["id"])
    return get_repo_for_read(conn, current["id"], actor)


def delete_repo(conn, actor: dict, repo_id: str, data: dict) -> dict:
    current = get_repo_for_write(conn, repo_id, actor)
    _check_version(current, data)
    conn.execute("DELETE FROM repositories WHERE id = %s", (current["id"],))
    cache.invalidate_repo(current["id"])
    return {"deleted": True}


def clone_repo(conn, actor: dict, repo_id: str, data: dict | None = None) -> dict:
    """Clone a readable repository (nodes, aliases, sections, categories, edges, home node) atomically."""
    payload = data or {}
    source = get_repo_for_read(conn, repo_id, actor, lock_share=True)

    # Lock owner row before enforcing BR-01 quota inside the same transaction.
    conn.execute("SELECT id FROM users WHERE id = %s FOR UPDATE", (actor["id"],))
    if not _is_admin(actor):
        existing_count = conn.execute(
            "SELECT count(*) AS n FROM repositories WHERE owner_id = %s",
            (actor["id"],),
        ).fetchone()["n"]
        if existing_count >= settings.user_repo_quota:
            raise AppError(409, "conflict", f"Tài khoản thường chỉ được tạo tối đa {settings.user_repo_quota} kho tri thức.")

    default_suffix = " (Bản sao)"
    default_name = f"{source['name'][:120 - len(default_suffix)].rstrip()}{default_suffix}"
    raw_name = payload.get("name")
    if raw_name is None or (isinstance(raw_name, str) and not raw_name.strip()):
        raw_name = default_name
    name = validate_text(raw_name, field_name="Tên kho", required=True, max_len=120)

    raw_desc = payload.get("description")
    if raw_desc is None:
        raw_desc = source["description"] or ""
    description = validate_text(raw_desc, field_name="Mô tả kho", max_len=2000)

    created_repo = conn.execute(
        """
        INSERT INTO repositories (owner_id, name, description, visibility, is_sample)
        VALUES (%s, %s, %s, 'private', false) RETURNING id::text
        """,
        (actor["id"], name, description),
    ).fetchone()
    new_rid = created_repo["id"]

    cat_map: dict[str, str] = {}
    for row in conn.execute(
        "SELECT id::text, name, normalized_name, color FROM categories WHERE repository_id = %s ORDER BY normalized_name, id",
        (source["id"],),
    ).fetchall():
        new_cat = conn.execute(
            """
            INSERT INTO categories (repository_id, name, normalized_name, color)
            VALUES (%s, %s, %s, %s) RETURNING id::text
            """,
            (new_rid, row["name"], row["normalized_name"], row["color"]),
        ).fetchone()
        cat_map[row["id"]] = new_cat["id"]

    node_map: dict[str, str] = {}
    for row in conn.execute(
        """
        SELECT id::text, name, normalized_name, brief, description
        FROM nodes WHERE repository_id = %s ORDER BY normalized_name, id
        """,
        (source["id"],),
    ).fetchall():
        new_node = conn.execute(
            """
            INSERT INTO nodes (repository_id, name, normalized_name, brief, description, created_by, updated_by)
            VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id::text
            """,
            (new_rid, row["name"], row["normalized_name"], row["brief"], row["description"], actor["id"], actor["id"]),
        ).fetchone()
        node_map[row["id"]] = new_node["id"]

    for row in conn.execute(
        """
        SELECT a.node_id::text, a.alias, a.normalized_alias
        FROM node_aliases a
        JOIN nodes n ON n.id = a.node_id
        WHERE n.repository_id = %s
        ORDER BY a.node_id, a.normalized_alias, a.id
        """,
        (source["id"],),
    ).fetchall():
        mapped_nid = node_map.get(row["node_id"])
        if mapped_nid:
            conn.execute(
                "INSERT INTO node_aliases (node_id, alias, normalized_alias) VALUES (%s, %s, %s)",
                (mapped_nid, row["alias"], row["normalized_alias"]),
            )

    for row in conn.execute(
        """
        SELECT s.node_id::text, s.position, s.title, s.content
        FROM node_sections s
        JOIN nodes n ON n.id = s.node_id
        WHERE n.repository_id = %s
        ORDER BY s.node_id, s.position
        """,
        (source["id"],),
    ).fetchall():
        mapped_nid = node_map.get(row["node_id"])
        if mapped_nid:
            conn.execute(
                "INSERT INTO node_sections (node_id, position, title, content) VALUES (%s, %s, %s, %s)",
                (mapped_nid, row["position"], row["title"], row["content"]),
            )

    for row in conn.execute(
        """
        SELECT node_id::text, category_id::text, is_primary
        FROM node_categories
        WHERE repository_id = %s
        """,
        (source["id"],),
    ).fetchall():
        mapped_nid = node_map.get(row["node_id"])
        mapped_cid = cat_map.get(row["category_id"])
        if mapped_nid and mapped_cid:
            conn.execute(
                """
                INSERT INTO node_categories (repository_id, node_id, category_id, is_primary)
                VALUES (%s, %s, %s, %s)
                """,
                (new_rid, mapped_nid, mapped_cid, row["is_primary"]),
            )

    for row in conn.execute(
        """
        SELECT node_a_id::text, node_b_id::text, source
        FROM edges
        WHERE repository_id = %s
        """,
        (source["id"],),
    ).fetchall():
        mapped_a = node_map.get(row["node_a_id"])
        mapped_b = node_map.get(row["node_b_id"])
        if mapped_a and mapped_b and mapped_a != mapped_b:
            conn.execute(
                """
                INSERT INTO edges (repository_id, node_a_id, node_b_id, source)
                VALUES (%s, least(%s::uuid, %s::uuid), greatest(%s::uuid, %s::uuid), %s)
                ON CONFLICT (repository_id, node_a_id, node_b_id) DO NOTHING
                """,
                (new_rid, mapped_a, mapped_b, mapped_a, mapped_b, row["source"]),
            )

    mapped_home = node_map.get(source["home_node_id"]) if source.get("home_node_id") else None
    if mapped_home:
        conn.execute(
            "UPDATE repositories SET home_node_id = %s WHERE id = %s",
            (mapped_home, new_rid),
        )

    cache.invalidate_repo(new_rid)
    return get_repo_for_read(conn, new_rid, actor)
