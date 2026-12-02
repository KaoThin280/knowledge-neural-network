"""Knowledge Graph module: nodes, aliases, sections, categories, hybrid directed/labeled edges, auto-link, and snapshots."""

from collections import deque
import json
import re
import unicodedata

import psycopg
from psycopg.errors import UniqueViolation

from knn.core.config import settings
from knn.core.errors import AppError
from knn.core.normalization import match_term_in_text, normalize_text, parse_uuid, validate_text
from knn.infrastructure.cache.redis_cache import cache
from knn.modules.repositories.service import get_repo_for_read, get_repo_for_write

try:
    from knn.core.audit import write_audit
except ImportError:  # pragma: no cover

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

_INLINE_NEW_RE = re.compile(r"(?:#)?\bnew\(\s*([^()\r\n]+?)\s*\)", re.IGNORECASE)
_INLINE_WIKILINK_RE = re.compile(r"\[\[\s*([^\[\]\r\n]+?)\s*\]\]")

_NODES_SELECT = """
    SELECT n.id::text, n.name, coalesce(n.brief, '') AS brief, n.description, n.version,
           COALESCE(n.metadata, '{}'::jsonb) AS metadata,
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
           ARRAY(SELECT DISTINCT (CASE WHEN e.node_a_id = n.id THEN e.node_b_id ELSE e.node_a_id END)::text
                 FROM edges e WHERE e.repository_id = n.repository_id
                 AND (e.node_a_id = n.id OR e.node_b_id = n.id) ORDER BY 1) AS neighbors
    FROM nodes n WHERE n.repository_id = %s
"""

_EDGE_SELECT_COLS = """
    id::text, node_a_id::text, node_b_id::text, source, is_directed, relation_type,
    node_a_id::text AS source_node_id, node_b_id::text AS target_node_id
"""

RELATION_TYPE_PRESETS: tuple[str, ...] = (
    "related",
    "depends_on",
    "calls",
    "writes_to",
    "reads_from",
    "enforces",
    "implements",
    "requires",
    "causes",
    "part_of",
)

_VALID_DIRECTIONS = frozenset({"both", "upstream", "downstream"})

_ALLOWED_NODE_METADATA_KEYS = frozenset(
    {"node_type", "files", "symbols", "endpoints", "commit_sha", "file_hashes", "last_synced_at"}
)
_FILE_HASH_HEX_RE = re.compile(r"^[0-9a-fA-F]{8,64}$")
_MAX_FILE_HASHES_PER_NODE = 200


def normalize_relation_type(raw: str | None, *, default: str = "related") -> str:
    """Strip and validate relation_type (1..64 chars), falling back to default when empty."""
    if raw is None:
        return default
    if not isinstance(raw, str) or "\0" in raw:
        raise AppError(400, "validation_error", "Nhãn quan hệ (relation_type) không hợp lệ.")
    cleaned = raw.strip()
    if not cleaned:
        return default
    if len(cleaned) > 64:
        raise AppError(400, "validation_error", "Nhãn quan hệ (relation_type) không được vượt quá 64 ký tự.")
    return cleaned


def _normalize_direction(direction: str | None) -> str:
    cleaned = (direction or "both").strip().lower()
    if cleaned not in _VALID_DIRECTIONS:
        raise AppError(400, "validation_error", "Hướng duyệt phải là 'both', 'upstream' hoặc 'downstream'.")
    return cleaned


def upsert_edge(
    conn,
    rid: str,
    source_id: str,
    target_id: str,
    *,
    source: str = "manual",
    is_directed: bool = False,
    relation_type: str = "related",
) -> dict | None:
    """Insert an undirected or directed labeled edge safely against partial unique indexes."""
    if str(source_id) == str(target_id):
        return None
    rel = normalize_relation_type(relation_type)
    directed = bool(is_directed)
    if directed:
        a, b = source_id, target_id
    else:
        a, b = (source_id, target_id) if str(source_id) < str(target_id) else (target_id, source_id)
    row = conn.execute(
        f"""
        INSERT INTO edges (repository_id, node_a_id, node_b_id, source, is_directed, relation_type)
        VALUES (%s, %s, %s, %s, %s, %s)
        ON CONFLICT DO NOTHING
        RETURNING {_EDGE_SELECT_COLS}
        """,
        (rid, a, b, source, directed, rel),
    ).fetchone()
    return dict(row) if row is not None else None


def _effective_node_quota() -> int:
    if settings.is_local_mode:
        from knn.core.local_config import get_local_config

        return int(get_local_config()["limits"]["max_nodes_per_repo"])
    return int(settings.node_quota)


def _normalize_code_path(raw: str) -> str:
    cleaned = raw.replace("\\", "/").strip()
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned.lstrip("/")


