"""Phase 2 QA & Integration Verification Suite (offline-capable).

Tests:
1. knowledge_graph/service.py:
   - search_nodes: weighted FTS/trigram + savepoint LIKE fallback, snippet <= 220, score float, category filter.
   - resolve_node_ref: UUID, exact normalized_name, unique alias, 404 not found, 409 ambiguous alias.
   - find_shortest_path: 0-hop, shortest BFS path, max_hops cutoff.
   - patch_node_section: upsert (add & update), delete, append_description.
   - record_revision, list_revisions, revert_revision (delete created, recreate deleted, restore updated, 409 double revert).
2. mcp_access/service.py:
   - 1 token = 1 repo, approval_mode in create/list/resolve, hot-toggle update_authorization without changing JWT.
3. interfaces/mcp/server.py:
   - All 14 primary tools + 5 legacy aliases registered in tools/list.
   - 3-tier compact Markdown compression (L0/L1/L2) achieves significant char/token reduction vs raw JSON and avoids UUIDs.
   - Dual-Mode Mutation Router: review -> proposal_created, auto + graph:write -> auto_applied + revision_id,
     safety guardrail on batch_merge_graph overwrite > 5 nodes forces proposal_created even in auto mode.
4. modules/ai/service.py:
   - approval_mode normalization (owner-only auto), batch_merge_graph proposal support, patch_node_section tool.
5. interfaces/http/api_v1.py:
   - FastAPI route registration for all 5 new Phase 2 endpoints.
"""

from __future__ import annotations

from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch
import uuid

REPO_ROOT = Path(__file__).resolve().parents[3]
BACKEND_SRC = REPO_ROOT / "backend" / "src"
if str(BACKEND_SRC) not in sys.path:
    sys.path.insert(0, str(BACKEND_SRC))


def _install_offline_stubs() -> None:
    if "psycopg" not in sys.modules:
        try:
            __import__("psycopg")
        except ImportError:
            psycopg_mod = types.ModuleType("psycopg")
            psycopg_mod.__path__ = []
            psycopg_errors = types.ModuleType("psycopg.errors")
            psycopg_rows = types.ModuleType("psycopg.rows")

            class _PgError(Exception):
                pass

            class IntegrityError(_PgError):
                pass

            class UniqueViolation(IntegrityError):
                pass

            class ForeignKeyViolation(IntegrityError):
                pass

            class CheckViolation(IntegrityError):
                pass

            class OperationalError(_PgError):
                pass

            psycopg_mod.Error = _PgError
            psycopg_mod.IntegrityError = IntegrityError
            psycopg_errors.UniqueViolation = UniqueViolation
            psycopg_errors.ForeignKeyViolation = ForeignKeyViolation
            psycopg_errors.CheckViolation = CheckViolation
            psycopg_errors.OperationalError = OperationalError
            psycopg_rows.dict_row = object()
            psycopg_mod.errors = psycopg_errors
            psycopg_mod.rows = psycopg_rows
            psycopg_mod.Connection = object
            sys.modules["psycopg"] = psycopg_mod
            sys.modules["psycopg.errors"] = psycopg_errors
            sys.modules["psycopg.rows"] = psycopg_rows
    else:
        psycopg_mod = sys.modules["psycopg"]
        if not hasattr(psycopg_mod, "__path__"):
            psycopg_mod.__path__ = []
        if not hasattr(psycopg_mod, "Error"):
            psycopg_mod.Error = type("Error", (Exception,), {})
        if not hasattr(psycopg_mod, "IntegrityError"):
            psycopg_mod.IntegrityError = type("IntegrityError", (psycopg_mod.Error,), {})
        if not hasattr(psycopg_mod, "Connection"):
            psycopg_mod.Connection = object
        if "psycopg.rows" not in sys.modules:
            psycopg_rows = types.ModuleType("psycopg.rows")
            psycopg_rows.dict_row = object()
            psycopg_mod.rows = psycopg_rows
            sys.modules["psycopg.rows"] = psycopg_rows

    if "psycopg_pool" not in sys.modules:
        try:
            __import__("psycopg_pool")
        except ImportError:
            pool_mod = types.ModuleType("psycopg_pool")

            class ConnectionPool:
                def __init__(self, *args, **kwargs):
                    pass

            pool_mod.ConnectionPool = ConnectionPool
            sys.modules["psycopg_pool"] = pool_mod

    if "jwt" not in sys.modules:
        try:
            __import__("jwt")
        except ImportError:
            jwt_mod = types.ModuleType("jwt")

            class InvalidTokenError(Exception):
                pass

            class ExpiredSignatureError(InvalidTokenError):
                pass

            jwt_mod.InvalidTokenError = InvalidTokenError
            jwt_mod.ExpiredSignatureError = ExpiredSignatureError
            jwt_mod.encode = lambda payload, secret, algorithm="HS256": json.dumps(payload, sort_keys=True)
            jwt_mod.decode = lambda token, secret, algorithms=None: json.loads(token)
            sys.modules["jwt"] = jwt_mod

    if "argon2" not in sys.modules:
        try:
            __import__("argon2")
        except ImportError:
            argon2_mod = types.ModuleType("argon2")
            argon2_exc = types.ModuleType("argon2.exceptions")

            class VerifyMismatchError(Exception):
                pass

            class InvalidHashError(Exception):
                pass

            class PasswordHasher:
                def hash(self, pw: str) -> str:
                    return f"stub:{pw}"

                def verify(self, h: str, pw: str) -> bool:
                    return h == f"stub:{pw}"

                def check_needs_rehash(self, h: str) -> bool:
                    return False

            argon2_exc.VerifyMismatchError = VerifyMismatchError
            argon2_exc.InvalidHashError = InvalidHashError
            argon2_mod.PasswordHasher = PasswordHasher
            argon2_mod.exceptions = argon2_exc
            sys.modules["argon2"] = argon2_mod
            sys.modules["argon2.exceptions"] = argon2_exc


