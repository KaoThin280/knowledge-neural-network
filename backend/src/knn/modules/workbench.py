"""Transactional application services for the single-user local workbench."""

import os
import re
import unicodedata
from uuid import UUID

from psycopg.errors import UniqueViolation


# Configurable local workbench identity and node quota (default matches BR-02).
LOCAL_USER = "6a65eea7-4f34-438d-b383-ee6ce4aa7657"
NODE_QUOTA = int(os.environ.get("KNN_NODE_QUOTA", "50"))


class WorkbenchError(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message
        super().__init__(message)


def _uuid(value):
    try:
        return str(UUID(str(value)))
    except (ValueError, AttributeError):
        raise WorkbenchError(400, "ID không hợp lệ.") from None


def _text(value, *, required=False):
    if not isinstance(value, str) or "\0" in value:
        raise WorkbenchError(400, "Nội dung phải là văn bản hợp lệ.")
    if required:
        value = value.strip()
        if not value:
            raise WorkbenchError(400, "Tên không được để trống.")
    return value


def _normalized(name):
    return unicodedata.normalize("NFC", name.strip().casefold())


def _visibility(value):
    if value not in ("private", "public"):
        raise WorkbenchError(400, "Chọn chế độ private hoặc public.")
    return value


def _check_version(current, data):
    version = data.get("version")
    if type(version) is not int or version < 1:
        raise WorkbenchError(400, "Thiếu phiên bản hợp lệ.")
    if version != current["version"]:
        raise WorkbenchError(409, "Dữ liệu đã thay đổi. Tải lại rồi thử lại.")


_REPOS = """
    SELECT r.id::text, r.name, r.description, r.visibility, r.version, r.is_sample,
           r.home_node_id::text, (r.owner_id = %s AND NOT r.is_sample) AS editable,
           (SELECT count(*) FROM nodes n WHERE n.repository_id = r.id) AS node_count
    FROM repositories r WHERE (r.owner_id = %s OR r.visibility = 'public')
"""

_NODES = """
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


def list_repos(conn):
    return conn.execute(_REPOS + " ORDER BY editable DESC, r.name, r.id", (LOCAL_USER, LOCAL_USER)).fetchall()


def _repo(conn, rid, *, write=False):
    lock = " FOR UPDATE OF r" if write else " FOR SHARE OF r"
    row = conn.execute(_REPOS + " AND r.id = %s" + lock, (LOCAL_USER, LOCAL_USER, _uuid(rid))).fetchone()
    if row is None:
        raise WorkbenchError(404, "Không tìm thấy kho.")
    if write and not row["editable"]:
        raise WorkbenchError(403, "Bạn chỉ có quyền xem kho này.")
    return row


def get_repo(conn, rid):
    repo = _repo(conn, rid)
    repo["nodes"] = conn.execute(_NODES + " ORDER BY n.normalized_name, n.id", (rid,)).fetchall()
    return repo


def create_repo(conn, data):
    name = _text(data.get("name"), required=True)
    desc = _text(data.get("description", ""))
    visibility = _visibility(data.get("visibility", "private"))
    conn.execute("""
        INSERT INTO users (id, email, password_hash, role, status)
        VALUES (%s, 'workbench@local.invalid', '!', 'user', 'disabled') ON CONFLICT (id) DO NOTHING
    """, (LOCAL_USER,))
    # Lock owner row before enforcing the 1-repository quota (BR-01).
    conn.execute("SELECT id FROM users WHERE id = %s FOR UPDATE", (LOCAL_USER,))
    if conn.execute("SELECT id FROM repositories WHERE owner_id = %s LIMIT 1", (LOCAL_USER,)).fetchone():
        raise WorkbenchError(409, "Tài khoản thử đã có một kho.")
    row = conn.execute("""
        INSERT INTO repositories (owner_id, name, description, visibility) VALUES (%s, %s, %s, %s)
        RETURNING id
    """, (LOCAL_USER, name, desc, visibility)).fetchone()
    return _repo(conn, row["id"])


def update_repo(conn, rid, data):
    current = _repo(conn, rid, write=True)
    _check_version(current, data)
    home = data.get("home_node_id", current["home_node_id"])
    if home is not None:
        home = _uuid(home)
        if not conn.execute("SELECT id FROM nodes WHERE repository_id = %s AND id = %s", (rid, home)).fetchone():
            raise WorkbenchError(400, "Home Node phải thuộc kho đang mở.")
    conn.execute("""
        UPDATE repositories SET name = %s, description = %s, visibility = %s, home_node_id = %s,
            version = version + 1, updated_at = now() WHERE id = %s
    """, (_text(data.get("name", current["name"]), required=True),
          _text(data.get("description", current["description"])),
          _visibility(data.get("visibility", current["visibility"])), home, rid))
    return _repo(conn, rid)


def delete_repo(conn, rid, data):
    current = _repo(conn, rid, write=True)
    _check_version(current, data)
    conn.execute("DELETE FROM repositories WHERE id = %s", (rid,))
    return {}


def _node(conn, rid, nid):
    row = conn.execute(_NODES + " AND n.id = %s", (rid, _uuid(nid))).fetchone()
    if row is None:
        raise WorkbenchError(404, "Không tìm thấy Node trong kho.")
    return row


def _set_aliases(conn, nid, aliases):
    if not isinstance(aliases, list):
        raise WorkbenchError(400, "Tên gọi khác phải là một danh sách.")
    unique_aliases = {}
    for item in aliases:
        label = _text(item).strip()
        if label:
            unique_aliases.setdefault(_normalized(label), label)
    conn.execute("DELETE FROM node_aliases WHERE node_id = %s", (nid,))
    for norm, label in unique_aliases.items():
        conn.execute(
            "INSERT INTO node_aliases (node_id, alias, normalized_alias) VALUES (%s, %s, %s)",
            (nid, label, norm),
        )


def _set_sections(conn, nid, sections):
    if not isinstance(sections, list):
        raise WorkbenchError(400, "Nội dung phụ phải là một danh sách.")
    cleaned = []
    for item in sections:
        if not isinstance(item, dict):
            raise WorkbenchError(400, "Mỗi phần nội dung phụ phải là một đối tượng.")
        title = _text(item.get("title", "")).strip()
        content = _text(item.get("content", ""))
        if title or content.strip():
            cleaned.append((title or None, content))
    conn.execute("DELETE FROM node_sections WHERE node_id = %s", (nid,))
    for position, (title, content) in enumerate(cleaned):
        conn.execute(
            "INSERT INTO node_sections (node_id, position, title, content) VALUES (%s, %s, %s, %s)",
            (nid, position, title, content),
        )


def _set_categories(conn, rid, nid, names):
    if not isinstance(names, list):
        raise WorkbenchError(400, "Danh mục phải là một danh sách.")
    categories = {}
    for name in names:
        label = _text(name).strip()
        if label:
            categories.setdefault(_normalized(label), label)
    conn.execute("DELETE FROM node_categories WHERE node_id = %s", (nid,))
    for index, (key, label) in enumerate(categories.items()):
        conn.execute("""
            INSERT INTO categories (repository_id, name, normalized_name) VALUES (%s, %s, %s)
            ON CONFLICT (repository_id, normalized_name) DO NOTHING
        """, (rid, label, key))
        conn.execute("""
            INSERT INTO node_categories (repository_id, node_id, category_id, is_primary)
            SELECT repository_id, %s, id, %s FROM categories WHERE repository_id = %s AND normalized_name = %s
        """, (nid, index == 0, rid, key))


def _bump_neighbors(conn, rid, ids):
    if ids:
        conn.execute("""
            UPDATE nodes SET version = version + 1, updated_at = now(), updated_by = %s
            WHERE repository_id = %s AND id = ANY(%s::uuid[])
        """, (LOCAL_USER, rid, list(ids)))


def _set_neighbors(conn, rid, nid, old, values):
    if not isinstance(values, list):
        raise WorkbenchError(400, "Liên kết phải là một danh sách ID.")
    neighbors = {_uuid(value) for value in values}
    if nid in neighbors:
        raise WorkbenchError(400, "Node không thể tự liên kết.")
    added = neighbors - old
    removed = old - neighbors
    if added:
        found = conn.execute("SELECT count(*) AS n FROM nodes WHERE repository_id = %s AND id = ANY(%s::uuid[])",
                             (rid, list(added))).fetchone()
        if found["n"] != len(added):
            raise WorkbenchError(400, "Mọi Node liên kết phải thuộc cùng kho.")
        conn.execute("""
            INSERT INTO edges (repository_id, node_a_id, node_b_id, source)
            SELECT %s, least(%s::uuid, target), greatest(%s::uuid, target), 'manual'
            FROM unnest(%s::uuid[]) AS targets(target)
            ON CONFLICT (repository_id, node_a_id, node_b_id) DO NOTHING
        """, (rid, nid, nid, list(added)))
    if removed:
        conn.execute("""
            DELETE FROM edges WHERE repository_id = %s AND
                ((node_a_id = %s AND node_b_id = ANY(%s::uuid[])) OR
                 (node_b_id = %s AND node_a_id = ANY(%s::uuid[])))
        """, (rid, nid, list(removed), nid, list(removed)))
    _bump_neighbors(conn, rid, added | removed)


def _match_term_in_text(term, text):
    # Word-boundary matching that preserves technical tokens like C++, C#, .NET, Node.js.
    pattern = r"(?<!\w)" + re.escape(term) + r"(?!\w)"
    return re.search(pattern, text) is not None


def _run_auto_link(conn, rid, nid, description):
    """Scan main description for other nodes' names/aliases and add non-ambiguous auto edges (BR-08..10)."""
    norm_text = _normalized(description or "")
    if not norm_text:
        return [], []
    other_nodes = conn.execute(
        "SELECT id::text, name, normalized_name FROM nodes WHERE repository_id = %s AND id <> %s",
        (rid, nid),
    ).fetchall()
    alias_rows = conn.execute("""
        SELECT a.node_id::text, a.normalized_alias, n.name
        FROM node_aliases a JOIN nodes n ON a.node_id = n.id
        WHERE n.repository_id = %s AND n.id <> %s
    """, (rid, nid)).fetchall()

    term_targets = {}
    node_names = {}
    for row in other_nodes:
        node_names[row["id"]] = row["name"]
        term_targets.setdefault(row["normalized_name"], set()).add(row["id"])
    for row in alias_rows:
        node_names[row["node_id"]] = row["name"]
        term_targets.setdefault(row["normalized_alias"], set()).add(row["node_id"])

    existing = {
        row["other_id"]
        for row in conn.execute("""
            SELECT (CASE WHEN node_a_id = %s THEN node_b_id ELSE node_a_id END)::text AS other_id
            FROM edges WHERE repository_id = %s AND (node_a_id = %s OR node_b_id = %s)
        """, (nid, rid, nid, nid)).fetchall()
    }

    matched_targets = set()
    ambiguous = []
    # Match longest terms first to favor specific terms over shorter substrings.
    for term in sorted(term_targets, key=len, reverse=True):
        if not term or not _match_term_in_text(term, norm_text):
            continue
        targets = term_targets[term]
        if len(targets) == 1:
            target_id = next(iter(targets))
            if target_id not in existing:
                matched_targets.add(target_id)
        else:
            ambiguous.append({
                "term": term,
                "candidates": sorted(
                    [{"id": tid, "name": node_names[tid]} for tid in targets],
                    key=lambda item: item["name"],
                ),
            })

    if matched_targets:
        conn.execute("""
            INSERT INTO edges (repository_id, node_a_id, node_b_id, source)
            SELECT %s, least(%s::uuid, target), greatest(%s::uuid, target), 'auto'
            FROM unnest(%s::uuid[]) AS targets(target)
            ON CONFLICT (repository_id, node_a_id, node_b_id) DO NOTHING
        """, (rid, nid, nid, list(matched_targets)))
        _bump_neighbors(conn, rid, matched_targets)
    return sorted(matched_targets), ambiguous


def _node_fields(data, current):
    name = _text(data.get("name", current.get("name")), required=True)
    brief = _text(data.get("brief", current.get("brief", "")))
    description = _text(data.get("description", current.get("description", "")))
    return name, _normalized(name), brief, description


def _finish_node(conn, rid, nid, data, previous_neighbors, description):
    if "aliases" in data:
        _set_aliases(conn, nid, data["aliases"])
    if "sections" in data:
        _set_sections(conn, nid, data["sections"])
    if "categories" in data:
        _set_categories(conn, rid, nid, data["categories"])
    if "neighbors" in data:
        _set_neighbors(conn, rid, nid, set(previous_neighbors), data["neighbors"])
    auto_added, ambiguous = ([], [])
    if data.get("auto_link"):
        auto_added, ambiguous = _run_auto_link(conn, rid, nid, description)
    conn.execute("UPDATE repositories SET updated_at = now(), version = version + 1 WHERE id = %s", (rid,))
    result = _node(conn, rid, nid)
    if data.get("auto_link"):
        result["auto_linked"] = auto_added
        result["ambiguous_links"] = ambiguous
    return result


def create_node(conn, rid, data):
    _repo(conn, rid, write=True)
    count = conn.execute("SELECT count(*) AS n FROM nodes WHERE repository_id = %s", (rid,)).fetchone()["n"]
    if count >= NODE_QUOTA:
        raise WorkbenchError(409, f"Mỗi kho chứa tối đa {NODE_QUOTA} Node.")
    fields = _node_fields(data, {})
    try:
        node = conn.execute("""
            INSERT INTO nodes (repository_id, name, normalized_name, brief, description, created_by, updated_by)
            VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id::text
        """, (rid, *fields, LOCAL_USER, LOCAL_USER)).fetchone()
    except UniqueViolation:
        raise WorkbenchError(409, "Tên Node đã tồn tại trong kho.") from None
    if count == 0:
        conn.execute("UPDATE repositories SET home_node_id = %s WHERE id = %s", (node["id"], rid))
    return _finish_node(conn, rid, node["id"], data, [], fields[3])


def update_node(conn, rid, nid, data):
    _repo(conn, rid, write=True)
    current = _node(conn, rid, nid)
    _check_version(current, data)
    fields = _node_fields(data, current)
    try:
        conn.execute("""
            UPDATE nodes SET name = %s, normalized_name = %s, brief = %s, description = %s,
                updated_at = now(), updated_by = %s, version = version + 1 WHERE repository_id = %s AND id = %s
        """, (*fields, LOCAL_USER, rid, nid))
    except UniqueViolation:
        raise WorkbenchError(409, "Tên Node đã tồn tại trong kho.") from None
    return _finish_node(conn, rid, current["id"], data, current["neighbors"], fields[3])


def auto_link_node(conn, rid, nid):
    _repo(conn, rid, write=True)
    current = _node(conn, rid, nid)
    added, ambiguous = _run_auto_link(conn, rid, nid, current["description"])
    if added:
        conn.execute(
            "UPDATE nodes SET version = version + 1, updated_at = now(), updated_by = %s WHERE repository_id = %s AND id = %s",
            (LOCAL_USER, rid, nid),
        )
        conn.execute("UPDATE repositories SET version = version + 1, updated_at = now() WHERE id = %s", (rid,))
    return {"node": _node(conn, rid, nid), "added_neighbors": added, "ambiguous_links": ambiguous}


def delete_node(conn, rid, nid, data):
    repo = _repo(conn, rid, write=True)
    current = _node(conn, rid, nid)
    _check_version(current, data)
    reconnect_to = data.get("reconnect_to")
    reconnected = []
    if reconnect_to is not None:
        reconnect_to = _uuid(reconnect_to)
        if reconnect_to == nid:
            raise WorkbenchError(400, "Node nhận liên kết phải khác Node đang xóa.")
        if not conn.execute("SELECT id FROM nodes WHERE repository_id = %s AND id = %s", (rid, reconnect_to)).fetchone():
            raise WorkbenchError(400, "Node nhận liên kết phải thuộc cùng kho.")
        # Reconnect all former neighbors (except target itself) atomically before deleting node (BR-11).
        targets = [nb for nb in current["neighbors"] if nb != reconnect_to]
        if targets:
            conn.execute("""
                INSERT INTO edges (repository_id, node_a_id, node_b_id, source)
                SELECT %s, least(%s::uuid, target), greatest(%s::uuid, target), 'manual'
                FROM unnest(%s::uuid[]) AS targets(target)
                ON CONFLICT (repository_id, node_a_id, node_b_id) DO NOTHING
            """, (rid, reconnect_to, reconnect_to, targets))
            reconnected = targets
    affected = set(current["neighbors"])
    if reconnect_to:
        affected.add(reconnect_to)
    _bump_neighbors(conn, rid, affected)
    conn.execute("DELETE FROM nodes WHERE repository_id = %s AND id = %s", (rid, nid))

    # Reassign Home Node deterministically if the deleted node was Home Node (BR-13).
    new_home = repo["home_node_id"]
    if repo["home_node_id"] == nid:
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
    return {"reconnected_neighbors": reconnected, "home_node_id": new_home}


def unlink_edges(conn, rid, data):
    """Remove edges by node, category (at least one endpoint in category), or entire repo (BR-12)."""
    _repo(conn, rid, write=True)
    scope = data.get("scope")
    if scope == "node":
        nid = _uuid(data.get("node_id"))
        _node(conn, rid, nid)
        rows = conn.execute("""
            DELETE FROM edges WHERE repository_id = %s AND (node_a_id = %s OR node_b_id = %s)
            RETURNING node_a_id::text, node_b_id::text
        """, (rid, nid, nid)).fetchall()
    elif scope == "category":
        cat_name = _text(data.get("category"), required=True)
        norm_cat = _normalized(cat_name)
        cat = conn.execute(
            "SELECT id::text FROM categories WHERE repository_id = %s AND normalized_name = %s",
            (rid, norm_cat),
        ).fetchone()
        if cat is None:
            raise WorkbenchError(404, "Không tìm thấy phân loại trong kho.")
        rows = conn.execute("""
            DELETE FROM edges e
            WHERE e.repository_id = %s AND (
                EXISTS (SELECT 1 FROM node_categories nc WHERE nc.node_id = e.node_a_id AND nc.category_id = %s)
                OR EXISTS (SELECT 1 FROM node_categories nc WHERE nc.node_id = e.node_b_id AND nc.category_id = %s)
            )
            RETURNING e.node_a_id::text, e.node_b_id::text
        """, (rid, cat["id"], cat["id"])).fetchall()
    elif scope == "all":
        rows = conn.execute(
            "DELETE FROM edges WHERE repository_id = %s RETURNING node_a_id::text, node_b_id::text",
            (rid,),
        ).fetchall()
    else:
        raise WorkbenchError(400, "Phạm vi hủy liên kết phải là node, category hoặc all.")

    affected = set()
    for row in rows:
        affected.add(row["node_a_id"])
        affected.add(row["node_b_id"])
    _bump_neighbors(conn, rid, affected)
    if rows:
        conn.execute("UPDATE repositories SET version = version + 1, updated_at = now() WHERE id = %s", (rid,))
    return {"removed_edges": len(rows)}