def normalize_node_metadata(raw: object) -> dict:
    """Validate and normalize optional node.metadata JSON object for code anchors."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise AppError(400, "validation_error", "metadata phải là đối tượng JSON.")
    unknown = sorted(set(raw.keys()) - _ALLOWED_NODE_METADATA_KEYS)
    if unknown:
        raise AppError(
            400,
            "validation_error",
            f"metadata chứa khóa không được hỗ trợ: {', '.join(unknown)}.",
        )

    cleaned: dict = {}
    if "node_type" in raw and raw["node_type"] is not None:
        nt = validate_text(raw["node_type"], field_name="metadata.node_type", max_len=80).strip()
        if nt:
            cleaned["node_type"] = nt

    if "commit_sha" in raw and raw["commit_sha"] is not None:
        sha = validate_text(raw["commit_sha"], field_name="metadata.commit_sha", max_len=64).strip()
        if sha:
            cleaned["commit_sha"] = sha

    if "last_synced_at" in raw and raw["last_synced_at"] is not None:
        synced_at = validate_text(raw["last_synced_at"], field_name="metadata.last_synced_at", max_len=40).strip()
        if synced_at:
            cleaned["last_synced_at"] = synced_at

    if "file_hashes" in raw and raw["file_hashes"] is not None:
        fh_raw = raw["file_hashes"]
        if not isinstance(fh_raw, dict):
            raise AppError(400, "validation_error", "metadata.file_hashes phải là đối tượng JSON {path: hash}.")
        if len(fh_raw) > _MAX_FILE_HASHES_PER_NODE:
            raise AppError(
                400,
                "validation_error",
                f"metadata.file_hashes tối đa {_MAX_FILE_HASHES_PER_NODE} mục mỗi Node.",
            )
        fh_clean: dict[str, str] = {}
        for k_raw, v_raw in fh_raw.items():
            path_text = validate_text(k_raw, field_name="metadata.file_hashes key", max_len=500)
            norm_path = _normalize_code_path(path_text)
            if not norm_path:
                continue
            digest_text = validate_text(v_raw, field_name="metadata.file_hashes value", max_len=64).strip()
            if not _FILE_HASH_HEX_RE.match(digest_text):
                raise AppError(
                    400,
                    "validation_error",
                    f"metadata.file_hashes['{norm_path}'] phải là chuỗi hex 8–64 ký tự.",
                )
            fh_clean[norm_path] = digest_text.lower()
        if fh_clean:
            cleaned["file_hashes"] = fh_clean

    for list_key, max_len, is_path in (
        ("files", 500, True),
        ("symbols", 240, False),
        ("endpoints", 240, False),
    ):
        if list_key not in raw or raw[list_key] is None:
            continue
        vals = raw[list_key]
        if not isinstance(vals, list):
            raise AppError(400, "validation_error", f"metadata.{list_key} phải là danh sách chuỗi.")
        items: list[str] = []
        seen: set[str] = set()
        for entry in vals:
            text = validate_text(entry, field_name=f"metadata.{list_key}", max_len=max_len)
            val = _normalize_code_path(text) if is_path else text.strip()
            if val and val not in seen:
                seen.add(val)
                items.append(val)
        if items:
            cleaned[list_key] = items

    return cleaned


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


def _extract_section_title(data: dict) -> object:
    """Resolve section title with fallback order: section_title -> title -> heading."""
    first_non_none = None
    for key in ("section_title", "title", "heading"):
        val = data.get(key)
        if isinstance(val, str) and val.strip():
            return val
        if first_non_none is None and val is not None:
            first_non_none = val
    return first_non_none


def _set_sections(conn, nid: str, sections: object) -> None:
    if not isinstance(sections, list):
        raise AppError(400, "validation_error", "Danh sách nội dung phụ không hợp lệ.")
    cleaned = []
    for item in sections:
        if not isinstance(item, dict):
            raise AppError(400, "validation_error", "Mỗi phần nội dung phụ phải là đối tượng.")
        raw_title = _extract_section_title(item)
        title = validate_text(
            raw_title if raw_title is not None else "",
            field_name="Tiêu đề phần phụ",
            max_len=160,
        ).strip()
        raw_content = item.get("content")
        content = validate_text(
            raw_content if raw_content is not None else "",
            field_name="Nội dung phụ",
            max_len=20000,
        )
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
        for target_id in added:
            upsert_edge(conn, rid, nid, target_id, source="manual", is_directed=False, relation_type="related")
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
        for target_id in matched:
            upsert_edge(conn, rid, nid, target_id, source="auto", is_directed=False, relation_type="related")
        _bump_nodes(conn, rid, actor_id, matched)
    return sorted(matched), ambiguous


def _ensure_manual_edge(conn, rid: str, nid: str, target_id: str) -> bool:
    return upsert_edge(conn, rid, nid, target_id, source="manual", is_directed=False, relation_type="related") is not None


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
            node_quota = _effective_node_quota()
            if node_quota > 0 and count >= node_quota:
                raise AppError(409, "conflict", f"Mỗi kho chứa tối đa {node_quota} Node.")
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


def build_entity_lexicon(nodes: list[dict]) -> list[dict]:
    """Build longest-match entity lexicon from node names and aliases."""
    term_map: dict[str, dict[str, dict]] = {}
    for node in nodes:
        nid = node.get("id")
        name = node.get("name") or ""
        if not nid or not name:
            continue
        raw_terms = [name, *(node.get("aliases") or [])]
        for raw_term in raw_terms:
            if not isinstance(raw_term, str):
                continue
            norm = normalize_text(raw_term)
            if not norm:
                continue
            term_map.setdefault(norm, {})[nid] = node

    lexicon: list[dict] = []
    # Sort longest-match first with deterministic tie-breaking.
    for term in sorted(term_map, key=lambda item: (-len(item), item)):
        matched_nodes = list(term_map[term].values())
        if len(matched_nodes) == 1:
            node = matched_nodes[0]
            lexicon.append(
                {
                    "term": term,
                    "node_id": node["id"],
                    "name": node["name"],
                    "brief": node.get("brief") or "",
                    "categories": list(node.get("categories") or []),
                    "ambiguous": False,
                    "candidates": [],
                }
            )
        else:
            candidates = sorted(
                [{"id": n["id"], "name": n["name"]} for n in matched_nodes],
                key=lambda item: (item["name"], item["id"]),
            )
            lexicon.append(
                {
                    "term": term,
                    "node_id": None,
                    "name": None,
                    "brief": "",
                    "categories": [],
                    "ambiguous": True,
                    "candidates": candidates,
                }
            )
    return lexicon


def annotate_text_mentions(
    conn,
    actor: dict | None,
    repo_id: str,
    text: str,
    *,
    exclude_node_id: str | None = None,
) -> dict:
    """Scan text for non-overlapping longest-match node mentions using the repository lexicon."""
    snapshot = get_snapshot(conn, actor, repo_id)
    rid = snapshot["repository"]["id"]
    cleaned_text = validate_text(text if text is not None else "", field_name="Văn bản", required=False, max_len=50000)
    excluded_id = parse_uuid(exclude_node_id, "Exclude Node ID") if exclude_node_id else None

    if not cleaned_text:
        return {"repository_id": rid, "mentions": []}

    lexicon = snapshot.get("entity_lexicon")
    if lexicon is None:
        lexicon = build_entity_lexicon(snapshot.get("nodes", []))

    active_entries: list[dict] = []
    for entry in lexicon:
        if excluded_id and not entry.get("ambiguous") and entry.get("node_id") == excluded_id:
            continue
        term = entry.get("term") or ""
        if term:
            active_entries.append(entry)

    if not active_entries:
        return {"repository_id": rid, "mentions": []}

    # Alternation order preserves longest-match precedence in a single non-overlapping scan.
    by_term = {entry["term"]: entry for entry in active_entries}
    pattern = re.compile(
        r"(?<!\w)(?:" + "|".join(re.escape(entry["term"]) for entry in active_entries) + r")(?!\w)",
        re.IGNORECASE,
    )
    nfc_text = unicodedata.normalize("NFC", cleaned_text)

    mentions: list[dict] = []
    for match in pattern.finditer(nfc_text):
        matched_str = match.group(0)
        entry = by_term.get(normalize_text(matched_str))
        if entry is None:
            continue
        mentions.append(
            {
                "term": matched_str,
                "start": match.start(),
                "end": match.end(),
                "node_id": entry["node_id"],
                "name": entry["name"],
                "brief": entry["brief"],
                "categories": entry["categories"],
                "ambiguous": entry["ambiguous"],
                "candidates": entry["candidates"],
            }
        )

    return {"repository_id": rid, "mentions": mentions}


def get_snapshot(conn, actor: dict | None, repo_id: str) -> dict:
    """Return full graph snapshot for 2D/3D views, backed by Redis cache."""
    repo = get_repo_for_read(conn, repo_id, actor)
    cache_key = f"knn:snapshot:{repo['id']}"
    cached = cache.get_json(cache_key)
    if cached is not None:
        cached_edges = cached.get("edges") or []
        if not cached_edges or "is_directed" in cached_edges[0]:
            cached["repository"]["editable"] = repo["editable"]
            if "entity_lexicon" not in cached:
                cached["entity_lexicon"] = build_entity_lexicon(cached.get("nodes", []))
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
            f"SELECT {_EDGE_SELECT_COLS} FROM edges WHERE repository_id = %s ORDER BY created_at",
            (repo["id"],),
        ).fetchall()
    ]
    payload = {
        "repository": repo,
        "categories": categories,
        "nodes": nodes,
        "edges": edges,
        "home_node_id": repo["home_node_id"],
        "entity_lexicon": build_entity_lexicon(nodes),
    }
    cache.set_json(cache_key, payload)
    return {**payload, "cache_hit": False}


def create_node(conn, actor: dict, repo_id: str, data: dict) -> dict:
    repo = get_repo_for_write(conn, repo_id, actor)
    rid = repo["id"]
    count = conn.execute("SELECT count(*) AS n FROM nodes WHERE repository_id = %s", (rid,)).fetchone()["n"]
    node_quota = _effective_node_quota()
    if node_quota > 0 and count >= node_quota:
        raise AppError(409, "conflict", f"Mỗi kho chứa tối đa {node_quota} Node.")

    name = validate_text(data.get("name"), field_name="Tên Node", required=True, max_len=160)
    brief = validate_text(data.get("brief", ""), field_name="Tóm tắt", max_len=600)
    description = validate_text(data.get("description", ""), field_name="Mô tả chính", max_len=30000)
    metadata = normalize_node_metadata(data.get("metadata")) if "metadata" in data else {}

    try:
        created = conn.execute(
            """
            INSERT INTO nodes (repository_id, name, normalized_name, brief, description, metadata, created_by, updated_by)
            VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, %s) RETURNING id::text
            """,
            (
                rid,
                name,
                normalize_text(name),
                brief,
                description,
                json.dumps(metadata, ensure_ascii=False),
                actor["id"],
                actor["id"],
            ),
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
    metadata = (
        normalize_node_metadata(data.get("metadata"))
        if "metadata" in data
        else (current.get("metadata") or {})
    )
    try:
        conn.execute(
            """
            UPDATE nodes SET name = %s, normalized_name = %s, brief = %s, description = %s,
                metadata = %s::jsonb, version = version + 1, updated_at = now(), updated_by = %s
            WHERE repository_id = %s AND id = %s
            """,
            (
                name,
                normalize_text(name),
                brief,
                description,
                json.dumps(metadata, ensure_ascii=False),
                actor["id"],
                rid,
                current["id"],
            ),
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
            for target_id in targets:
                upsert_edge(conn, rid, reconnect_to, target_id, source="manual", is_directed=False, relation_type="related")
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


def create_edge(conn, actor: dict, repo_id: str, data: dict) -> dict:
    """Create (or return existing) undirected or directed labeled edge between two nodes."""
    if not isinstance(data, dict):
        raise AppError(400, "validation_error", "Dữ liệu tạo liên kết không hợp lệ.")
    repo = get_repo_for_write(conn, repo_id, actor)
    rid = repo["id"]

    raw_src = data.get("source_node_id") or data.get("node_a_id") or data.get("from")
    raw_dst = data.get("target_node_id") or data.get("node_b_id") or data.get("to")
    if not isinstance(raw_src, str) or not raw_src.strip() or not isinstance(raw_dst, str) or not raw_dst.strip():
        raise AppError(400, "validation_error", "Cần cung cấp node nguồn và node đích hợp lệ.")

    src_node = resolve_node_ref(conn, rid, raw_src)
    dst_node = resolve_node_ref(conn, rid, raw_dst)
    if src_node["id"] == dst_node["id"]:
        raise AppError(400, "validation_error", "Node không thể tự liên kết.")

    is_directed = bool(data.get("is_directed", False))
    relation_type = normalize_relation_type(data.get("relation_type"), default="related")
    edge_source = validate_text(data.get("source", "manual"), field_name="Nguồn liên kết", max_len=32).strip() or "manual"

    inserted = upsert_edge(
        conn,
        rid,
        src_node["id"],
        dst_node["id"],
        source=edge_source,
        is_directed=is_directed,
        relation_type=relation_type,
    )
    if inserted is not None:
        _bump_nodes(conn, rid, actor["id"], {src_node["id"], dst_node["id"]})
        conn.execute("UPDATE repositories SET version = version + 1, updated_at = now() WHERE id = %s", (rid,))
        cache.invalidate_repo(rid)
        return inserted

    if is_directed:
        existing = conn.execute(
            f"""
            SELECT {_EDGE_SELECT_COLS}
            FROM edges
            WHERE repository_id = %s
              AND is_directed = true
              AND node_a_id = %s
              AND node_b_id = %s
              AND lower(btrim(relation_type)) = lower(btrim(%s))
            LIMIT 1
            """,
            (rid, src_node["id"], dst_node["id"], relation_type),
        ).fetchone()
    else:
        a, b = (
            (src_node["id"], dst_node["id"])
            if str(src_node["id"]) < str(dst_node["id"])
            else (dst_node["id"], src_node["id"])
        )
        existing = conn.execute(
            f"""
            SELECT {_EDGE_SELECT_COLS}
            FROM edges
            WHERE repository_id = %s
              AND is_directed = false
              AND least(node_a_id, node_b_id) = %s
              AND greatest(node_a_id, node_b_id) = %s
              AND lower(btrim(relation_type)) = lower(btrim(%s))
            LIMIT 1
            """,
            (rid, a, b, relation_type),
        ).fetchone()
    if existing is None:
        raise AppError(409, "conflict", "Liên kết đã tồn tại trong kho.")
    return dict(existing)


def update_edge(conn, actor: dict, repo_id: str, edge_id: str, data: dict) -> dict:
    """Update an edge's directionality (is_directed), relation_type, or flip direction."""
    if not isinstance(data, dict):
        raise AppError(400, "validation_error", "Dữ liệu cập nhật liên kết không hợp lệ.")
    repo = get_repo_for_write(conn, repo_id, actor)
    rid = repo["id"]
    eid = parse_uuid(edge_id, "Edge ID")

    current = conn.execute(
        f"SELECT {_EDGE_SELECT_COLS} FROM edges WHERE repository_id = %s AND id = %s FOR UPDATE",
        (rid, eid),
    ).fetchone()
    if current is None:
        raise AppError(404, "not_found", "Không tìm thấy liên kết trong kho.")

    new_is_directed = (
        bool(data["is_directed"])
        if "is_directed" in data and data["is_directed"] is not None
        else bool(current["is_directed"])
    )
    new_relation_type = (
        normalize_relation_type(data["relation_type"])
        if "relation_type" in data
        else current["relation_type"]
    )
    new_a = current["node_a_id"]
    new_b = current["node_b_id"]
    if bool(data.get("flip", False)):
        new_a, new_b = new_b, new_a
    if not new_is_directed:
        new_a, new_b = (new_a, new_b) if str(new_a) < str(new_b) else (new_b, new_a)

    try:
        updated = conn.execute(
            f"""
            UPDATE edges
            SET node_a_id = %s,
                node_b_id = %s,
                is_directed = %s,
                relation_type = %s,
                updated_at = now()
            WHERE repository_id = %s AND id = %s
            RETURNING {_EDGE_SELECT_COLS}
            """,
            (new_a, new_b, new_is_directed, new_relation_type, rid, eid),
        ).fetchone()
    except UniqueViolation:
        raise AppError(409, "conflict", "Liên kết tương ứng đã tồn tại trong kho.") from None

    _bump_nodes(conn, rid, actor["id"], {new_a, new_b})
    conn.execute("UPDATE repositories SET version = version + 1, updated_at = now() WHERE id = %s", (rid,))
    cache.invalidate_repo(rid)
    return dict(updated)


def delete_edge(conn, actor: dict, repo_id: str, edge_id: str) -> dict:
    """Delete a single edge by ID."""
    repo = get_repo_for_write(conn, repo_id, actor)
    rid = repo["id"]
    eid = parse_uuid(edge_id, "Edge ID")
    deleted = conn.execute(
        """
        DELETE FROM edges
        WHERE repository_id = %s AND id = %s
        RETURNING id::text, node_a_id::text, node_b_id::text
        """,
        (rid, eid),
    ).fetchone()
    if deleted is None:
        raise AppError(404, "not_found", "Không tìm thấy liên kết trong kho.")
    _bump_nodes(conn, rid, actor["id"], {deleted["node_a_id"], deleted["node_b_id"]})
    conn.execute("UPDATE repositories SET version = version + 1, updated_at = now() WHERE id = %s", (rid,))
    cache.invalidate_repo(rid)
    return {"deleted": True, "id": deleted["id"]}


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).replace("đ", "d").replace("Đ", "D")


def _extract_token_window(text: str, tokens: list[str], max_len: int) -> str | None:
    if not text or not tokens:
        return None
    folded = _strip_accents(text.lower())
    best_idx = -1
    for tok in tokens:
        idx = folded.find(tok)
        if idx != -1 and (best_idx == -1 or idx < best_idx):
            best_idx = idx
    if best_idx == -1:
        return None
    start = max(0, best_idx - 60)
    end = min(len(text), start + max_len - (6 if start > 0 else 3))
    chunk = text[start:end].strip()
    if start > 0:
        chunk = "..." + chunk
    if end < len(text):
        chunk = chunk + "..."
    return chunk[:max_len]


def _build_snippet(node: dict, q: str, max_len: int = 220) -> str:
    brief = " ".join((node.get("brief") or "").split())
    description = " ".join((node.get("description") or "").split())
    raw_tokens = re.findall(r"[0-9a-zA-Z]+", _strip_accents((q or "").lower()))
    tokens = [t for t in raw_tokens if len(t) >= 2]

    if tokens:
        desc_hit = _extract_token_window(description, tokens, max_len)
        if desc_hit:
            return desc_hit
        for sec in node.get("sections") or []:
            if not isinstance(sec, dict):
                continue
            s_title = " ".join((sec.get("title") or "").split())
            s_content = " ".join((sec.get("content") or "").split())
            prefix = f"[{s_title}] " if s_title else ""
            avail = max(40, max_len - len(prefix))
            content_hit = _extract_token_window(s_content, tokens, avail)
            if content_hit:
                return (prefix + content_hit)[:max_len]
            if s_title and _extract_token_window(s_title, tokens, max_len):
                combined = f"{prefix}{s_content}".strip()
                return combined if len(combined) <= max_len else combined[: max_len - 3].rstrip() + "..."

    source = brief or description
    if not source:
        return ""
    if len(source) <= max_len:
        return source
    return source[: max_len - 3].rstrip() + "..."


def _build_or_tsquery_expr(raw_q: str) -> str:
    tokens: list[str] = []
    seen: set[str] = set()
    for tok in re.findall(r"[0-9a-zA-Z]+", _strip_accents((raw_q or "").lower())):
        if len(tok) >= 2 and tok not in seen:
            seen.add(tok)
            tokens.append(tok)
            if len(tokens) >= 12:
                break
    return " | ".join(tokens)