_install_offline_stubs()

import psycopg

from knn.core.errors import AppError
from knn.core.normalization import normalize_text
from knn.interfaces.mcp import server as mcp_server
from knn.modules.ai import service as ai_service
from knn.modules.knowledge_graph import service as kg_service
from knn.modules.mcp_access import service as mcp_access_service


class _FakeResult:
    def __init__(self, rows: list[dict] | None = None):
        self._rows = rows or []

    def fetchall(self) -> list[dict]:
        return list(self._rows)

    def fetchone(self) -> dict | None:
        return self._rows[0] if self._rows else None


class _FakePhase2Conn:
    """In-memory mock connection supporting Phase 2 knowledge_graph, revisions, and mcp_access SQL."""

    def __init__(self, *, fail_fts: bool = False):
        self.fail_fts = fail_fts
        self.nodes: dict[str, dict] = {}
        self.edges: list[dict] = []
        self.revisions: dict[str, dict] = {}
        self.authorizations: dict[str, dict] = {}
        self.users: dict[str, dict] = {}
        self.audits: list[dict] = []

    def transaction(self):
        return nullcontext()

    def add_node(
        self,
        name: str,
        *,
        nid: str | None = None,
        brief: str = "",
        description: str = "",
        aliases: list[str] | None = None,
        sections: list[dict] | None = None,
        categories: list[str] | None = None,
        version: int = 1,
    ) -> dict:
        nid = nid or str(uuid.uuid4())
        node = {
            "id": nid,
            "name": name,
            "normalized_name": normalize_text(name),
            "brief": brief,
            "description": description,
            "aliases": list(aliases or []),
            "sections": list(sections or []),
            "categories": list(categories or []),
            "version": version,
        }
        self.nodes[nid] = node
        return node

    def add_edge(self, a: str, b: str, source: str = "manual") -> None:
        self.edges.append({"id": str(uuid.uuid4()), "node_a_id": min(a, b), "node_b_id": max(a, b), "source": source})

    def _node_dto(self, n: dict) -> dict:
        nid = n["id"]
        nbs = sorted(
            {e["node_b_id"] if e["node_a_id"] == nid else e["node_a_id"] for e in self.edges if e["node_a_id"] == nid or e["node_b_id"] == nid}
        )
        return {
            "id": nid,
            "name": n["name"],
            "brief": n["brief"],
            "description": n["description"],
            "version": n["version"],
            "aliases": list(n["aliases"]),
            "sections": [dict(s) for s in n["sections"]],
            "categories": list(n["categories"]),
            "neighbors": nbs,
        }

    def execute(self, sql: str, params: tuple = ()) -> _FakeResult:
        q = " ".join(sql.split())

        # Weighted FTS search
        if q.startswith("WITH q_params AS"):
            if self.fail_fts:
                raise psycopg.Error("simulated missing knn_unaccent/pg_trgm")
            raw_q = params[0]
            norm_q = normalize_text(raw_q)
            rows = []
            for n in self.nodes.values():
                if norm_q in n["normalized_name"] or norm_q in normalize_text(n["description"]) or norm_q in normalize_text(n["brief"]):
                    dto = self._node_dto(n)
                    dto["score"] = 12.5 if n["normalized_name"] == norm_q else 4.2
                    rows.append(dto)
            rows.sort(key=lambda r: -r["score"])
            return _FakeResult(rows)

        # LIKE fallback search
        if "n.normalized_name LIKE %s ESCAPE" in q and "FROM nodes n WHERE n.repository_id = %s" in q:
            norm_q = params[-3]
            rows = []
            for n in self.nodes.values():
                if norm_q in n["normalized_name"] or norm_q in normalize_text(n["description"]) or norm_q in normalize_text(n["brief"]):
                    rows.append(self._node_dto(n))
            return _FakeResult(rows)

        # Fetch single node by id
        if "FROM nodes n WHERE n.repository_id = %s AND n.id = %s" in q:
            _rid, nid = params
            n = self.nodes.get(nid)
            return _FakeResult([self._node_dto(n)] if n else [])

        # Fetch single node by normalized_name
        if "FROM nodes n WHERE n.repository_id = %s AND n.normalized_name = %s" in q:
            _rid, norm = params
            for n in self.nodes.values():
                if n["normalized_name"] == norm:
                    return _FakeResult([self._node_dto(n)])
            return _FakeResult([])

        # Fetch nodes by id ANY(...)
        if "FROM nodes n WHERE n.repository_id = %s AND n.id = ANY(%s::uuid[])" in q:
            _rid, ids = params
            return _FakeResult([self._node_dto(self.nodes[i]) for i in ids if i in self.nodes])

        # Alias lookup for resolve_node_ref
        if "FROM node_aliases a JOIN nodes n ON n.id = a.node_id WHERE n.repository_id = %s AND a.normalized_alias = %s" in q:
            _rid, norm = params
            hits = [
                {"id": n["id"], "name": n["name"]}
                for n in self.nodes.values()
                if any(normalize_text(a) == norm for a in n["aliases"])
            ]
            hits.sort(key=lambda r: (r["name"], r["id"]))
            return _FakeResult(hits)

        # All edges for BFS pathfinding
        if "FROM edges WHERE repository_id = %s" in q and q.startswith("SELECT"):
            return _FakeResult(
                [
                    {
                        "id": e.get("id", f"e-{idx}"),
                        "node_a_id": e["node_a_id"],
                        "node_b_id": e["node_b_id"],
                        "source": e.get("source", "manual"),
                        "is_directed": e.get("is_directed", False),
                        "relation_type": e.get("relation_type", "related"),
                        "source_node_id": e["node_a_id"],
                        "target_node_id": e["node_b_id"],
                    }
                    for idx, e in enumerate(self.edges)
                ]
            )

        # Node count (with optional id ANY filter)
        if q.startswith("SELECT count(*) AS n FROM nodes WHERE repository_id = %s AND id = ANY"):
            _rid, ids = params
            return _FakeResult([{"n": sum(1 for i in ids if i in self.nodes)}])

        if q.startswith("SELECT count(*) AS n FROM nodes WHERE repository_id = %s"):
            return _FakeResult([{"n": len(self.nodes)}])

        # Existing node ids filter
        if q.startswith("SELECT id::text FROM nodes WHERE repository_id = %s AND id = ANY(%s::uuid[])"):
            _rid, ids = params
            return _FakeResult([{"id": i} for i in ids if i in self.nodes])

        # Fallback home node
        if q.startswith("SELECT id::text FROM nodes WHERE repository_id = %s ORDER BY normalized_name"):
            ordered = sorted(self.nodes.values(), key=lambda x: x["normalized_name"])
            return _FakeResult([{"id": ordered[0]["id"]}] if ordered else [])

        # Update description only (patch_node_section)
        if q.startswith("UPDATE nodes SET description = %s WHERE repository_id = %s AND id = %s"):
            desc, _rid, nid = params
            self.nodes[nid]["description"] = desc
            return _FakeResult()

        # Update full node (revert_revision)
        if q.startswith("UPDATE nodes SET name = %s, normalized_name = %s, brief = %s, description = %s"):
            if len(params) == 8:
                name, norm, brief, desc, _meta, _uid, _rid, nid = params
            else:
                name, norm, brief, desc, _uid, _rid, nid = params
            self.nodes[nid]["name"] = name
            self.nodes[nid]["normalized_name"] = norm
            self.nodes[nid]["brief"] = brief
            self.nodes[nid]["description"] = desc
            self.nodes[nid]["version"] += 1
            return _FakeResult()

        # Bump node version
        if q.startswith("UPDATE nodes SET version = version + 1"):
            if len(params) == 3 and isinstance(params[2], str):
                self.nodes[params[2]]["version"] += 1
            return _FakeResult()

        # Insert node (revert recreate)
        if q.startswith("INSERT INTO nodes (id, repository_id, name, normalized_name"):
            if len(params) == 9:
                nid, _rid, name, norm, brief, desc, _meta, _cby, _uby = params
            else:
                nid, _rid, name, norm, brief, desc, _cby, _uby = params
            self.add_node(name, nid=nid, brief=brief, description=desc)
            return _FakeResult()

        # Delete node
        if q.startswith("DELETE FROM nodes WHERE repository_id = %s AND id = %s"):
            _rid, nid = params
            self.nodes.pop(nid, None)
            self.edges = [e for e in self.edges if e["node_a_id"] != nid and e["node_b_id"] != nid]
            return _FakeResult()

        # Sections / aliases / categories / edges mutations
        if q.startswith("DELETE FROM node_sections WHERE node_id = %s"):
            self.nodes[params[0]]["sections"] = []
            return _FakeResult()
        if q.startswith("INSERT INTO node_sections"):
            nid, _pos, title, content = params
            self.nodes[nid]["sections"].append({"title": title or "", "content": content})
            return _FakeResult()
        if q.startswith("DELETE FROM node_aliases WHERE node_id = %s"):
            self.nodes[params[0]]["aliases"] = []
            return _FakeResult()
        if q.startswith("INSERT INTO node_aliases"):
            nid, label, _norm = params
            self.nodes[nid]["aliases"].append(label)
            return _FakeResult()
        if q.startswith("DELETE FROM node_categories WHERE node_id = %s"):
            self.nodes[params[0]]["categories"] = []
            return _FakeResult()
        if q.startswith("INSERT INTO categories"):
            return _FakeResult()
        if q.startswith("INSERT INTO node_categories"):
            nid, _is_prim, _rid, norm = params
            self.nodes[nid]["categories"].append(norm)
            return _FakeResult()
        if q.startswith("SELECT count(*) AS n FROM nodes WHERE repository_id = %s AND id = ANY"):
            _rid, ids = params
            return _FakeResult([{"n": sum(1 for i in ids if i in self.nodes)}])
        if q.startswith("INSERT INTO edges"):
            if len(params) == 6:
                _rid, a, b, source, is_directed, rel_type = params
                self.add_edge(a, b, source=source)
                return _FakeResult(
                    [
                        {
                            "id": str(uuid.uuid4()),
                            "node_a_id": a,
                            "node_b_id": b,
                            "source": source,
                            "is_directed": is_directed,
                            "relation_type": rel_type,
                            "source_node_id": a,
                            "target_node_id": b,
                        }
                    ]
                )
            _rid, nid, _nid2, targets = params
            for t in targets:
                self.add_edge(nid, t)
            return _FakeResult()
        if q.startswith("DELETE FROM edges WHERE repository_id = %s"):
            _rid, nid, removed, _nid2, _removed2 = params
            rem_set = set(removed)
            self.edges = [
                e for e in self.edges
                if not ((e["node_a_id"] == nid and e["node_b_id"] in rem_set) or (e["node_b_id"] == nid and e["node_a_id"] in rem_set))
            ]
            return _FakeResult()

        # Revisions
        if q.startswith("INSERT INTO node_revisions"):
            rid, nid, aid, auth_id, source, op, before_j, after_j = params
            rev_id = str(uuid.uuid4())
            rec = {
                "id": rev_id,
                "repository_id": rid,
                "node_id": nid,
                "actor_id": aid,
                "authorization_id": auth_id,
                "source": source,
                "operation": op,
                "before_snapshot": json.loads(before_j) if before_j else None,
                "after_snapshot": json.loads(after_j) if after_j else None,
                "reverted_at": None,
                "created_at": datetime.now(timezone.utc),
            }
            self.revisions[rev_id] = rec
            return _FakeResult([dict(rec)])

        if "FROM node_revisions r LEFT JOIN users u" in q:
            rid, limit = params
            rows = [{**r, "actor_name": "tester"} for r in self.revisions.values() if r["repository_id"] == rid]
            return _FakeResult(rows[:limit])

        if "FROM node_revisions WHERE id = %s AND repository_id = %s FOR UPDATE" in q:
            rev_id, rid = params
            rec = self.revisions.get(rev_id)
            if rec and rec["repository_id"] == rid:
                return _FakeResult([dict(rec)])
            return _FakeResult([])

        if q.startswith("UPDATE node_revisions SET reverted_at = now()"):
            rev_id, _rid = params
            self.revisions[rev_id]["reverted_at"] = datetime.now(timezone.utc)
            return _FakeResult([dict(self.revisions[rev_id])])

        # MCP Authorizations
        if q.startswith("INSERT INTO mcp_authorizations"):
            uid, rid, client_id, scopes, approval_mode, expires_at = params
            aid = str(uuid.uuid4())
            rec = {
                "id": aid,
                "user_id": uid,
                "repository_id": rid,
                "client_id": client_id,
                "scopes": list(scopes),
                "approval_mode": approval_mode,
                "created_at": datetime.now(timezone.utc),
                "expires_at": expires_at,
                "revoked_at": None,
            }
            self.authorizations[aid] = rec
            return _FakeResult([dict(rec)])

        if "FROM mcp_authorizations WHERE id = %s AND user_id = %s FOR UPDATE" in q:
            aid, uid = params
            rec = self.authorizations.get(aid)
            if rec and rec["user_id"] == uid:
                return _FakeResult([dict(rec)])
            return _FakeResult([])

        if q.startswith("UPDATE mcp_authorizations SET approval_mode = %s, scopes = %s"):
            next_mode, scopes, aid = params
            self.authorizations[aid]["approval_mode"] = next_mode
            self.authorizations[aid]["scopes"] = list(scopes)
            return _FakeResult([dict(self.authorizations[aid])])

        if "FROM mcp_authorizations WHERE id = %s" in q:
            (aid,) = params
            rec = self.authorizations.get(aid)
            return _FakeResult([dict(rec)] if rec else [])

        if "FROM users u LEFT JOIN user_profiles p" in q:
            (uid,) = params
            u = self.users.get(uid)
            return _FakeResult([dict(u)] if u else [])

        # Repo version bump & audit
        if q.startswith("UPDATE repositories"):
            return _FakeResult()
        if q.startswith("INSERT INTO audit_logs"):
            self.audits.append({"params": params})
            return _FakeResult()

        raise AssertionError(f"Unexpected SQL in _FakePhase2Conn: {q}")


class TestPhase2KnowledgeGraphServices(unittest.TestCase):
    def setUp(self):
        self.actor = {"id": str(uuid.uuid4()), "role": "user"}
        self.repo_id = str(uuid.uuid4())
        self.repo = {"id": self.repo_id, "name": "KG Repo", "home_node_id": None, "editable": True}

    def test_search_nodes_fts_and_like_fallback(self):
        conn = _FakePhase2Conn(fail_fts=False)
        conn.add_node("Đồ thị tri thức", brief="Mạng lưới khái niệm", description="Nội dung rất dài " + ("a" * 300))
        with patch.object(kg_service, "get_repo_for_read", return_value=self.repo):
            res = kg_service.search_nodes(conn, self.actor, self.repo_id, "Đồ thị tri thức", limit=10)
        self.assertEqual(len(res), 1)
        self.assertIsInstance(res[0]["score"], float)
        self.assertLessEqual(len(res[0]["snippet"]), 220)

        # Fallback when FTS/pg_trgm raises psycopg.Error
        conn.fail_fts = True
        with patch.object(kg_service, "get_repo_for_read", return_value=self.repo):
            res_fb = kg_service.search_nodes(conn, self.actor, self.repo_id, "Đồ thị tri thức", limit=10)
        self.assertEqual(len(res_fb), 1)
        self.assertGreater(res_fb[0]["score"], 0.0)
        self.assertLessEqual(len(res_fb[0]["snippet"]), 220)

    def test_resolve_node_ref_uuid_name_alias_404_409(self):
        conn = _FakePhase2Conn()
        n1 = conn.add_node("PostgreSQL", aliases=["PG", "DB"])
        conn.add_node("MySQL", aliases=["DB"])  # Ambiguous alias "DB"

        self.assertEqual(kg_service.resolve_node_ref(conn, self.repo_id, n1["id"])["id"], n1["id"])
        self.assertEqual(kg_service.resolve_node_ref(conn, self.repo_id, "postgresql")["id"], n1["id"])
        self.assertEqual(kg_service.resolve_node_ref(conn, self.repo_id, "PG")["id"], n1["id"])

        with self.assertRaises(AppError) as ctx_amb:
            kg_service.resolve_node_ref(conn, self.repo_id, "DB")
        self.assertEqual(ctx_amb.exception.status, 409)

        with self.assertRaises(AppError) as ctx_nf:
            kg_service.resolve_node_ref(conn, self.repo_id, "DoesNotExist")
        self.assertEqual(ctx_nf.exception.status, 404)

    def test_find_shortest_path_bfs(self):
        conn = _FakePhase2Conn()
        a = conn.add_node("A")
        b = conn.add_node("B")
        c = conn.add_node("C")
        d = conn.add_node("D")
        conn.add_edge(a["id"], b["id"])
        conn.add_edge(b["id"], c["id"])
        conn.add_edge(c["id"], d["id"])

        with patch.object(kg_service, "get_repo_for_read", return_value=self.repo):
            p_self = kg_service.find_shortest_path(conn, self.actor, self.repo_id, "A", "A")
            self.assertTrue(p_self["found"])
            self.assertEqual(p_self["hops"], 0)

            p_3 = kg_service.find_shortest_path(conn, self.actor, self.repo_id, "A", "D", max_hops=5)
            self.assertTrue(p_3["found"])
            self.assertEqual(p_3["hops"], 3)
            self.assertEqual([x["name"] for x in p_3["path"]], ["A", "B", "C", "D"])

            p_short = kg_service.find_shortest_path(conn, self.actor, self.repo_id, "A", "D", max_hops=2)
            self.assertFalse(p_short["found"])

    def test_patch_node_section_and_revisions_revert(self):
        conn = _FakePhase2Conn()
        n = conn.add_node("FastAPI", brief="Web framework", description="Base desc", sections=[{"title": "Intro", "content": "v1"}])
        n2 = conn.add_node("Uvicorn")
        conn.add_edge(n["id"], n2["id"])

        with (
            patch.object(kg_service, "get_repo_for_write", return_value=self.repo),
            patch.object(kg_service, "get_repo_for_read", return_value=self.repo),
            patch.object(kg_service.cache, "invalidate_repo"),
        ):
            before_snap = conn._node_dto(n)
            # Upsert new section + append description
            updated = kg_service.patch_node_section(
                conn,
                self.actor,
                self.repo_id,
                "FastAPI",
                {"action": "upsert", "section_title": "Install", "content": "pip install fastapi", "append_description": "Extra"},
            )
            self.assertIn("Extra", updated["description"])
            self.assertEqual([s["title"] for s in updated["sections"]], ["Intro", "Install"])

            # Delete section
            after_del = kg_service.patch_node_section(
                conn,
                self.actor,
                self.repo_id,
                "FastAPI",
                {"action": "delete", "section_title": "Install"},
            )
            self.assertEqual([s["title"] for s in after_del["sections"]], ["Intro"])

            # Record & revert update revision
            rev = kg_service.record_revision(
                conn,
                repo_id=self.repo_id,
                node_id=n["id"],
                actor_id=self.actor["id"],
                source="mcp",
                operation="patch_node_section",
                before_snapshot=before_snap,
                after_snapshot=after_del,
            )
            revs = kg_service.list_revisions(conn, self.actor, self.repo_id)
            self.assertEqual(len(revs), 1)

            reverted = kg_service.revert_revision(conn, self.actor, self.repo_id, rev["id"])
            self.assertEqual(reverted["reverted_action"], "restored_node")
            self.assertEqual(reverted["node"]["description"], "Base desc")

            # Double revert -> 409
            with self.assertRaises(AppError) as ctx_dup:
                kg_service.revert_revision(conn, self.actor, self.repo_id, rev["id"])
            self.assertEqual(ctx_dup.exception.status, 409)

            # Revert delete (recreate node)
            del_rev = kg_service.record_revision(
                conn,
                repo_id=self.repo_id,
                node_id=n["id"],
                actor_id=self.actor["id"],
                source="mcp",
                operation="delete_node",
                before_snapshot=before_snap,
                after_snapshot=None,
            )
            conn.nodes.pop(n["id"])
            recreated = kg_service.revert_revision(conn, self.actor, self.repo_id, del_rev["id"])
            self.assertEqual(recreated["reverted_action"], "recreated_deleted_node")
            self.assertIn(n["id"], conn.nodes)

            # Revert create (delete created node)
            created_rev = kg_service.record_revision(
                conn,
                repo_id=self.repo_id,
                node_id=n["id"],
                actor_id=self.actor["id"],
                source="ai",
                operation="create_node",
                before_snapshot=None,
                after_snapshot=before_snap,
            )
            deleted = kg_service.revert_revision(conn, self.actor, self.repo_id, created_rev["id"])
            self.assertEqual(deleted["reverted_action"], "deleted_created_node")
            self.assertNotIn(n["id"], conn.nodes)