def _search_nodes_like_fallback(
    conn,
    rid: str,
    q: str,
    norm_q: str,
    limit: int,
    norm_cat: str,
) -> list[dict]:
    escaped = _escape_like(norm_q)
    pattern = f"%{escaped}%"
    prefix_pattern = f"{escaped}%"
    cat_sql = ""
    params: list = [rid]
    if norm_cat:
        cat_sql = """
            AND EXISTS (
                SELECT 1 FROM node_categories nc_f
                JOIN categories c_f ON c_f.id = nc_f.category_id
                WHERE nc_f.node_id = n.id AND c_f.normalized_name = %s
            )
        """
        params.append(norm_cat)
    params.extend(
        [
            pattern,
            pattern,
            pattern,
            pattern,
            pattern,
            pattern,
            pattern,
            pattern,
            pattern,
            pattern,
            norm_q,
            prefix_pattern,
            limit,
        ]
    )
    rows = conn.execute(
        _NODES_SELECT
        + cat_sql
        + """
        AND (
            n.normalized_name LIKE %s ESCAPE '\\'
            OR lower(coalesce(n.brief, '')) LIKE %s ESCAPE '\\'
            OR lower(coalesce(n.description, '')) LIKE %s ESCAPE '\\'
            OR EXISTS (
                SELECT 1 FROM node_aliases a
                WHERE a.node_id = n.id AND a.normalized_alias LIKE %s ESCAPE '\\'
            )
            OR EXISTS (
                SELECT 1 FROM node_categories nc
                JOIN categories c ON c.id = nc.category_id
                WHERE nc.node_id = n.id AND c.normalized_name LIKE %s ESCAPE '\\'
            )
            OR EXISTS (
                SELECT 1 FROM jsonb_array_elements_text(COALESCE(n.metadata->'files', '[]'::jsonb)) AS f(val)
                WHERE lower(f.val) LIKE %s ESCAPE '\\'
            )
            OR EXISTS (
                SELECT 1 FROM jsonb_array_elements_text(COALESCE(n.metadata->'symbols', '[]'::jsonb)) AS sy(val)
                WHERE lower(sy.val) LIKE %s ESCAPE '\\'
            )
            OR EXISTS (
                SELECT 1 FROM jsonb_array_elements_text(COALESCE(n.metadata->'endpoints', '[]'::jsonb)) AS ep(val)
                WHERE lower(ep.val) LIKE %s ESCAPE '\\'
            )
            OR EXISTS (
                SELECT 1 FROM node_sections s
                WHERE s.node_id = n.id
                  AND (
                      lower(coalesce(s.title, '')) LIKE %s ESCAPE '\\'
                      OR lower(s.content) LIKE %s ESCAPE '\\'
                  )
            )
        )
        ORDER BY (n.normalized_name = %s) DESC,
                 (n.normalized_name LIKE %s ESCAPE '\\') DESC,
                 n.normalized_name, n.id
        LIMIT %s
        """,
        tuple(params),
    ).fetchall()
    results = []
    for row in rows:
        item = dict(row)
        norm_name = normalize_text(item["name"])
        score = 10.0 if norm_name == norm_q else (5.0 if norm_name.startswith(norm_q) else 1.0)
        item["score"] = float(score)
        item["snippet"] = _build_snippet(item, q)
        results.append(item)
    return results


def search_nodes(
    conn,
    actor: dict | None,
    repo_id: str,
    q: str,
    *,
    limit: int = 50,
    category: str | None = None,
) -> list[dict]:
    repo = get_repo_for_read(conn, repo_id, actor)
    rid = repo["id"]
    limit = max(1, min(int(limit), 200))
    raw_q = (q or "").strip()
    norm_q = normalize_text(raw_q)
    norm_cat = normalize_text(category or "")

    if not norm_q:
        params: list = [rid]
        cat_sql = ""
        if norm_cat:
            cat_sql = """
                AND EXISTS (
                    SELECT 1 FROM node_categories nc_f
                    JOIN categories c_f ON c_f.id = nc_f.category_id
                    WHERE nc_f.node_id = n.id AND c_f.normalized_name = %s
                )
            """
            params.append(norm_cat)
        params.append(limit)
        rows = conn.execute(
            _NODES_SELECT + cat_sql + " ORDER BY n.normalized_name, n.id LIMIT %s",
            tuple(params),
        ).fetchall()
        results = []
        for r in rows:
            item = dict(r)
            item["score"] = 0.0
            item["snippet"] = _build_snippet(item, "")
            results.append(item)
        return results

    escaped = _escape_like(norm_q)
    pattern = f"%{escaped}%"
    norm_file_q = _normalize_code_path(raw_q)
    suffix_file_like = f"%/{_escape_like(norm_file_q.lower())}" if norm_file_q else ""
    or_tsq_expr = _build_or_tsquery_expr(raw_q)
    cat_clause = ""
    if norm_cat:
        cat_clause = """
            AND EXISTS (
                SELECT 1 FROM node_categories nc_f
                JOIN categories c_f ON c_f.id = nc_f.category_id
                WHERE nc_f.node_id = n.id
                  AND (
                      c_f.normalized_name = %s
                      OR lower(knn_unaccent(c_f.name)) = lower(knn_unaccent(%s))
                  )
            )
        """

    fts_sql = f"""
        WITH q_params AS (
            SELECT
                lower(knn_unaccent(%s)) AS uq,
                '%%' || replace(replace(replace(lower(knn_unaccent(%s)), '\\', '\\\\'), '%%', '\\%%'), '_', '\\_') || '%%' AS uq_like,
                replace(replace(replace(lower(knn_unaccent(%s)), '\\', '\\\\'), '%%', '\\%%'), '_', '\\_') || '%%' AS uq_prefix,
                websearch_to_tsquery('simple', knn_unaccent(%s)) AS tsq,
                CASE WHEN %s <> '' THEN to_tsquery('simple', %s) ELSE NULL::tsquery END AS tsq_or
        ),
        repo_nodes AS (
            SELECT
                n.id,
                n.name,
                n.normalized_name,
                coalesce(n.brief, '') AS brief,
                n.description,
                COALESCE(n.metadata, '{{}}'::jsonb) AS metadata,
                COALESCE(
                    (SELECT string_agg(a.alias, ' ') FROM node_aliases a WHERE a.node_id = n.id),
                    ''
                ) AS aliases_txt,
                COALESCE(
                    (SELECT string_agg(f.val, ' ')
                     FROM jsonb_array_elements_text(COALESCE(n.metadata->'files', '[]'::jsonb)) AS f(val)),
                    ''
                ) AS files_txt,
                COALESCE(
                    (SELECT string_agg(sy.val, ' ')
                     FROM jsonb_array_elements_text(COALESCE(n.metadata->'symbols', '[]'::jsonb)) AS sy(val)),
                    ''
                ) AS symbols_txt,
                COALESCE(
                    (SELECT string_agg(ep.val, ' ')
                     FROM jsonb_array_elements_text(COALESCE(n.metadata->'endpoints', '[]'::jsonb)) AS ep(val)),
                    ''
                ) AS endpoints_txt,
                COALESCE(
                    (SELECT string_agg(coalesce(s.title, ''), ' ') FROM node_sections s WHERE s.node_id = n.id),
                    ''
                ) AS sections_title_txt,
                COALESCE(
                    (SELECT string_agg(s.content, ' ') FROM node_sections s WHERE s.node_id = n.id),
                    ''
                ) AS sections_content_txt
            FROM nodes n
            WHERE n.repository_id = %s
              {cat_clause}
        ),
        enriched AS (
            SELECT
                rn.*,
                (
                    setweight(to_tsvector('simple', knn_unaccent(coalesce(rn.name, ''))), 'A')
                    || setweight(to_tsvector('simple', knn_unaccent(rn.aliases_txt)), 'A')
                    || setweight(
                        to_tsvector(
                            'simple',
                            knn_unaccent(
                                regexp_replace(
                                    rn.files_txt || ' ' || rn.symbols_txt || ' ' || rn.endpoints_txt,
                                    '[/\\\\._:-]+',
                                    ' ',
                                    'g'
                                )
                            )
                        ),
                        'A'
                    )
                    || setweight(to_tsvector('simple', knn_unaccent(rn.brief)), 'B')
                    || setweight(to_tsvector('simple', knn_unaccent(rn.sections_title_txt)), 'B')
                    || setweight(to_tsvector('simple', knn_unaccent(coalesce(rn.description, ''))), 'C')
                    || setweight(to_tsvector('simple', knn_unaccent(rn.sections_content_txt)), 'C')
                ) AS doc_tsv
            FROM repo_nodes rn
        ),
        scored AS (
            SELECT
                e.id,
                (
                    CASE WHEN e.normalized_name = %s OR lower(knn_unaccent(e.name)) = qp.uq THEN 10.0 ELSE 0.0 END
                    + CASE WHEN lower(knn_unaccent(e.name)) LIKE qp.uq_prefix ESCAPE '\\' THEN 4.0 ELSE 0.0 END
                    + CASE WHEN EXISTS (
                        SELECT 1 FROM jsonb_array_elements_text(COALESCE(e.metadata->'files', '[]'::jsonb)) AS f(val)
                        WHERE lower(f.val) = lower(%s) OR (%s <> '' AND lower(f.val) LIKE %s ESCAPE '\\')
                    ) OR EXISTS (
                        SELECT 1 FROM jsonb_array_elements_text(COALESCE(e.metadata->'symbols', '[]'::jsonb)) AS sy(val)
                        WHERE lower(sy.val) = lower(%s)
                    ) OR EXISTS (
                        SELECT 1 FROM jsonb_array_elements_text(COALESCE(e.metadata->'endpoints', '[]'::jsonb)) AS ep(val)
                        WHERE lower(ep.val) = lower(%s)
                    ) THEN 8.0 ELSE 0.0 END
                    + CASE WHEN lower(knn_unaccent(e.files_txt)) LIKE qp.uq_like ESCAPE '\\'
                            OR lower(knn_unaccent(e.symbols_txt)) LIKE qp.uq_like ESCAPE '\\'
                            OR lower(knn_unaccent(e.endpoints_txt)) LIKE qp.uq_like ESCAPE '\\'
                      THEN 4.5 ELSE 0.0 END
                    + CASE WHEN lower(knn_unaccent(e.sections_title_txt)) LIKE qp.uq_like ESCAPE '\\' THEN 2.0 ELSE 0.0 END
                    + CASE WHEN lower(knn_unaccent(e.sections_content_txt)) LIKE qp.uq_like ESCAPE '\\' THEN 1.5 ELSE 0.0 END
                    + COALESCE(3.5 * ts_rank_cd(e.doc_tsv, qp.tsq), 0.0)
                    + CASE WHEN qp.tsq_or IS NOT NULL THEN COALESCE(1.2 * ts_rank_cd(e.doc_tsv, qp.tsq_or), 0.0) ELSE 0.0 END
                    + 3.0 * similarity(lower(knn_unaccent(e.name)), qp.uq)
                    + 2.5 * COALESCE(
                        (SELECT max(similarity(lower(knn_unaccent(a.alias)), qp.uq))
                         FROM node_aliases a WHERE a.node_id = e.id),
                        0.0
                    )
                    + 1.5 * similarity(lower(knn_unaccent(e.brief)), qp.uq)
                    + 0.8 * similarity(lower(knn_unaccent(left(e.description, 2000))), qp.uq)
                )::float8 AS score
            FROM enriched e
            CROSS JOIN q_params qp
            WHERE (
                  e.normalized_name LIKE %s ESCAPE '\\'
                  OR lower(knn_unaccent(e.name)) LIKE qp.uq_like ESCAPE '\\'
                  OR lower(knn_unaccent(e.brief)) LIKE qp.uq_like ESCAPE '\\'
                  OR lower(knn_unaccent(e.description)) LIKE qp.uq_like ESCAPE '\\'
                  OR lower(knn_unaccent(e.files_txt)) LIKE qp.uq_like ESCAPE '\\'
                  OR lower(knn_unaccent(e.symbols_txt)) LIKE qp.uq_like ESCAPE '\\'
                  OR lower(knn_unaccent(e.endpoints_txt)) LIKE qp.uq_like ESCAPE '\\'
                  OR lower(knn_unaccent(e.sections_title_txt)) LIKE qp.uq_like ESCAPE '\\'
                  OR lower(knn_unaccent(e.sections_content_txt)) LIKE qp.uq_like ESCAPE '\\'
                  OR (qp.tsq IS NOT NULL AND e.doc_tsv @@ qp.tsq)
                  OR (qp.tsq_or IS NOT NULL AND e.doc_tsv @@ qp.tsq_or)
                  OR similarity(lower(knn_unaccent(e.name)), qp.uq) >= 0.2
                  OR EXISTS (
                      SELECT 1 FROM node_aliases a
                      WHERE a.node_id = e.id
                        AND (
                            a.normalized_alias LIKE %s ESCAPE '\\'
                            OR lower(knn_unaccent(a.alias)) LIKE qp.uq_like ESCAPE '\\'
                            OR similarity(lower(knn_unaccent(a.alias)), qp.uq) >= 0.2
                        )
                  )
                  OR EXISTS (
                      SELECT 1 FROM node_categories nc
                      JOIN categories c ON c.id = nc.category_id
                      WHERE nc.node_id = e.id
                        AND (
                            c.normalized_name LIKE %s ESCAPE '\\'
                            OR lower(knn_unaccent(c.name)) LIKE qp.uq_like ESCAPE '\\'
                        )
                  )
              )
        )
        SELECT n.id::text, n.name, coalesce(n.brief, '') AS brief, n.description, n.version,
               COALESCE(n.metadata, '{{}}'::jsonb) AS metadata,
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
               ARRAY(SELECT DISTINCT (CASE WHEN e.node_a_id = n.id THEN e.node_b_id ELSE e.node_a_id END)::text
                     FROM edges e WHERE e.repository_id = n.repository_id
                     AND (e.node_a_id = n.id OR e.node_b_id = n.id) ORDER BY 1) AS neighbors,
               s.score
        FROM scored s
        JOIN nodes n ON n.id = s.id
        ORDER BY s.score DESC, n.normalized_name, n.id
        LIMIT %s
    """
    params = [raw_q, raw_q, raw_q, raw_q, or_tsq_expr, or_tsq_expr, rid]
    if norm_cat:
        params.extend([norm_cat, category or ""])
    params.extend(
        [
            norm_q,
            norm_file_q,
            suffix_file_like,
            suffix_file_like,
            raw_q,
            raw_q,
            pattern,
            pattern,
            pattern,
            limit,
        ]
    )

    try:
        with conn.transaction():
            rows = conn.execute(fts_sql, tuple(params)).fetchall()
    except psycopg.Error:
        return _search_nodes_like_fallback(conn, rid, raw_q, norm_q, limit, norm_cat)

    results = []
    for r in rows:
        item = dict(r)
        item["score"] = round(float(item.get("score") or 0.0), 4)
        item["snippet"] = _build_snippet(item, raw_q)
        results.append(item)
    return results