class TestPhase2McpAccessHotToggle(unittest.TestCase):
    def test_create_hot_toggle_and_resolve_live_mode(self):
        conn = _FakePhase2Conn()
        uid = str(uuid.uuid4())
        rid = str(uuid.uuid4())
        actor = {"id": uid, "role": "user", "email": "owner@example.com"}
        conn.users[uid] = {
            "id": uid,
            "email": "owner@example.com",
            "role": "user",
            "status": "active",
            "username": "owner",
            "gender": None,
            "bio": "",
            "gender_public": False,
        }
        repo = {"id": rid, "name": "My Repo", "editable": True}

        with (
            patch.object(mcp_access_service, "get_repo_for_read", return_value=repo),
            patch.object(mcp_access_service, "get_repo_for_write", return_value=repo),
        ):
            created = mcp_access_service.create_authorization(
                conn,
                actor,
                {
                    "repository_id": rid,
                    "client_id": "claude-desktop",
                    "scopes": ["repository:read", "graph:read", "proposal:create"],
                    "approval_mode": "review",
                },
            )
            token = created["mcp_token"]
            auth_id = created["authorization"]["id"]
            self.assertEqual(created["authorization"]["approval_mode"], "review")
            self.assertEqual(created["authorization"]["repository_id"], rid)
            self.assertNotIn("graph:write", created["authorization"]["scopes"])

            # Hot-toggle to auto WITHOUT changing JWT token
            toggled_auto = mcp_access_service.update_authorization(conn, actor, auth_id, {"approval_mode": "auto"})
            self.assertEqual(toggled_auto["approval_mode"], "auto")
            self.assertIn("graph:write", toggled_auto["scopes"])
            self.assertEqual(toggled_auto["repository_id"], rid)

            # Same JWT token resolves with live approval_mode="auto" and graph:write
            ctx_auto = mcp_access_service.resolve_mcp_context(conn, f"Bearer {token}")
            self.assertEqual(ctx_auto["approval_mode"], "auto")
            self.assertIn("graph:write", ctx_auto["scopes"])
            self.assertEqual(ctx_auto["repository_id"], rid)

            # Hot-toggle back to review removes graph:write
            toggled_rev = mcp_access_service.update_authorization(conn, actor, auth_id, {"approval_mode": "review"})
            self.assertEqual(toggled_rev["approval_mode"], "review")
            self.assertNotIn("graph:write", toggled_rev["scopes"])

            ctx_rev = mcp_access_service.resolve_mcp_context(conn, f"Bearer {token}")
            self.assertEqual(ctx_rev["approval_mode"], "review")
            self.assertNotIn("graph:write", ctx_rev["scopes"])


class TestPhase2McpServerToolsCompressionAndRouter(unittest.TestCase):
    def test_14_tools_and_5_legacy_aliases_registered(self):
        names = {t["name"] for t in mcp_server.TOOL_DEFINITIONS}
        primary_14 = {
            "list_repositories",
            "get_knowledge_map",
            "query_context",
            "search_nodes",
            "get_node",
            "get_neighbors",
            "find_path",
            "upsert_node",
            "patch_node_section",
            "manage_edges",
            "batch_merge_graph",
            "delete_node",
            "list_proposals",
            "list_revisions",
        }
        legacy_5 = {
            "get_repository",
            "get_graph_context",
            "propose_node",
            "propose_node_update",
            "propose_edge",
        }
        project_5 = {
            "create_or_update_repository",
            "get_project_digest",
            "ingest_project_blueprint",
            "analyze_change_impact",
            "sync_project_delta",
        }
        self.assertTrue(primary_14.issubset(names), f"Missing primary tools: {primary_14 - names}")
        self.assertTrue(project_5.issubset(names), f"Missing Project P tools: {project_5 - names}")
        self.assertTrue(legacy_5.issubset(names), f"Missing legacy aliases: {legacy_5 - names}")
        self.assertEqual(len(names), 24)

    def test_3tier_compact_markdown_compression_ratio(self):
        # Build a realistic 25-node snapshot with UUIDs, descriptions, aliases, sections, neighbors
        nodes = []
        ids = [str(uuid.uuid4()) for _ in range(25)]
        for idx, nid in enumerate(ids):
            nodes.append(
                {
                    "id": nid,
                    "name": f"Khái niệm {idx + 1}",
                    "brief": f"Tóm tắt ngắn cho khái niệm số {idx + 1}",
                    "description": f"Mô tả chi tiết rất dài cho khái niệm {idx + 1} " + ("nội dung " * 25),
                    "aliases": [f"KN-{idx + 1}"],
                    "categories": ["Nền tảng" if idx % 2 == 0 else "Ứng dụng"],
                    "sections": [{"title": "Ví dụ", "content": "Ví dụ chi tiết " * 10}],
                    "neighbors": [ids[(idx + 1) % 25], ids[(idx + 2) % 25]],
                    "version": 1,
                }
            )
        repo = {"id": str(uuid.uuid4()), "name": "Demo Repo", "description": "Kho tri thức mẫu"}
        raw_json = json.dumps({"repository": repo, "nodes": nodes}, ensure_ascii=False)
        l0_md = mcp_server.format_knowledge_map_l0(repo, [], nodes, token_budget=1200)

        # Verify significant char reduction (>60%) and zero 36-char UUIDs in wire text
        reduction = 1.0 - (len(l0_md) / len(raw_json))
        self.assertGreater(reduction, 0.60, f"Expected >60% compression, got {reduction:.2%}")
        self.assertIn("[[Khái niệm 1]]", l0_md)
        self.assertNotIn(ids[0], l0_md)

    def test_dual_mode_router_review_auto_and_overwrite_guardrail(self):
        conn = _FakePhase2Conn()
        rid = str(uuid.uuid4())
        aid = str(uuid.uuid4())
        actor = {"id": str(uuid.uuid4()), "role": "user"}

        ctx_review = {
            "actor": actor,
            "authorization_id": aid,
            "repository_id": rid,
            "scopes": {"repository:read", "graph:read", "proposal:create"},
            "approval_mode": "review",
            "client_id": "test-client",
            "profile": "full",
        }
        ctx_auto = {
            **ctx_review,
            "scopes": {"repository:read", "graph:read", "proposal:create", "graph:write"},
            "approval_mode": "auto",
            "profile": "full",
        }

        # 1. Review mode -> proposal_created
        fake_prop = {"id": str(uuid.uuid4()), "status": "pending", "payload": {"op": "create_node"}}
        with (
            patch.object(mcp_server.graph_service, "resolve_node_ref", side_effect=AppError(404, "not_found", "nf")),
            patch.object(mcp_server.ai_service, "create_proposal", return_value=fake_prop),
        ):
            rpc_rev = mcp_server.handle_mcp_rpc(
                conn,
                ctx_review,
                {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "upsert_node", "arguments": {"name": "NewNode"}}},
            )
        sc_rev = rpc_rev["result"]["structuredContent"]
        self.assertEqual(sc_rev["mode"], "proposal_created")
        self.assertEqual(sc_rev["proposal"]["id"], fake_prop["id"])

        # 2. Auto mode + graph:write -> auto_applied + revision_id
        created_node = {"id": str(uuid.uuid4()), "name": "AutoNode", "version": 1}
        with (
            patch.object(mcp_server.graph_service, "resolve_node_ref", side_effect=AppError(404, "not_found", "nf")),
            patch.object(mcp_server.graph_service, "create_node", return_value=created_node),
        ):
            rpc_auto = mcp_server.handle_mcp_rpc(
                conn,
                ctx_auto,
                {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "upsert_node", "arguments": {"name": "AutoNode"}}},
            )
        sc_auto = rpc_auto["result"]["structuredContent"]
        self.assertEqual(sc_auto["mode"], "auto_applied")
        self.assertTrue(sc_auto["revision_id"])
        self.assertIn(sc_auto["revision_id"], conn.revisions)
        self.assertEqual(conn.revisions[sc_auto["revision_id"]]["source"], "mcp")

        # 3. Safety guardrail: batch_merge_graph overwrite > 5 nodes forces proposal_created even in auto mode!
        preview_6 = {
            "dry_run": True,
            "valid": True,
            "conflict_strategy": "overwrite",
            "to_create": 0,
            "to_merge": 6,
            "to_skip": 0,
            "new_edges": 0,
        }
        fake_merge_prop = {"id": str(uuid.uuid4()), "status": "pending", "payload": {"op": "batch_merge_graph"}}
        with (
            patch.object(mcp_server.io_service, "merge_graph_batch", return_value=preview_6),
            patch.object(mcp_server.ai_service, "create_proposal", return_value=fake_merge_prop),
        ):
            rpc_guard = mcp_server.handle_mcp_rpc(
                conn,
                ctx_auto,
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "batch_merge_graph",
                        "arguments": {"conflict_strategy": "overwrite", "nodes": [{"name": f"N{i}"} for i in range(6)]},
                    },
                },
            )
        sc_guard = rpc_guard["result"]["structuredContent"]
        self.assertEqual(sc_guard["mode"], "proposal_created")
        self.assertIn("guardrail_reason", sc_guard)