def resolve_node_ref(conn, rid: str, node_ref: str) -> dict:
    """Resolve a UUID, exact normalized_name, or unique normalized_alias to a node dict."""
    ref = validate_text(node_ref, field_name="Node reference", required=True, max_len=160).strip()
    try:
        uid = parse_uuid(ref, "Node ID")
    except AppError:
        uid = None

    if uid is not None:
        row = conn.execute(_NODES_SELECT + " AND n.id = %s", (rid, uid)).fetchone()
        if row is not None:
            return dict(row)

    norm = normalize_text(ref)
    row = conn.execute(_NODES_SELECT + " AND n.normalized_name = %s", (rid, norm)).fetchone()
    if row is not None:
        return dict(row)

    alias_rows = conn.execute(
        """
        SELECT DISTINCT n.id::text AS id, n.name
        FROM node_aliases a
        JOIN nodes n ON n.id = a.node_id
        WHERE n.repository_id = %s AND a.normalized_alias = %s
        ORDER BY n.name, id
        """,
        (rid, norm),
    ).fetchall()
    if len(alias_rows) == 1:
        return _fetch_node(conn, rid, alias_rows[0]["id"])
    if len(alias_rows) > 1:
        names = ", ".join(r["name"] for r in alias_rows[:5])
        raise AppError(409, "conflict", f"Bí danh '{ref}' trùng lặp cho nhiều Node: {names}.")

    raise AppError(404, "not_found", f"Không tìm thấy Node '{ref}' trong kho.")


def find_shortest_path(
    conn,
    actor: dict | None,
    repo_id: str,
    source_ref: str,
    target_ref: str,
    *,
    max_hops: int = 5,
    direction: str = "both",
) -> dict:
    """Find shortest path between two nodes via BFS up to max_hops (1..5), honoring direction."""
    repo = get_repo_for_read(conn, repo_id, actor)
    rid = repo["id"]
    max_hops = max(1, min(int(max_hops), 5))
    dir_mode = _normalize_direction(direction)

    src = resolve_node_ref(conn, rid, source_ref)
    dst = resolve_node_ref(conn, rid, target_ref)
    if src["id"] == dst["id"]:
        return {
            "repository_id": rid,
            "direction": dir_mode,
            "found": True,
            "hops": 0,
            "path": [
                {
                    "id": src["id"],
                    "name": src["name"],
                    "brief": src["brief"],
                    "categories": src["categories"],
                }
            ],
            "edges": [],
        }

    edge_rows = conn.execute(
        f"SELECT {_EDGE_SELECT_COLS} FROM edges WHERE repository_id = %s ORDER BY created_at, id",
        (rid,),
    ).fetchall()
    adj: dict[str, list[tuple[str, dict]]] = {}
    for row in edge_rows:
        edge_info = dict(row)
        a, b, directed = edge_info["node_a_id"], edge_info["node_b_id"], bool(edge_info["is_directed"])
        if not directed:
            adj.setdefault(a, []).append((b, edge_info))
            adj.setdefault(b, []).append((a, edge_info))
        else:
            if dir_mode in ("both", "downstream"):
                adj.setdefault(a, []).append((b, edge_info))
            if dir_mode in ("both", "upstream"):
                adj.setdefault(b, []).append((a, edge_info))

    queue: deque[tuple[str, int]] = deque([(src["id"], 0)])
    parent: dict[str, tuple[str | None, dict | None]] = {src["id"]: (None, None)}
    found = False

    while queue:
        curr, depth = queue.popleft()
        if depth >= max_hops:
            continue
        for nxt, edge_info in adj.get(curr, ()):
            if nxt in parent:
                continue
            parent[nxt] = (curr, edge_info)
            if nxt == dst["id"]:
                found = True
                break
            queue.append((nxt, depth + 1))
        if found:
            break

    if not found:
        return {"repository_id": rid, "direction": dir_mode, "found": False, "hops": 0, "path": [], "edges": []}

    path_ids: list[str] = []
    edge_infos: list[dict] = []
    cur_id: str | None = dst["id"]
    while cur_id is not None:
        path_ids.append(cur_id)
        prev_id, edge_info = parent[cur_id]
        if prev_id is not None and edge_info is not None:
            edge_infos.append(edge_info)
        cur_id = prev_id
    path_ids.reverse()
    edge_infos.reverse()

    fetched = conn.execute(
        _NODES_SELECT + " AND n.id = ANY(%s::uuid[])",
        (rid, path_ids),
    ).fetchall()
    node_map = {r["id"]: dict(r) for r in fetched}

    path = [
        {
            "id": nid,
            "name": node_map[nid]["name"],
            "brief": node_map[nid]["brief"],
            "categories": node_map[nid]["categories"],
        }
        for nid in path_ids
    ]
    edges = [
        {
            "id": edge_infos[i]["id"],
            "from_name": node_map[path_ids[i]]["name"],
            "to_name": node_map[path_ids[i + 1]]["name"],
            "source": edge_infos[i]["source"],
            "is_directed": bool(edge_infos[i]["is_directed"]),
            "relation_type": edge_infos[i]["relation_type"],
        }
        for i in range(len(edge_infos))
    ]
    return {
        "repository_id": rid,
        "direction": dir_mode,
        "found": True,
        "hops": len(edges),
        "path": path,
        "edges": edges,
    }


def patch_node_section(conn, actor: dict, repo_id: str, node_ref: str, data: dict) -> dict:
    """Upsert or delete a node section by title, or append to main description."""
    repo = get_repo_for_write(conn, repo_id, actor)
    rid = repo["id"]
    current = resolve_node_ref(conn, rid, node_ref)
    nid = current["id"]

    if not isinstance(data, dict):
        raise AppError(400, "validation_error", "Dữ liệu cập nhật phần nội dung không hợp lệ.")
    if data.get("version") is not None:
        _check_version(current, data)

    mutated = False
    append_desc = data.get("append_description")
    if append_desc is not None and str(append_desc).strip() != "":
        extra = validate_text(append_desc, field_name="Nội dung bổ sung", required=True, max_len=20000)
        base_desc = current.get("description") or ""
        new_desc = f"{base_desc}\n\n{extra}" if base_desc.strip() else extra
        validate_text(new_desc, field_name="Mô tả chính", max_len=30000)
        conn.execute(
            "UPDATE nodes SET description = %s WHERE repository_id = %s AND id = %s",
            (new_desc, rid, nid),
        )
        mutated = True

    raw_action = data.get("action")
    section_title = _extract_section_title(data)
    if raw_action is not None or section_title is not None:
        action = str(raw_action or "upsert").strip().lower()
        if action not in {"upsert", "delete"}:
            raise AppError(400, "validation_error", "action phải là 'upsert' hoặc 'delete'.")
        title = validate_text(section_title, field_name="Tiêu đề phần phụ", required=True, max_len=160).strip()
        norm_title = normalize_text(title)
        sections = [dict(s) for s in (current.get("sections") or [])]
        match_idx = next(
            (idx for idx, s in enumerate(sections) if normalize_text(s.get("title") or "") == norm_title),
            None,
        )
        if action == "upsert":
            raw_content = data.get("content")
            content = validate_text(
                raw_content if raw_content is not None else "",
                field_name="Nội dung phụ",
                max_len=20000,
            )
            if match_idx is not None:
                sections[match_idx] = {"title": title, "content": content}
            else:
                sections.append({"title": title, "content": content})
            _set_sections(conn, nid, sections)
            mutated = True
        else:
            if match_idx is None:
                raise AppError(404, "not_found", f"Không tìm thấy phần nội dung '{title}'.")
            sections.pop(match_idx)
            _set_sections(conn, nid, sections)
            mutated = True

    if not mutated:
        raise AppError(400, "validation_error", "Cần cung cấp section_title/title/heading/action hoặc append_description.")

    conn.execute(
        "UPDATE nodes SET version = version + 1, updated_at = now(), updated_by = %s WHERE repository_id = %s AND id = %s",
        (actor["id"], rid, nid),
    )
    conn.execute("UPDATE repositories SET version = version + 1, updated_at = now() WHERE id = %s", (rid,))
    cache.invalidate_repo(rid)
    return _fetch_node(conn, rid, nid)


def record_revision(
    conn,
    *,
    repo_id: str,
    node_id: str | None,
    actor_id: str | None,
    authorization_id: str | None = None,
    source: str,
    operation: str,
    before_snapshot: dict | None,
    after_snapshot: dict | None,
) -> dict:
    """Record a before/after snapshot in node_revisions for audit and 1-click revert."""
    rid = parse_uuid(repo_id, "Repository ID")
    nid = parse_uuid(node_id, "Node ID") if node_id else None
    aid = parse_uuid(actor_id, "Actor ID") if actor_id else None
    auth_id = parse_uuid(authorization_id, "Authorization ID") if authorization_id else None
    before_json = json.dumps(before_snapshot, ensure_ascii=False, default=str) if before_snapshot is not None else None
    after_json = json.dumps(after_snapshot, ensure_ascii=False, default=str) if after_snapshot is not None else None

    row = conn.execute(
        """
        INSERT INTO node_revisions (
            repository_id, node_id, actor_id, authorization_id,
            source, operation, before_snapshot, after_snapshot
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb)
        RETURNING id::text, repository_id::text, node_id::text, actor_id::text,
                  authorization_id::text, source, operation, before_snapshot,
                  after_snapshot, reverted_at, created_at
        """,
        (rid, nid, aid, auth_id, source, operation, before_json, after_json),
    ).fetchone()
    return dict(row)


def list_revisions(conn, actor: dict, repo_id: str, *, limit: int = 30) -> list[dict]:
    """List recent node_revisions for a repository."""
    repo = get_repo_for_read(conn, repo_id, actor)
    limit = max(1, min(int(limit), 100))
    rows = conn.execute(
        """
        SELECT r.id::text, r.repository_id::text, r.node_id::text, r.actor_id::text,
               r.authorization_id::text, r.source, r.operation, r.before_snapshot,
               r.after_snapshot, r.reverted_at, r.created_at,
               COALESCE(p.username, u.email) AS actor_name
        FROM node_revisions r
        LEFT JOIN users u ON u.id = r.actor_id
        LEFT JOIN user_profiles p ON p.user_id = r.actor_id
        WHERE r.repository_id = %s
        ORDER BY r.created_at DESC, r.id DESC
        LIMIT %s
        """,
        (repo["id"], limit),
    ).fetchall()
    return [dict(r) for r in rows]