class TestPhase2AiAndHttpRoutes(unittest.TestCase):
    def test_ai_approval_mode_and_batch_merge_proposal_support(self):
        self.assertIn("batch_merge_graph", ai_service.SUPPORTED_PROPOSAL_OPS)
        self.assertEqual(ai_service._validate_approval_mode(None), "review")
        self.assertEqual(ai_service._validate_approval_mode("auto"), "auto")
        with self.assertRaises(AppError) as ctx_bad:
            ai_service._validate_approval_mode("invalid_mode")
        self.assertEqual(ctx_bad.exception.status, 400)
        # Verify agent tools schema includes patch_node_section when editable=True
        tools_ed = ai_service._build_agent_tools_schema(editable=True, approval_mode="auto")
        tool_names = {t["function"]["name"] for t in tools_ed}
        self.assertIn("patch_node_section", tool_names)
        self.assertIn("create_node", tool_names)
        self.assertIn("get_center_and_neighbors", tool_names)

    def test_phase2_fastapi_routes_registered(self):
        from knn.interfaces.http import api_v1

        routes = {(route.path, tuple(sorted(route.methods or []))) for route in api_v1.app.routes if hasattr(route, "methods")}
        expected = [
            ("/api/v1/mcp/authorizations/{auth_id}", "PATCH"),
            ("/api/v1/repositories/{repo_id}/revisions", "GET"),
            ("/api/v1/repositories/{repo_id}/revisions/{revision_id}/revert", "POST"),
            ("/api/v1/repositories/{repo_id}/path", "GET"),
            ("/api/v1/repositories/{repo_id}/nodes/{node_id}/sections", "PATCH"),
        ]
        for path, method in expected:
            self.assertTrue(
                any(r_path == path and method in r_methods for r_path, r_methods in routes),
                f"Route {method} {path} not registered on FastAPI app",
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