def _filter_existing_neighbors(conn, rid: str, nid: str, neighbor_ids: list[str]) -> list[str]:
    valid_ids: list[str] = []
    for raw in neighbor_ids or []:
        try:
            uid = parse_uuid(raw, "Neighbor Node ID")
        except AppError:
            continue
        if uid != nid:
            valid_ids.append(uid)
    if not valid_ids:
        return []
    rows = conn.execute(
        "SELECT id::text FROM nodes WHERE repository_id = %s AND id = ANY(%s::uuid[])",
        (rid, valid_ids),
    ).fetchall()
    return [r["id"] for r in rows]


def revert_revision(
    conn,
    actor: dict,
    repo_id: str,
    revision_id: str,
    *,
    request_id: str = "",
) -> dict:
    """Atomically revert a node_revision by restoring its before_snapshot."""
    repo = get_repo_for_write(conn, repo_id, actor)
    rid = repo["id"]
    rev_id = parse_uuid(revision_id, "Revision ID")

    rev = conn.execute(
        """
        SELECT id::text, repository_id::text, node_id::text, actor_id::text,
               authorization_id::text, source, operation, before_snapshot,
               after_snapshot, reverted_at, created_at
        FROM node_revisions
        WHERE id = %s AND repository_id = %s
        FOR UPDATE
        """,
        (rev_id, rid),
    ).fetchone()
    if rev is None:
        raise AppError(404, "not_found", "Không tìm thấy bản lịch sử sửa đổi.")
    if rev["reverted_at"] is not None:
        raise AppError(409, "conflict", "Bản lịch sử sửa đổi này đã được hoàn tác trước đó.")

    before = rev["before_snapshot"] if isinstance(rev["before_snapshot"], dict) else None
    after = rev["after_snapshot"] if isinstance(rev["after_snapshot"], dict) else None
    target_nid = rev["node_id"] or (before.get("id") if before else None) or (after.get("id") if after else None)
    restored_node = None

    if before is None:
        reverted_action = "deleted_created_node"
        if target_nid:
            existing_row = conn.execute(_NODES_SELECT + " AND n.id = %s", (rid, target_nid)).fetchone()
            if existing_row is not None:
                existing = dict(existing_row)
                _bump_nodes(conn, rid, actor["id"], set(existing["neighbors"]))
                conn.execute("DELETE FROM nodes WHERE repository_id = %s AND id = %s", (rid, target_nid))
                if repo["home_node_id"] == target_nid:
                    fallback = conn.execute(
                        "SELECT id::text FROM nodes WHERE repository_id = %s ORDER BY normalized_name, id LIMIT 1",
                        (rid,),
                    ).fetchone()
                    new_home = fallback["id"] if fallback else None
                    conn.execute("UPDATE repositories SET home_node_id = %s WHERE id = %s", (new_home, rid))
    else:
        if not target_nid:
            raise AppError(400, "validation_error", "Bản lịch sử không có thông tin Node để hoàn tác.")
        existing_row = conn.execute(_NODES_SELECT + " AND n.id = %s", (rid, target_nid)).fetchone()
        name = validate_text(before.get("name"), field_name="Tên Node", required=True, max_len=160)
        brief = validate_text(before.get("brief", ""), field_name="Tóm tắt", max_len=600)
        description = validate_text(before.get("description", ""), field_name="Mô tả chính", max_len=30000)
        # Snapshots from before migration 005 have no code-anchor metadata.
        metadata = json.dumps(before["metadata"], ensure_ascii=False) if "metadata" in before else None

        if existing_row is None:
            reverted_action = "recreated_deleted_node"
            count = conn.execute("SELECT count(*) AS n FROM nodes WHERE repository_id = %s", (rid,)).fetchone()["n"]
            node_quota = _effective_node_quota()
            if node_quota > 0 and count >= node_quota:
                raise AppError(409, "conflict", f"Mỗi kho chứa tối đa {node_quota} Node.")
            try:
                conn.execute(
                    """
                    INSERT INTO nodes (id, repository_id, name, normalized_name, brief, description, metadata, created_by, updated_by)
                    VALUES (%s, %s, %s, %s, %s, %s, COALESCE(%s::jsonb, '{}'::jsonb), %s, %s)
                    """,
                    (target_nid, rid, name, normalize_text(name), brief, description, metadata, actor["id"], actor["id"]),
                )
            except UniqueViolation:
                raise AppError(409, "conflict", "Không thể khôi phục vì tên Node đã tồn tại trong kho.") from None
            if "aliases" in before:
                _set_aliases(conn, target_nid, before["aliases"])
            if "sections" in before:
                _set_sections(conn, target_nid, before["sections"])
            if "categories" in before:
                _set_categories(conn, rid, target_nid, before["categories"])
            if "neighbors" in before:
                valid_neighbors = _filter_existing_neighbors(conn, rid, target_nid, before["neighbors"])
                _set_neighbors(conn, rid, target_nid, actor["id"], set(), valid_neighbors)
            if repo["home_node_id"] is None:
                conn.execute("UPDATE repositories SET home_node_id = %s WHERE id = %s", (target_nid, rid))
        else:
            reverted_action = "restored_node"
            current = dict(existing_row)
            try:
                conn.execute(
                    """
                    UPDATE nodes
                    SET name = %s, normalized_name = %s, brief = %s, description = %s,
                        metadata = COALESCE(%s::jsonb, metadata), version = version + 1, updated_at = now(), updated_by = %s
                    WHERE repository_id = %s AND id = %s
                    """,
                    (name, normalize_text(name), brief, description, metadata, actor["id"], rid, target_nid),
                )
            except UniqueViolation:
                raise AppError(409, "conflict", "Không thể khôi phục vì tên Node trùng với Node khác.") from None
            if "aliases" in before:
                _set_aliases(conn, target_nid, before["aliases"])
            if "sections" in before:
                _set_sections(conn, target_nid, before["sections"])
            if "categories" in before:
                _set_categories(conn, rid, target_nid, before["categories"])
            if "neighbors" in before:
                valid_neighbors = _filter_existing_neighbors(conn, rid, target_nid, before["neighbors"])
                _set_neighbors(conn, rid, target_nid, actor["id"], set(current["neighbors"]), valid_neighbors)

        restored_node = _fetch_node(conn, rid, target_nid)

    updated_rev = conn.execute(
        """
        UPDATE node_revisions
        SET reverted_at = now()
        WHERE id = %s AND repository_id = %s
        RETURNING id::text, repository_id::text, node_id::text, actor_id::text,
                  authorization_id::text, source, operation, before_snapshot,
                  after_snapshot, reverted_at, created_at
        """,
        (rev_id, rid),
    ).fetchone()

    conn.execute("UPDATE repositories SET version = version + 1, updated_at = now() WHERE id = %s", (rid,))
    cache.invalidate_repo(rid)
    write_audit(
        conn,
        actor_id=actor["id"],
        action="revision.revert",
        resource_type="node_revision",
        resource_id=rev_id,
        source="web",
        result="success",
        request_id=request_id,
        metadata={
            "repository_id": rid,
            "node_id": target_nid,
            "reverted_action": reverted_action,
            "original_operation": rev["operation"],
            "original_source": rev["source"],
        },
    )
    return {
        "revision": dict(updated_rev),
        "reverted_action": reverted_action,
        "node": restored_node,
    }


def get_node(conn, actor: dict | None, repo_id: str, node_id: str) -> dict:
    repo = get_repo_for_read(conn, repo_id, actor)
    return _fetch_node(conn, repo["id"], node_id)


def get_neighbors(
    conn,
    actor: dict | None,
    repo_id: str,
    node_id: str,
    *,
    depth: int = 1,
    direction: str = "both",
) -> dict:
    repo = get_repo_for_read(conn, repo_id, actor)
    rid = repo["id"]
    if depth not in (1, 2):
        raise AppError(400, "validation_error", "Độ sâu lân cận phải là 1 hoặc 2.")
    dir_mode = _normalize_direction(direction)

    node = _fetch_node(conn, rid, node_id)
    nid = node["id"]
    frontier: set[str] = {nid}
    visited: set[str] = {nid}
    for _ in range(depth):
        if not frontier:
            break
        edge_rows = conn.execute(
            """
            SELECT node_a_id::text, node_b_id::text, is_directed
            FROM edges
            WHERE repository_id = %s
              AND (node_a_id = ANY(%s::uuid[]) OR node_b_id = ANY(%s::uuid[]))
            """,
            (rid, list(frontier), list(frontier)),
        ).fetchall()
        next_frontier: set[str] = set()
        for row in edge_rows:
            a, b, directed = row["node_a_id"], row["node_b_id"], bool(row["is_directed"])
            can_forward = (not directed) or dir_mode in ("both", "downstream")
            can_backward = (not directed) or dir_mode in ("both", "upstream")
            if can_forward and a in frontier and b not in visited:
                next_frontier.add(b)
            if can_backward and b in frontier and a not in visited:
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
            f"""
            SELECT {_EDGE_SELECT_COLS}
            FROM edges
            WHERE repository_id = %s
              AND node_a_id = ANY(%s::uuid[])
              AND node_b_id = ANY(%s::uuid[])
            ORDER BY created_at
            """,
            (rid, all_ids, all_ids),
        ).fetchall()
    ]
    return {"node": node, "direction": dir_mode, "neighbors": neighbors, "edges": edges}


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
                f"""
                SELECT {_EDGE_SELECT_COLS}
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


def _compact_node_summary(row: dict, *, max_brief_len: int = 180) -> dict:
    brief = " ".join((row.get("brief") or "").split())
    if len(brief) > max_brief_len:
        brief = brief[: max_brief_len - 3].rstrip() + "..."
    item = {
        "id": row["id"],
        "name": row["name"],
        "brief": brief,
        "version": row.get("version", 1),
        "categories": list(row.get("categories") or []),
        "metadata": row.get("metadata") or {},
    }
    if "neighbor_count" in row:
        item["neighbor_count"] = int(row["neighbor_count"] or 0)
    return item


def _compute_drift_summary(
    node_rows: list[dict],
    *,
    last_synced_commit: str = "",
    current_commit_sha: str = "",
    current_file_hashes: dict[str, str] | None = None,
) -> dict:
    """Compare stored node metadata file_hashes & commit_sha against current workspace values (<= 500 nodes)."""
    tracked_files: set[str] = set()
    hashed_files: set[str] = set()
    incoming_norm: dict[str, str] = {}
    if isinstance(current_file_hashes, dict):
        for raw_path, raw_hash in current_file_hashes.items():
            if not isinstance(raw_path, str) or not isinstance(raw_hash, str):
                continue
            np = _normalize_code_path(raw_path)
            hv = raw_hash.strip().lower()
            if np and hv:
                incoming_norm[np] = hv

    stale_nodes: list[dict] = []
    for row in node_rows:
        meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
        files = meta.get("files") if isinstance(meta.get("files"), list) else []
        for f in files:
            if isinstance(f, str) and f.strip():
                tracked_files.add(_normalize_code_path(f))
        stored_hashes = meta.get("file_hashes") if isinstance(meta.get("file_hashes"), dict) else {}
        for f in stored_hashes:
            if isinstance(f, str) and f.strip():
                norm_f = _normalize_code_path(f)
                tracked_files.add(norm_f)
                hashed_files.add(norm_f)

        if incoming_norm and stored_hashes:
            changed: list[str] = []
            missing: list[str] = []
            for path_key, old_hash in stored_hashes.items():
                if not isinstance(path_key, str) or not isinstance(old_hash, str):
                    continue
                np = _normalize_code_path(path_key)
                if np not in incoming_norm:
                    missing.append(np)
                elif incoming_norm[np] != old_hash.strip().lower():
                    changed.append(np)
            if changed or missing:
                stale_nodes.append(
                    {
                        "id": row["id"],
                        "name": row["name"],
                        "changed_files": sorted(set(changed)),
                        "missing_files": sorted(set(missing)),
                    }
                )

    clean_current_commit = (current_commit_sha or "").strip()
    clean_last_commit = (last_synced_commit or "").strip()
    commit_drift = bool(clean_current_commit and clean_last_commit and clean_current_commit != clean_last_commit)
    untracked_files = sorted(set(incoming_norm.keys()) - tracked_files) if incoming_norm else []
    stale_nodes.sort(key=lambda item: item["name"].lower())
    return {
        "stale": bool(commit_drift or stale_nodes),
        "commit_drift": commit_drift,
        "last_synced_commit": clean_last_commit,
        "current_commit_sha": clean_current_commit,
        "tracked_file_count": len(tracked_files),
        "hashed_file_count": len(hashed_files),
        "stale_nodes": stale_nodes,
        "untracked_files": untracked_files,
    }


def check_repository_drift(
    conn,
    actor: dict | None,
    repo_id: str,
    *,
    commit_sha: str = "",
    file_hashes: dict[str, str] | None = None,
) -> dict:
    """Detect stale nodes and untracked files by comparing workspace commit_sha/file_hashes against stored anchors."""
    repo = get_repo_for_read(conn, repo_id, actor)
    rid = repo["id"]
    if file_hashes is not None and not isinstance(file_hashes, dict):
        raise AppError(400, "validation_error", "Tham số file_hashes phải là đối tượng JSON {path: hash}.")
    meta_row = conn.execute(
        "SELECT COALESCE(metadata, '{}'::jsonb) AS metadata FROM repositories WHERE id = %s",
        (rid,),
    ).fetchone()
    repo_metadata = dict(meta_row["metadata"]) if meta_row and isinstance(meta_row["metadata"], dict) else {}
    node_rows = [
        dict(r)
        for r in conn.execute(
            "SELECT id::text, name, COALESCE(metadata, '{}'::jsonb) AS metadata FROM nodes WHERE repository_id = %s",
            (rid,),
        ).fetchall()
    ]
    summary = _compute_drift_summary(
        node_rows,
        last_synced_commit=str(repo_metadata.get("last_synced_commit") or ""),
        current_commit_sha=str(commit_sha or ""),
        current_file_hashes=file_hashes,
    )
    return {
        "repository_id": rid,
        "last_synced_at": str(repo_metadata.get("last_synced_at") or ""),
        **summary,
    }


def get_project_digest(
    conn,
    actor: dict | None,
    repo_id: str,
    *,
    since_version: int | None = None,
    token_budget: int = 900,
    current_commit_sha: str | None = None,
    current_file_hashes: dict[str, str] | None = None,
) -> dict:
    """Return a compact, token-budgeted project graph digest with repo metadata, hubs, deltas, and freshness."""
    repo = get_repo_for_read(conn, repo_id, actor)
    rid = repo["id"]
    budget = max(200, min(int(token_budget), 4000))
    max_brief_len = 120 if budget <= 600 else 180

    meta_row = conn.execute(
        "SELECT COALESCE(metadata, '{}'::jsonb) AS metadata FROM repositories WHERE id = %s",
        (rid,),
    ).fetchone()
    repo_metadata = dict(meta_row["metadata"]) if meta_row and isinstance(meta_row["metadata"], dict) else {}

    node_meta_rows = [
        dict(r)
        for r in conn.execute(
            "SELECT id::text, name, COALESCE(metadata, '{}'::jsonb) AS metadata FROM nodes WHERE repository_id = %s",
            (rid,),
        ).fetchall()
    ]
    node_count = len(node_meta_rows)
    edge_count = conn.execute("SELECT count(*) AS n FROM edges WHERE repository_id = %s", (rid,)).fetchone()["n"]
    categories = list_categories(conn, actor, rid)
    freshness = _compute_drift_summary(
        node_meta_rows,
        last_synced_commit=str(repo_metadata.get("last_synced_commit") or ""),
        current_commit_sha=str(current_commit_sha or ""),
        current_file_hashes=current_file_hashes,
    )
    freshness["last_synced_at"] = str(repo_metadata.get("last_synced_at") or "")

    home_node = None
    if repo.get("home_node_id"):
        home_row = conn.execute(
            _NODES_SELECT + " AND n.id = %s",
            (rid, repo["home_node_id"]),
        ).fetchone()
        if home_row is not None:
            home_node = _compact_node_summary(dict(home_row), max_brief_len=max_brief_len)

    hub_limit = 8 if budget <= 800 else 15
    hub_rows = conn.execute(
        """
        SELECT n.id::text, n.name, coalesce(n.brief, '') AS brief, n.version,
               COALESCE(n.metadata, '{}'::jsonb) AS metadata,
               ARRAY(SELECT c.name FROM node_categories nc JOIN categories c ON nc.category_id = c.id
                     WHERE nc.node_id = n.id ORDER BY nc.is_primary DESC, c.name) AS categories,
               (SELECT count(*) FROM edges e
                WHERE e.repository_id = n.repository_id
                  AND (e.node_a_id = n.id OR e.node_b_id = n.id)) AS neighbor_count
        FROM nodes n
        WHERE n.repository_id = %s
        ORDER BY neighbor_count DESC, n.updated_at DESC, n.normalized_name
        LIMIT %s
        """,
        (rid, hub_limit),
    ).fetchall()
    hub_nodes = [_compact_node_summary(dict(r), max_brief_len=max_brief_len) for r in hub_rows]

    if since_version is not None:
        delta_rows = conn.execute(
            """
            SELECT n.id::text, n.name, coalesce(n.brief, '') AS brief, n.version,
                   COALESCE(n.metadata, '{}'::jsonb) AS metadata,
                   ARRAY(SELECT c.name FROM node_categories nc JOIN categories c ON nc.category_id = c.id
                         WHERE nc.node_id = n.id ORDER BY nc.is_primary DESC, c.name) AS categories
            FROM nodes n
            WHERE n.repository_id = %s AND n.version > %s
            ORDER BY n.updated_at DESC, n.version DESC, n.id DESC
            LIMIT 20
            """,
            (rid, int(since_version)),
        ).fetchall()
    else:
        delta_rows = conn.execute(
            """
            SELECT n.id::text, n.name, coalesce(n.brief, '') AS brief, n.version,
                   COALESCE(n.metadata, '{}'::jsonb) AS metadata,
                   ARRAY(SELECT c.name FROM node_categories nc JOIN categories c ON nc.category_id = c.id
                         WHERE nc.node_id = n.id ORDER BY nc.is_primary DESC, c.name) AS categories
            FROM nodes n
            WHERE n.repository_id = %s
            ORDER BY n.updated_at DESC, n.id DESC
            LIMIT 5
            """,
            (rid,),
        ).fetchall()
    delta_nodes = [_compact_node_summary(dict(r), max_brief_len=max_brief_len) for r in delta_rows]

    lines: list[str] = [
        f"# Project Digest: {repo['name']} (v{repo['version']} | {node_count} nodes, {edge_count} edges)"
    ]
    if repo_metadata.get("tech_stack") and isinstance(repo_metadata["tech_stack"], list):
        lines.append("Stack: " + ", ".join(str(x) for x in repo_metadata["tech_stack"][:8]))
    if repo_metadata.get("last_synced_commit"):
        lines.append(f"Commit: `{repo_metadata['last_synced_commit']}`")
    if freshness["commit_drift"]:
        lines.append(
            f"Drift: graph commit `{freshness['last_synced_commit']}` != current `{freshness['current_commit_sha']}`"
        )
    if home_node:
        lines.append(f"Home: [[{home_node['name']}]] — {home_node.get('brief') or ''}".rstrip(" —"))
    if categories:
        lines.append("Categories: " + ", ".join(f"{c['name']} ({c.get('node_count', 0)})" for c in categories[:10]))
    if hub_nodes:
        lines.append("\n## Top Hubs")
        for h in hub_nodes:
            h_meta = h.get("metadata") or {}
            h_files = (h_meta.get("files") or [])[:2]
            h_syms = (h_meta.get("symbols") or [])[:3]
            f_tag = " [" + ", ".join(f"`{f}`" for f in h_files) + "]" if h_files else ""
            s_tag = " {" + ", ".join(f"`{s}`" for s in h_syms) + "}" if h_syms else ""
            lines.append(
                f"- [[{h['name']}]] ({h.get('neighbor_count', 0)} links){f_tag}{s_tag}: {(h.get('brief') or '')[:90]}"
            )
    if delta_nodes:
        hdr = f"## Delta Since v{since_version}" if since_version is not None else "## Recent Nodes"
        lines.append(f"\n{hdr}")
        for d in delta_nodes[:8]:
            lines.append(f"- [[{d['name']}]] (v{d.get('version', 1)}): {(d.get('brief') or '')[:80]}")

    max_md_chars = int(budget * 3.5)
    compact_md = "\n".join(lines)
    if len(compact_md) > max_md_chars:
        compact_md = compact_md[: max_md_chars - 24].rstrip() + "\n... (truncated)"

    return {
        "repository": {
            "id": rid,
            "name": repo["name"],
            "description": repo["description"],
            "visibility": repo["visibility"],
            "version": repo["version"],
            "home_node_id": repo["home_node_id"],
            "node_count": node_count,
            "edge_count": edge_count,
            "metadata": repo_metadata,
        },
        "home_node": home_node,
        "categories": categories,
        "hub_nodes": hub_nodes,
        "top_hubs": hub_nodes,
        "delta_nodes": delta_nodes,
        "freshness": freshness,
        "since_version": since_version,
        "token_budget": budget,
        "compact_markdown": compact_md,
    }


def lookup_nodes_by_code_anchor(
    conn,
    actor: dict | None,
    repo_id: str,
    *,
    file_path: str = "",
    symbol: str = "",
) -> list[dict]:
    """Query nodes by metadata.files (GIN exact or suffix-normalized path) and/or metadata.symbols."""
    repo = get_repo_for_read(conn, repo_id, actor)
    rid = repo["id"]
    norm_file = _normalize_code_path(file_path or "")
    clean_symbol = (symbol or "").strip()

    if not norm_file and not clean_symbol:
        return []

    clauses: list[str] = []
    params: list = [rid]

    if norm_file:
        escaped_file = _escape_like(norm_file.lower())
        clauses.append(
            """
            (
                n.metadata @> %s::jsonb
                OR EXISTS (
                    SELECT 1
                    FROM jsonb_array_elements_text(COALESCE(n.metadata->'files', '[]'::jsonb)) AS f(val)
                    WHERE lower(f.val) = lower(%s)
                       OR lower(f.val) LIKE %s ESCAPE '\\'
                       OR lower(%s) LIKE '%%/' || lower(f.val)
                )
            )
            """
        )
        params.extend(
            [
                json.dumps({"files": [norm_file]}, ensure_ascii=False),
                norm_file,
                f"%/{escaped_file}",
                norm_file,
            ]
        )

    if clean_symbol:
        clauses.append(
            """
            (
                n.metadata @> %s::jsonb
                OR EXISTS (
                    SELECT 1
                    FROM jsonb_array_elements_text(COALESCE(n.metadata->'symbols', '[]'::jsonb)) AS s(val)
                    WHERE lower(s.val) = lower(%s)
                )
            )
            """
        )
        params.extend(
            [
                json.dumps({"symbols": [clean_symbol]}, ensure_ascii=False),
                clean_symbol,
            ]
        )

    where_expr = " OR ".join(clauses)
    rows = conn.execute(
        _NODES_SELECT + f" AND ({where_expr}) ORDER BY n.normalized_name, n.id",
        tuple(params),
    ).fetchall()
    return [dict(r) for r in rows]


def _classify_impact_bucket(item: dict) -> str:
    meta = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
    ntype = normalize_text(str(meta.get("node_type") or ""))
    cats = " ".join(normalize_text(str(c)) for c in (item.get("categories") or []))
    combined = f"{ntype} {cats}"
    if any(k in combined for k in ("rule", "decision", "quyet dinh", "quy tac")):
        return "rules"
    if any(k in combined for k in ("data", "model", "schema", "table", "du lieu")):
        return "data_models"
    if any(k in combined for k in ("api", "contract", "endpoint", "tool")):
        return "apis"
    if any(k in combined for k in ("workflow", "flow", "task", "handoff", "luong")):
        return "workflows"
    return "modules"


def traverse_impact_graph(
    conn,
    rid: str,
    seed_ids: list[str],
    *,
    depth: int = 2,
    direction: str = "both",
) -> dict:
    """Traverse directed & undirected edges from seed_ids using PostgreSQL WITH RECURSIVE."""
    dir_mode = _normalize_direction(direction)
    max_depth = max(1, min(int(depth), 5))
    clean_seeds = sorted({parse_uuid(sid, "Seed Node ID") for sid in (seed_ids or [])})
    if not clean_seeds:
        return {"hops": {}, "upstream_ids": [], "downstream_ids": [], "edges": []}

    rows = conn.execute(
        """
        WITH RECURSIVE walk(node_id, hop, dir_kind, path_ids) AS (
            SELECT s.id, 0, 'seed'::text, ARRAY[s.id]
            FROM unnest(%s::uuid[]) AS s(id)
            UNION ALL
            SELECT
                step.next_id,
                w.hop + 1,
                CASE
                    WHEN w.hop = 0 THEN step.step_dir
                    WHEN w.dir_kind = 'undirected' THEN step.step_dir
                    WHEN step.step_dir = 'undirected' THEN w.dir_kind
                    WHEN w.dir_kind = step.step_dir THEN w.dir_kind
                    ELSE 'both'
                END,
                w.path_ids || step.next_id
            FROM walk w
            JOIN LATERAL (
                SELECT
                    CASE WHEN e.node_a_id = w.node_id THEN e.node_b_id ELSE e.node_a_id END AS next_id,
                    CASE
                        WHEN NOT e.is_directed THEN 'undirected'
                        WHEN e.node_a_id = w.node_id THEN 'downstream'
                        ELSE 'upstream'
                    END AS step_dir
                FROM edges e
                WHERE e.repository_id = %s
                  AND (
                      (
                          e.node_a_id = w.node_id
                          AND (%s IN ('both', 'downstream') OR NOT e.is_directed)
                          AND (NOT e.is_directed OR w.dir_kind IN ('seed', 'downstream', 'undirected'))
                      )
                      OR
                      (
                          e.node_b_id = w.node_id
                          AND (%s IN ('both', 'upstream') OR NOT e.is_directed)
                          AND (NOT e.is_directed OR w.dir_kind IN ('seed', 'upstream', 'undirected'))
                      )
                  )
            ) step ON TRUE
            WHERE w.hop < %s
              AND NOT (step.next_id = ANY(w.path_ids))
        )
        SELECT
            node_id::text AS node_id,
            min(hop) AS min_hop,
            bool_or(dir_kind IN ('upstream', 'undirected', 'both')) AS has_upstream,
            bool_or(dir_kind IN ('downstream', 'undirected', 'both')) AS has_downstream
        FROM walk
        WHERE hop > 0
        GROUP BY node_id
        ORDER BY min_hop ASC, node_id ASC
        """,
        (clean_seeds, rid, dir_mode, dir_mode, max_depth),
    ).fetchall()

    seed_set = set(clean_seeds)
    hops: dict[str, int] = {}
    upstream_ids: list[str] = []
    downstream_ids: list[str] = []
    for row in rows:
        nid = row["node_id"]
        if nid in seed_set:
            continue
        hops[nid] = int(row["min_hop"])
        if dir_mode in ("both", "upstream") and row["has_upstream"]:
            upstream_ids.append(nid)
        if dir_mode in ("both", "downstream") and row["has_downstream"]:
            downstream_ids.append(nid)

    upstream_ids.sort()
    downstream_ids.sort()
    visited_ids = sorted(seed_set | set(hops.keys()))
    hop_with_seeds = {sid: 0 for sid in clean_seeds}
    hop_with_seeds.update(hops)

    edge_rows = conn.execute(
        """
        SELECT id::text, node_a_id::text, node_b_id::text, is_directed, relation_type
        FROM edges
        WHERE repository_id = %s
          AND node_a_id = ANY(%s::uuid[])
          AND node_b_id = ANY(%s::uuid[])
        ORDER BY created_at, id
        """,
        (rid, visited_ids, visited_ids),
    ).fetchall()

    edges: list[dict] = []
    for r in edge_rows:
        a, b = r["node_a_id"], r["node_b_id"]
        directed = bool(r["is_directed"])
        if not directed:
            edge_dir = "undirected"
        else:
            ha = hop_with_seeds.get(a, 999)
            hb = hop_with_seeds.get(b, 999)
            if ha < hb:
                edge_dir = "downstream"
            elif hb < ha:
                edge_dir = "upstream"
            else:
                edge_dir = "lateral"
        edges.append(
            {
                "id": r["id"],
                "node_a_id": a,
                "node_b_id": b,
                "is_directed": directed,
                "relation_type": r["relation_type"],
                "direction_from_seed": edge_dir,
            }
        )

    return {
        "hops": hops,
        "upstream_ids": upstream_ids,
        "downstream_ids": downstream_ids,
        "edges": edges,
    }


def analyze_change_impact(
    conn,
    actor: dict | None,
    repo_id: str,
    *,
    targets: list[str] | None = None,
    files: list[str] | None = None,
    symbols: list[str] | None = None,
    depth: int = 2,
    direction: str = "both",
) -> dict:
    """Resolve seed nodes from targets (name/alias/UUID) and code anchor files/symbols, then traverse impact up to depth (1..2)."""
    repo = get_repo_for_read(conn, repo_id, actor)
    rid = repo["id"]
    max_depth = max(1, min(int(depth), 2))
    dir_mode = _normalize_direction(direction)

    seed_map: dict[str, dict] = {}
    unresolved_targets: list[str] = []

    for raw_target in targets or []:
        if not isinstance(raw_target, str) or not raw_target.strip():
            continue
        try:
            node = resolve_node_ref(conn, rid, raw_target)
            seed_map[node["id"]] = node
        except AppError:
            anchor_matches = lookup_nodes_by_code_anchor(
                conn, actor, rid, file_path=raw_target.strip(), symbol=raw_target.strip()
            )
            if anchor_matches:
                for node in anchor_matches:
                    seed_map.setdefault(node["id"], node)
            else:
                unresolved_targets.append(raw_target.strip())

    for raw_file in files or []:
        if not isinstance(raw_file, str) or not raw_file.strip():
            continue
        file_matches = lookup_nodes_by_code_anchor(conn, actor, rid, file_path=raw_file)
        if file_matches:
            for node in file_matches:
                seed_map.setdefault(node["id"], node)
        else:
            unresolved_targets.append(raw_file.strip())

    for raw_sym in symbols or []:
        if not isinstance(raw_sym, str) or not raw_sym.strip():
            continue
        sym_matches = lookup_nodes_by_code_anchor(conn, actor, rid, symbol=raw_sym)
        if sym_matches:
            for node in sym_matches:
                seed_map.setdefault(node["id"], node)
        else:
            try:
                node = resolve_node_ref(conn, rid, raw_sym.strip())
                seed_map.setdefault(node["id"], node)
            except AppError:
                unresolved_targets.append(raw_sym.strip())

    empty_groups: dict[str, list[dict]] = {
        "rules": [],
        "data_models": [],
        "apis": [],
        "modules": [],
        "workflows": [],
    }
    seed_ids = sorted(seed_map.keys())
    if not seed_ids:
        return {
            "repository_id": rid,
            "depth": max_depth,
            "direction": dir_mode,
            "seed_nodes": [],
            "impacted_nodes": [],
            "hops": {},
            "upstream_ids": [],
            "downstream_ids": [],
            "impacted_by_hop": {"1": [], "2": []},
            "grouped_impact": {},
            "groups": empty_groups,
            **empty_groups,
            "edges": [],
            "unresolved_targets": unresolved_targets,
            "compact_markdown": f"# Change Impact Analysis (depth={max_depth}, direction={dir_mode})\n(Không tìm thấy Node khớp với targets/files/symbols.)",
        }

    traversal = traverse_impact_graph(conn, rid, seed_ids, depth=max_depth, direction=dir_mode)
    hops = traversal["hops"]
    hop_id_map: dict[str, list[str]] = {
        "1": sorted(nid for nid, h in hops.items() if h == 1),
        "2": sorted(nid for nid, h in hops.items() if h == 2),
    }

    impacted_ids = hop_id_map["1"] + hop_id_map["2"]
    node_map: dict[str, dict] = dict(seed_map)
    if impacted_ids:
        fetched = conn.execute(
            _NODES_SELECT + " AND n.id = ANY(%s::uuid[]) ORDER BY n.normalized_name, n.id",
            (rid, impacted_ids),
        ).fetchall()
        for r in fetched:
            node_map[r["id"]] = dict(r)

    seed_nodes = [_compact_node_summary(node_map[nid]) for nid in seed_ids if nid in node_map]
    impacted_by_hop = {
        "1": [_compact_node_summary(node_map[nid]) for nid in hop_id_map["1"] if nid in node_map],
        "2": [_compact_node_summary(node_map[nid]) for nid in hop_id_map["2"] if nid in node_map],
    }

    grouped_impact: dict[str, list[dict]] = {}
    semantic_groups: dict[str, list[dict]] = {
        "rules": [],
        "data_models": [],
        "apis": [],
        "modules": [],
        "workflows": [],
    }
    impacted_nodes: list[dict] = []
    for hop_key in ("1", "2"):
        for item in impacted_by_hop[hop_key]:
            cats = item.get("categories") or []
            meta = item.get("metadata") or {}
            group_key = cats[0] if cats else (meta.get("node_type") or "Uncategorized")
            enriched = {**item, "hop": int(hop_key)}
            grouped_impact.setdefault(group_key, []).append(enriched)
            semantic_groups[_classify_impact_bucket(item)].append(enriched)
            impacted_nodes.append(enriched)

    edges = traversal["edges"]

    md_lines: list[str] = [f"# Change Impact Analysis (depth={max_depth}, direction={dir_mode})"]
    md_lines.append("Seeds: " + ", ".join(f"[[{s['name']}]]" for s in seed_nodes))
    for grp_name, items in grouped_impact.items():
        md_lines.append(f"\n## {grp_name} ({len(items)})")
        for it in items[:6]:
            it_files = ((it.get("metadata") or {}).get("files") or [])[:2]
            f_str = f" [{', '.join(it_files)}]" if it_files else ""
            md_lines.append(f"- [[{it['name']}]] (hop {it['hop']}){f_str}: {(it.get('brief') or '')[:90]}")
    compact_md = "\n".join(md_lines)
    if len(compact_md) > 1600:
        compact_md = compact_md[:1580].rstrip() + "\n... (truncated)"

    return {
        "repository_id": rid,
        "depth": max_depth,
        "direction": dir_mode,
        "seed_nodes": seed_nodes,
        "impacted_nodes": impacted_nodes,
        "hops": hops,
        "upstream_ids": traversal["upstream_ids"],
        "downstream_ids": traversal["downstream_ids"],
        "impacted_by_hop": impacted_by_hop,
        "grouped_impact": grouped_impact,
        "groups": semantic_groups,
        **semantic_groups,
        "edges": edges,
        "unresolved_targets": unresolved_targets,
        "compact_markdown": compact_md,
    }


def ingest_project_blueprint(
    conn,
    actor: dict,
    repo_id: str | None,
    data: dict,
    *,
    authorization_id: str | None = None,
    request_id: str = "",
) -> dict:
    """Delegate blueprint ingestion to import_export.service.ingest_project_blueprint."""
    from knn.modules.import_export import service as io_service

    return io_service.ingest_project_blueprint(
        conn,
        actor,
        repo_id,
        data,
        authorization_id=authorization_id,
        request_id=request_id,
    )


def sync_project_delta(
    conn,
    actor: dict,
    repo_id: str,
    data: dict,
    *,
    authorization_id: str | None = None,
    source: str = "mcp",
    request_id: str = "",
    default_directed: bool = False,
) -> dict:
    """Apply incremental Project P node/section/edge/metadata updates and record node_revisions."""
    from datetime import datetime, timezone

    if not isinstance(data, dict):
        raise AppError(400, "validation_error", "Dữ liệu sync_project_delta phải là đối tượng JSON.")
    repo = get_repo_for_write(conn, repo_id, actor)
    rid = repo["id"]
    now_iso = datetime.now(timezone.utc).isoformat()
    commit_sha = str(data.get("commit_sha") or data.get("last_synced_commit") or "").strip()
    summary = str(data.get("summary") or "").strip()
    raw_nodes = data.get("nodes") or []
    raw_sections = data.get("sections") or data.get("section_patches") or []
    raw_edges = data.get("edges") or []
    raw_top_hashes = data.get("file_hashes")
    if not isinstance(raw_nodes, list) or not isinstance(raw_sections, list) or not isinstance(raw_edges, list):
        raise AppError(400, "validation_error", "Các trường nodes, sections và edges phải là danh sách.")
    if raw_top_hashes is not None and not isinstance(raw_top_hashes, dict):
        raise AppError(400, "validation_error", "Trường file_hashes phải là đối tượng JSON {path: hash}.")

    top_file_hashes: dict[str, str] = {}
    if isinstance(raw_top_hashes, dict):
        for k_raw, v_raw in raw_top_hashes.items():
            if isinstance(k_raw, str) and isinstance(v_raw, str):
                np = _normalize_code_path(k_raw)
                hv = v_raw.strip().lower()
                if np and hv:
                    top_file_hashes[np] = hv

    created_nodes: list[dict] = []
    updated_nodes: list[dict] = []
    revision_ids: list[str] = []

    def _merge_meta(base_meta: dict | None, inc_meta: dict | None) -> dict:
        base = dict(base_meta) if isinstance(base_meta, dict) else {}
        inc = dict(inc_meta) if isinstance(inc_meta, dict) else {}
        out: dict = {}
        for scalar in ("node_type", "commit_sha", "last_synced_at"):
            val = inc.get(scalar) or base.get(scalar)
            if val:
                out[scalar] = val
        if commit_sha:
            out["commit_sha"] = commit_sha
        out["last_synced_at"] = now_iso
        for lk in ("files", "symbols", "endpoints"):
            comb: list[str] = []
            seen: set[str] = set()
            for src_list in (base.get(lk), inc.get(lk)):
                if isinstance(src_list, list):
                    for entry in src_list:
                        if isinstance(entry, str) and entry.strip() and entry not in seen:
                            seen.add(entry)
                            comb.append(entry)
            if comb:
                out[lk] = comb
        merged_hashes: dict[str, str] = {}
        if isinstance(base.get("file_hashes"), dict):
            merged_hashes.update(base["file_hashes"])
        if top_file_hashes and out.get("files"):
            for fp in out["files"]:
                np = _normalize_code_path(fp)
                if np in top_file_hashes:
                    merged_hashes[np] = top_file_hashes[np]
        if isinstance(inc.get("file_hashes"), dict):
            merged_hashes.update(inc["file_hashes"])
        if merged_hashes:
            out["file_hashes"] = merged_hashes
        return normalize_node_metadata(out)

    for item in raw_nodes:
        if not isinstance(item, dict):
            raise AppError(400, "validation_error", "Mỗi phần tử trong nodes phải là đối tượng.")
        ref = item.get("node_id") or item.get("node_ref") or item.get("name") or item.get("node")
        if not isinstance(ref, str) or not ref.strip():
            raise AppError(400, "validation_error", "Mỗi Node trong sync_project_delta cần có name, node, node_id hoặc node_ref.")

        existing: dict | None = None
        try:
            resolved = resolve_node_ref(conn, rid, ref.strip())
            existing = get_node(conn, actor, rid, resolved["id"])
        except AppError as exc:
            if exc.status != 404:
                raise

        inc_meta_raw = dict(item.get("metadata")) if isinstance(item.get("metadata"), dict) else {}
        for k in ("node_type", "files", "symbols", "endpoints", "commit_sha", "file_hashes", "last_synced_at"):
            if item.get(k) is not None:
                inc_meta_raw[k] = item[k]

        resolved_neighbors: list[str] | None = None
        if isinstance(item.get("neighbors"), list):
            resolved_neighbors = []
            for nb_ref in item["neighbors"]:
                if isinstance(nb_ref, str) and nb_ref.strip():
                    nb_node = resolve_node_ref(conn, rid, nb_ref.strip())
                    if nb_node["id"] not in resolved_neighbors:
                        resolved_neighbors.append(nb_node["id"])

        inline_sec_title = _extract_section_title(item)
        has_inline_sec = isinstance(inline_sec_title, str) and bool(inline_sec_title.strip())
        if existing is None:
            if item.get("description") is not None:
                raw_desc = item["description"]
            elif not has_inline_sec and item.get("content") is not None:
                raw_desc = item["content"]
            elif item.get("append_description") is not None:
                raw_desc = item["append_description"]
            else:
                raw_desc = ""
            create_payload: dict = {
                "name": str(item.get("name") or ref).strip(),
                "brief": item.get("brief") or "",
                "description": raw_desc,
            }
            for opt in ("aliases", "categories", "sections", "auto_link"):
                if item.get(opt) is not None:
                    create_payload[opt] = item[opt]
            if isinstance(inline_sec_title, str) and inline_sec_title.strip() and "sections" not in create_payload:
                create_payload["sections"] = [
                    {"title": inline_sec_title.strip(), "content": str(item.get("content") or "")}
                ]
            if resolved_neighbors is not None:
                create_payload["neighbors"] = resolved_neighbors
            merged_meta = _merge_meta(None, inc_meta_raw)
            if merged_meta:
                create_payload["metadata"] = merged_meta
            created = create_node(conn, actor, rid, create_payload)
            rev = record_revision(
                conn,
                repo_id=rid,
                node_id=created["id"],
                actor_id=actor["id"],
                authorization_id=authorization_id,
                source=source,
                operation="sync_project_delta.create_node",
                before_snapshot=None,
                after_snapshot=created,
            )
            created_nodes.append({"id": created["id"], "name": created["name"], "version": created["version"]})
            revision_ids.append(rev["id"])
        else:
            before_snap = existing
            current = existing
            mutated_node = False
            if (isinstance(inline_sec_title, str) and inline_sec_title.strip()) or item.get("append_description"):
                patch_payload: dict = {}
                if isinstance(inline_sec_title, str) and inline_sec_title.strip():
                    patch_payload["section_title"] = inline_sec_title.strip()
                    patch_payload["content"] = item.get("content") if item.get("content") is not None else ""
                    patch_payload["action"] = item.get("action") or "upsert"
                if item.get("append_description"):
                    patch_payload["append_description"] = item["append_description"]
                current = patch_node_section(conn, actor, rid, current["id"], patch_payload)
                mutated_node = True

            raw_node_sections = item.get("sections")
            if raw_node_sections is not None and not item.get("replace_sections"):
                if not isinstance(raw_node_sections, list):
                    raise AppError(400, "validation_error", "Danh sách nội dung phụ không hợp lệ.")
                for sec_entry in raw_node_sections:
                    if not isinstance(sec_entry, dict):
                        raise AppError(400, "validation_error", "Mỗi phần nội dung phụ phải là đối tượng.")
                    sec_t = _extract_section_title(sec_entry)
                    if not (isinstance(sec_t, str) and sec_t.strip()) and not sec_entry.get("append_description"):
                        continue
                    sec_payload = {
                        **sec_entry,
                        "action": sec_entry.get("action") or "upsert",
                    }
                    if isinstance(sec_t, str) and sec_t.strip():
                        sec_payload["section_title"] = sec_t.strip()
                    current = patch_node_section(conn, actor, rid, current["id"], sec_payload)
                    mutated_node = True

            update_payload: dict = {}
            has_explicit_ref = any(
                isinstance(item.get(k), str) and item.get(k).strip()
                for k in ("node_id", "node_ref", "node")
            )
            for opt in ("name", "brief", "description", "aliases", "categories", "auto_link"):
                if opt == "name" and not has_explicit_ref:
                    continue
                if item.get(opt) is not None:
                    update_payload[opt] = item[opt]
            if not has_inline_sec and item.get("description") is None and item.get("content") is not None:
                update_payload["description"] = item["content"]
            if raw_node_sections is not None and item.get("replace_sections"):
                update_payload["sections"] = raw_node_sections
            if resolved_neighbors is not None:
                update_payload["neighbors"] = resolved_neighbors
            if inc_meta_raw or commit_sha:
                update_payload["metadata"] = _merge_meta(current.get("metadata"), inc_meta_raw)
            if update_payload:
                update_payload["version"] = current["version"]
                current = update_node(conn, actor, rid, current["id"], update_payload)
                mutated_node = True

            if mutated_node:
                rev = record_revision(
                    conn,
                    repo_id=rid,
                    node_id=current["id"],
                    actor_id=actor["id"],
                    authorization_id=authorization_id,
                    source=source,
                    operation="sync_project_delta.update_node",
                    before_snapshot=before_snap,
                    after_snapshot=current,
                )
                updated_nodes.append({"id": current["id"], "name": current["name"], "version": current["version"]})
                revision_ids.append(rev["id"])

    for sec_patch in raw_sections:
        if not isinstance(sec_patch, dict):
            continue
        target_ref = sec_patch.get("node_ref") or sec_patch.get("node_id") or sec_patch.get("name") or sec_patch.get("node")
        if not isinstance(target_ref, str) or not target_ref.strip():
            continue
        resolved = resolve_node_ref(conn, rid, target_ref.strip())
        before_snap = get_node(conn, actor, rid, resolved["id"])
        patched = patch_node_section(conn, actor, rid, resolved["id"], sec_patch)
        rev = record_revision(
            conn,
            repo_id=rid,
            node_id=patched["id"],
            actor_id=actor["id"],
            authorization_id=authorization_id,
            source=source,
            operation="sync_project_delta.patch_section",
            before_snapshot=before_snap,
            after_snapshot=patched,
        )
        updated_nodes.append({"id": patched["id"], "name": patched["name"], "version": patched["version"]})
        revision_ids.append(rev["id"])

    applied_edges: list[dict] = []
    for edge in raw_edges:
        if not isinstance(edge, dict):
            continue
        src = edge.get("from") or edge.get("source")
        dst = edge.get("to") or edge.get("target")
        action = (edge.get("action") or "create").strip().lower()
        if not isinstance(src, str) or not isinstance(dst, str) or action not in ("create", "remove"):
            continue
        src_node = resolve_node_ref(conn, rid, src.strip())
        dst_node = resolve_node_ref(conn, rid, dst.strip())
        if src_node["id"] == dst_node["id"]:
            continue
        raw_dir = edge.get("is_directed")
        is_directed = bool(default_directed) if raw_dir is None else bool(raw_dir)
        raw_rel = edge.get("relation_type") or edge.get("relation") or edge.get("label")
        rel_type = normalize_relation_type(
            raw_rel if isinstance(raw_rel, str) else None,
            default="depends_on" if is_directed else "related",
        )
        has_explicit_rel = bool(raw_rel)
        if action == "create":
            upsert_edge(
                conn,
                rid,
                src_node["id"],
                dst_node["id"],
                source="manual",
                is_directed=is_directed,
                relation_type=rel_type,
            )
            _bump_nodes(conn, rid, actor["id"], {src_node["id"], dst_node["id"]})
        else:
            if has_explicit_rel or "is_directed" in edge:
                if is_directed:
                    conn.execute(
                        """
                        DELETE FROM edges
                        WHERE repository_id = %s
                          AND is_directed = true
                          AND node_a_id = %s
                          AND node_b_id = %s
                          AND lower(btrim(relation_type)) = lower(btrim(%s))
                        """,
                        (rid, src_node["id"], dst_node["id"], rel_type),
                    )
                else:
                    conn.execute(
                        """
                        DELETE FROM edges
                        WHERE repository_id = %s
                          AND is_directed = false
                          AND (
                              (node_a_id = %s AND node_b_id = %s)
                              OR (node_a_id = %s AND node_b_id = %s)
                          )
                          AND lower(btrim(relation_type)) = lower(btrim(%s))
                        """,
                        (rid, src_node["id"], dst_node["id"], dst_node["id"], src_node["id"], rel_type),
                    )
            else:
                conn.execute(
                    """
                    DELETE FROM edges
                    WHERE repository_id = %s
                      AND ((node_a_id = %s AND node_b_id = %s) OR (node_a_id = %s AND node_b_id = %s))
                    """,
                    (rid, src_node["id"], dst_node["id"], dst_node["id"], src_node["id"]),
                )
            _bump_nodes(conn, rid, actor["id"], {src_node["id"], dst_node["id"]})
        applied_edges.append(
            {
                "from": src_node["name"],
                "to": dst_node["name"],
                "action": action,
                "is_directed": is_directed,
                "relation_type": rel_type,
            }
        )

    meta_row = conn.execute(
        "SELECT COALESCE(metadata, '{}'::jsonb) AS metadata, version FROM repositories WHERE id = %s",
        (rid,),
    ).fetchone()
    repo_meta = dict(meta_row["metadata"]) if meta_row and isinstance(meta_row["metadata"], dict) else {}
    repo_meta["last_synced_at"] = datetime.now(timezone.utc).isoformat()
    if commit_sha:
        repo_meta["last_synced_commit"] = commit_sha
    updated_repo_row = conn.execute(
        """
        UPDATE repositories
        SET metadata = %s::jsonb, version = version + 1, updated_at = now()
        WHERE id = %s
        RETURNING version
        """,
        (json.dumps(repo_meta, ensure_ascii=False, default=str), rid),
    ).fetchone()
    cache.invalidate_repo(rid)
    new_version = updated_repo_row["version"] if updated_repo_row else (repo["version"] + 1)

    if not revision_ids:
        rev = record_revision(
            conn,
            repo_id=rid,
            node_id=None,
            actor_id=actor["id"],
            authorization_id=authorization_id,
            source=source,
            operation="sync_project_delta",
            before_snapshot={"version": repo["version"]},
            after_snapshot={"version": new_version, "commit_sha": commit_sha, "applied_edges": applied_edges},
        )
        revision_ids.append(rev["id"])

    return {
        "mode": "auto_applied",
        "repository_id": rid,
        "version": new_version,
        "repository_version": new_version,
        "commit_sha": commit_sha,
        "summary": summary,
        "created_nodes": created_nodes,
        "updated_nodes": updated_nodes,
        "applied_edges": applied_edges,
        "revision_ids": revision_ids,
        "repository_metadata": repo_meta,
    }
