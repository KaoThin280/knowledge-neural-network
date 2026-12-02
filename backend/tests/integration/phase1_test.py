"""Phase 1 QA & Integration Verification Suite (offline-capable + live-compatible).

Tests:
1. SQL migration 004 static syntax & idempotency checks + config.py settings.
2. build_entity_lexicon & annotate_text_mentions (longest-match, Vietnamese diacritics,
   ambiguous aliases, word boundaries, C++/C#/.NET, exclude_node_id).
3. CSV parser with minimal Vietnamese headers ("Tên thẻ;Mô tả"), semicolon delimiter,
   UTF-8 BOM, optional categories/brief/aliases/links, and template generation.
4. XLSX parser: Zip-bomb & VBA macro guards, missing-openpyxl 503 handling,
   1-sheet minimal layout, and multi-sheet (Nodes/Categories/Sections/Edges) layout.
5. merge_graph_batch validation, net-new quota check, and all 4 conflict_strategy paths
   (fail, skip, merge_append, overwrite) in both dry_run and commit modes.
6. FastAPI route registration check for all Phase 1 endpoints.
7. Frontend JS mention-matcher & markdown_renderer verification via Node ESM.
"""

from __future__ import annotations

import builtins
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import types
import unittest
from unittest.mock import patch
import uuid
import zipfile

REPO_ROOT = Path(__file__).resolve().parents[3]
BACKEND_SRC = REPO_ROOT / "backend" / "src"
if str(BACKEND_SRC) not in sys.path:
    sys.path.insert(0, str(BACKEND_SRC))


def _install_offline_stubs() -> None:
    """Install minimal stubs for C-extension DB/auth packages only when running offline outside Docker."""
    if "psycopg" not in sys.modules:
        try:
            __import__("psycopg")
        except ImportError:
            psycopg_mod = types.ModuleType("psycopg")
            psycopg_errors = types.ModuleType("psycopg.errors")
            psycopg_rows = types.ModuleType("psycopg.rows")

            class UniqueViolation(Exception):
                pass

            class ForeignKeyViolation(Exception):
                pass

            class CheckViolation(Exception):
                pass

            class OperationalError(Exception):
                pass

            psycopg_errors.UniqueViolation = UniqueViolation
            psycopg_errors.ForeignKeyViolation = ForeignKeyViolation
            psycopg_errors.CheckViolation = CheckViolation
            psycopg_errors.OperationalError = OperationalError
            psycopg_rows.dict_row = object()
            psycopg_mod.Error = Exception
            psycopg_mod.errors = psycopg_errors
            psycopg_mod.rows = psycopg_rows
            psycopg_mod.Connection = object
            sys.modules["psycopg"] = psycopg_mod
            sys.modules["psycopg.errors"] = psycopg_errors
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

            jwt_mod.InvalidTokenError = InvalidTokenError
            jwt_mod.encode = lambda *a, **kw: "stub-token"
            jwt_mod.decode = lambda *a, **kw: {}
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

from knn.core.config import load_settings, settings
from knn.core.errors import AppError
from knn.core.normalization import normalize_text
from knn.modules.import_export import service as io_service
from knn.modules.knowledge_graph import service as kg_service


class _FakeResult:
    def __init__(self, rows: list[dict] | None = None):
        self._rows = rows or []

    def fetchall(self) -> list[dict]:
        return list(self._rows)

    def fetchone(self) -> dict | None:
        return self._rows[0] if self._rows else None


class _FakeMergeConn:
    """In-memory PostgreSQL-like connection mock for merge_graph_batch unit tests."""

    def __init__(self, existing_nodes: list[dict] | None = None, existing_edges: set[tuple[str, str]] | None = None):
        self.nodes: dict[str, dict] = {}
        for n in existing_nodes or []:
            nid = n["id"]
            self.nodes[nid] = {
                "id": nid,
                "name": n["name"],
                "normalized_name": normalize_text(n["name"]),
                "brief": n.get("brief", ""),
                "description": n.get("description", ""),
                "aliases": set(n.get("aliases", [])),
                "sections": list(n.get("sections", [])),
                "categories": set(n.get("categories", [])),
            }
        self.categories: dict[str, dict] = {}
        self.edges: set[tuple[str, str]] = set(existing_edges or set())
        self.audit_called = False
        self.home_node_id: str | None = None
        self.queries: list[str] = []

    def execute(self, sql: str, params: tuple = ()) -> _FakeResult:
        q = " ".join(sql.split())
        self.queries.append(q)

        # 1. Existing nodes lookup
        if q.startswith("SELECT id::text, name, normalized_name, coalesce(brief, '') AS brief, description FROM nodes"):
            return _FakeResult(
                [
                    {
                        "id": n["id"],
                        "name": n["name"],
                        "normalized_name": n["normalized_name"],
                        "brief": n["brief"],
                        "description": n["description"],
                    }
                    for n in self.nodes.values()
                ]
            )

        # 2. Dry-run existing edge hit count
        if "SELECT count(*) AS n FROM edges e JOIN unnest" in q:
            u_a, u_b, _rid = params
            hits = sum(1 for a, b in zip(u_a, u_b) if (min(a, b), max(a, b)) in self.edges)
            return _FakeResult([{"n": hits}])

        # 3. Bulk insert categories
        if q.startswith("INSERT INTO categories"):
            _rid, names, norms, colors = params
            inserted = []
            for name, norm, color in zip(names, norms, colors):
                if norm not in self.categories:
                    cid = str(uuid.uuid4())
                    self.categories[norm] = {"id": cid, "name": name, "normalized_name": norm, "color": color}
                    inserted.append({"id": cid, "normalized_name": norm})
            return _FakeResult(inserted)

        if q.startswith("SELECT id::text, normalized_name FROM categories"):
            _rid, norms = params
            return _FakeResult(
                [{"id": self.categories[norm]["id"], "normalized_name": norm} for norm in norms if norm in self.categories]
            )

        # 4. Bulk insert nodes
        if q.startswith("INSERT INTO nodes ( repository_id, name, normalized_name"):
            _rid, _cby, _uby, names, norms, briefs, descs = params
            created = []
            for name, norm, brief, desc in zip(names, norms, briefs, descs):
                nid = str(uuid.uuid4())
                self.nodes[nid] = {
                    "id": nid,
                    "name": name,
                    "normalized_name": norm,
                    "brief": brief or "",
                    "description": desc,
                    "aliases": set(),
                    "sections": [],
                    "categories": set(),
                }
                created.append({"id": nid, "normalized_name": norm})
            return _FakeResult(created)

        # 5. Merge-append lookups
        if q.startswith("SELECT node_id::text, normalized_alias FROM node_aliases"):
            (merge_ids,) = params
            rows = []
            for nid in merge_ids:
                for al in self.nodes[nid]["aliases"]:
                    rows.append({"node_id": nid, "normalized_alias": normalize_text(al)})
            return _FakeResult(rows)

        if q.startswith("SELECT node_id::text, category_id::text FROM node_categories"):
            _rid, merge_ids = params
            rows = []
            for nid in merge_ids:
                for cid in self.nodes[nid]["categories"]:
                    rows.append({"node_id": nid, "category_id": cid})
            return _FakeResult(rows)

        if q.startswith("SELECT node_id::text, max(position) AS max_pos FROM node_sections"):
            (merge_ids,) = params
            rows = []
            for nid in merge_ids:
                secs = self.nodes[nid]["sections"]
                if secs:
                    rows.append({"node_id": nid, "max_pos": len(secs) - 1})
            return _FakeResult(rows)

        # 6. Overwrite deletes
        if q.startswith("DELETE FROM node_aliases WHERE node_id = ANY"):
            (ids,) = params
            for nid in ids:
                self.nodes[nid]["aliases"].clear()
            return _FakeResult()

        if q.startswith("DELETE FROM node_sections WHERE node_id = ANY"):
            (ids,) = params
            for nid in ids:
                self.nodes[nid]["sections"].clear()
            return _FakeResult()

        if q.startswith("DELETE FROM node_categories WHERE repository_id = %s AND node_id = ANY"):
            _rid, ids = params
            for nid in ids:
                self.nodes[nid]["categories"].clear()
            return _FakeResult()

        # 7. Update node (merge_append or overwrite)
        if q.startswith("UPDATE nodes SET brief = %s, description = %s"):
            brief, desc, _uid, _rid, nid = params
            self.nodes[nid]["brief"] = brief or ""
            self.nodes[nid]["description"] = desc
            return _FakeResult()

        if q.startswith("UPDATE nodes SET name = %s, brief = %s, description = %s"):
            name, brief, desc, _uid, _rid, nid = params
            self.nodes[nid]["name"] = name
            self.nodes[nid]["brief"] = brief or ""
            self.nodes[nid]["description"] = desc
            return _FakeResult()

        # 8. Bulk insert child rows (aliases, sections, categories)
        if q.startswith("INSERT INTO node_aliases"):
            nids, vals, _norms = params
            for nid, val in zip(nids, vals):
                self.nodes[nid]["aliases"].add(val)
            return _FakeResult()

        if q.startswith("INSERT INTO node_sections"):
            nids, pos_list, titles, contents = params
            for nid, pos, title, content in zip(nids, pos_list, titles, contents):
                self.nodes[nid]["sections"].append({"position": pos, "title": title, "content": content})
            return _FakeResult()

        if q.startswith("INSERT INTO node_categories"):
            _rid, nids, cids, _prims = params
            for nid, cid in zip(nids, cids):
                self.nodes[nid]["categories"].add(cid)
            return _FakeResult()

        # 9. Bulk insert edges
        if q.startswith("INSERT INTO edges"):
            _rid, edge_a, edge_b = params
            inserted = []
            for a, b in zip(edge_a, edge_b):
                pair = (min(a, b), max(a, b))
                if pair not in self.edges:
                    self.edges.add(pair)
                    inserted.append({"id": str(uuid.uuid4())})
            return _FakeResult(inserted)

        # 10. Update repository home_node_id
        if q.startswith("UPDATE repositories SET home_node_id"):
            self.home_node_id = params[0]
            return _FakeResult()

        # 11. Insert import_jobs
        if q.startswith("INSERT INTO import_jobs"):
            return _FakeResult([{"id": str(uuid.uuid4())}])

        # 12. Audit log insert
        if q.startswith("INSERT INTO audit_logs"):
            self.audit_called = True
            return _FakeResult()

        raise AssertionError(f"Unexpected SQL in _FakeMergeConn: {q}")


class TestPhase1MigrationAndConfig(unittest.TestCase):
    def test_migration_004_static_syntax_and_idempotency(self):
        sql_path = REPO_ROOT / "backend" / "migrations" / "004_merge_revisions_search_telemetry.sql"
        self.assertTrue(sql_path.exists(), "Migration 004 missing")
        sql = sql_path.read_text(encoding="utf-8")

        required_snippets = [
            "CREATE EXTENSION IF NOT EXISTS pg_trgm;",
            "CREATE EXTENSION IF NOT EXISTS unaccent;",
            "CREATE OR REPLACE FUNCTION knn_unaccent(text)",
            "IMMUTABLE",
            "public.unaccent('public.unaccent', $1)",
            "CREATE INDEX IF NOT EXISTS nodes_name_trgm_idx",
            "CREATE INDEX IF NOT EXISTS nodes_fts_idx",
            "CREATE INDEX IF NOT EXISTS node_aliases_alias_trgm_idx",
            "ADD COLUMN IF NOT EXISTS view_count bigint NOT NULL DEFAULT 0",
            "ADD COLUMN IF NOT EXISTS clone_count bigint NOT NULL DEFAULT 0",
            "ALTER TABLE mcp_authorizations",
            "ADD COLUMN IF NOT EXISTS approval_mode text NOT NULL DEFAULT 'review'",
            "ALTER TABLE ai_conversations",
            "CREATE TABLE IF NOT EXISTS node_revisions",
            "CREATE INDEX IF NOT EXISTS node_revisions_repo_created_idx",
            "CREATE TABLE IF NOT EXISTS analytics_hourly_rollups",
            "CREATE TABLE IF NOT EXISTS infra_metrics_samples",
            "IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'knn_app')",
        ]
        for snippet in required_snippets:
            self.assertIn(snippet, sql, f"Missing expected SQL snippet: {snippet}")

        # Balanced $$ dollar-quote blocks and parentheses
        self.assertEqual(sql.count("$$") % 2, 0, "Unbalanced $$ blocks in migration 004")
        self.assertEqual(sql.count("("), sql.count(")"), "Unbalanced parentheses in migration 004")

    def test_config_telemetry_and_quota_settings(self):
        with patch.dict(os.environ, {"KNN_NODE_QUOTA": "300", "KNN_ALERT_CPU_PCT": "88.5", "KNN_SHOW_PUBLIC_ONLINE": "true"}):
            s = load_settings()
            self.assertEqual(s.node_quota, 300)
            self.assertEqual(s.alert_cooldown_seconds, 900)
            self.assertAlmostEqual(s.alert_cpu_pct, 88.5)
            self.assertAlmostEqual(s.alert_ram_pct, 90.0)
            self.assertAlmostEqual(s.alert_disk_pct, 85.0)
            self.assertTrue(s.show_public_online)


class TestPhase1EntityLexiconAndMentions(unittest.TestCase):
    def setUp(self):
        self.nid_ai = str(uuid.uuid4())
        self.nid_ml = str(uuid.uuid4())
        self.nid_cpp = str(uuid.uuid4())
        self.nid_c = str(uuid.uuid4())
        self.nid_dotnet = str(uuid.uuid4())
        self.nid_graph = str(uuid.uuid4())
        self.nodes = [
            {
                "id": self.nid_ai,
                "name": "Trí tuệ nhân tạo",
                "brief": "Lĩnh vực AI",
                "categories": ["AI"],
                "aliases": ["AI", "Trí tuệ"],
            },
            {
                "id": self.nid_ml,
                "name": "Học máy",
                "brief": "Nhánh của AI",
                "categories": ["AI"],
                "aliases": ["AI", "ML"],  # Ambiguous alias "AI"
            },
            {
                "id": self.nid_cpp,
                "name": "C++",
                "brief": "Ngôn ngữ hệ thống",
                "categories": ["Lang"],
                "aliases": ["C#"],
            },
            {
                "id": self.nid_c,
                "name": "C",
                "brief": "Ngôn ngữ C",
                "categories": ["Lang"],
                "aliases": [],
            },
            {
                "id": self.nid_dotnet,
                "name": ".NET",
                "brief": "Nền tảng Microsoft",
                "categories": ["Framework"],
                "aliases": [],
            },
            {
                "id": self.nid_graph,
                "name": "Đồ thị tri thức",
                "brief": "Knowledge Graph",
                "categories": ["Graph"],
                "aliases": ["Python"],
            },
        ]

    def test_build_entity_lexicon_longest_match_and_ambiguity(self):
        lexicon = kg_service.build_entity_lexicon(self.nodes)
        # Sorted by descending term length
        lengths = [len(item["term"]) for item in lexicon]
        self.assertEqual(lengths, sorted(lengths, reverse=True))

        by_term = {item["term"]: item for item in lexicon}
        self.assertIn("trí tuệ nhân tạo", by_term)
        self.assertFalse(by_term["trí tuệ nhân tạo"]["ambiguous"])
        self.assertEqual(by_term["trí tuệ nhân tạo"]["node_id"], self.nid_ai)

        # Ambiguous alias "ai" shared between Trí tuệ nhân tạo and Học máy
        self.assertIn("ai", by_term)
        self.assertTrue(by_term["ai"]["ambiguous"])
        self.assertIsNone(by_term["ai"]["node_id"])
        self.assertEqual(len(by_term["ai"]["candidates"]), 2)

    def test_annotate_text_mentions_boundaries_diacritics_and_exclude(self):
        repo_id = str(uuid.uuid4())
        snapshot = {
            "repository": {"id": repo_id},
            "nodes": self.nodes,
            "entity_lexicon": kg_service.build_entity_lexicon(self.nodes),
        }
        text = "Trí tuệ nhân tạo dùng C++ và .NET, khác với Pythonic nhưng có Python, AI và Đồ thị tri thức."
        with patch.object(kg_service, "get_snapshot", return_value=snapshot):
            res = kg_service.annotate_text_mentions(None, None, repo_id, text)

        mentions = res["mentions"]
        matched_terms = [m["term"] for m in mentions]
        # Longest-match: "Trí tuệ nhân tạo" wins over "Trí tuệ"; "C++" wins over "C"
        self.assertIn("Trí tuệ nhân tạo", matched_terms)
        self.assertNotIn("Trí tuệ", matched_terms)
        self.assertIn("C++", matched_terms)
        self.assertNotIn("C", matched_terms)
        self.assertIn(".NET", matched_terms)
        self.assertIn("Đồ thị tri thức", matched_terms)
        # Word boundary: "Python" matches standalone "Python", NOT inside "Pythonic"
        python_matches = [m for m in mentions if m["term"] == "Python"]
        self.assertEqual(len(python_matches), 1)
        self.assertEqual(text[python_matches[0]["start"] : python_matches[0]["end"]], "Python")
        # Ambiguous "AI" is flagged ambiguous
        ai_match = next(m for m in mentions if m["term"] == "AI")
        self.assertTrue(ai_match["ambiguous"])

        # Exclude self-node (Đồ thị tri thức)
        with patch.object(kg_service, "get_snapshot", return_value=snapshot):
            res_ex = kg_service.annotate_text_mentions(
                None, None, repo_id, text, exclude_node_id=self.nid_graph
            )
        ex_terms = [m["term"] for m in res_ex["mentions"]]
        self.assertNotIn("Đồ thị tri thức", ex_terms)
        self.assertNotIn("Python", ex_terms)


class TestPhase1CsvAndXlsxImport(unittest.TestCase):
    def setUp(self):
        self.actor = {"id": str(uuid.uuid4()), "role": "user"}
        self.repo_id = str(uuid.uuid4())
        self.repo = {"id": self.repo_id, "name": "Test Repo", "home_node_id": None}

    def test_csv_minimal_vietnamese_semicolon_and_optional_columns(self):
        existing_id = str(uuid.uuid4())
        conn = _FakeMergeConn(existing_nodes=[{"id": existing_id, "name": "Cơ sở dữ liệu"}])
        csv_text = (
            "\ufeffTên thẻ;Mô tả;Tóm tắt;Phân loại;Bí danh;Liên kết\n"
            "PostgreSQL;Hệ quản trị CSDL quan hệ;CSDL mã nguồn mở;Backend;PG;Cơ sở dữ liệu\n"
            "Redis;Bộ nhớ đệm tốc độ cao;Cache in-memory;Backend;Cache;PostgreSQL\n"
        )
        with (
            patch.object(io_service, "get_repo_for_write", return_value=self.repo),
            patch.object(io_service.cache, "invalidate_repo"),
        ):
            res = io_service.import_repository_csv(
                conn, self.actor, self.repo_id, csv_text, conflict_strategy="merge_append", dry_run=True
            )
        self.assertTrue(res["valid"], f"Unexpected errors: {res['errors']}")
        self.assertEqual(res["node_count"], 2)
        self.assertEqual(res["to_create"], 2)
        self.assertEqual(res["edge_count"], 2)
        self.assertEqual(res["cross_links"], 1)  # PostgreSQL -> existing "Cơ sở dữ liệu"

        # Minimal 2-column Vietnamese CSV ("Tên thẻ;Mô tả")
        minimal_csv = "Tên thẻ;Mô tả\nNode Một;Mô tả một\nNode Hai;Mô tả hai\n"
        with patch.object(io_service, "get_repo_for_write", return_value=self.repo):
            res_min = io_service.import_repository_csv(
                conn, self.actor, self.repo_id, minimal_csv, conflict_strategy="merge_append", dry_run=True
            )
        self.assertTrue(res_min["valid"])
        self.assertEqual(res_min["node_count"], 2)

    def test_xlsx_zip_bomb_and_macro_guards(self):
        # 1. Invalid zip
        with self.assertRaises(AppError) as ctx:
            io_service._validate_xlsx_zip_guard(b"not-a-zip")
        self.assertEqual(ctx.exception.status, 400)

        # 2. Macro archive (vbaProject.bin)
        buf_vba = io.BytesIO()
        with zipfile.ZipFile(buf_vba, "w") as zf:
            zf.writestr("xl/vbaProject.bin", b"fake-macro")
        with self.assertRaises(AppError) as ctx:
            io_service._validate_xlsx_zip_guard(buf_vba.getvalue())
        self.assertEqual(ctx.exception.status, 400)
        self.assertIn("macro", ctx.exception.message.lower())

        # 3. Too many entries (> 200)
        buf_many = io.BytesIO()
        with zipfile.ZipFile(buf_many, "w") as zf:
            for i in range(205):
                zf.writestr(f"xl/item_{i}.xml", b"x")
        with self.assertRaises(AppError) as ctx:
            io_service._validate_xlsx_zip_guard(buf_many.getvalue())
        self.assertEqual(ctx.exception.status, 400)

        # 4. Uncompressed > 25MB
        buf_big = io.BytesIO()
        with zipfile.ZipFile(buf_big, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("xl/huge.xml", b"A" * (26 * 1024 * 1024))
        with self.assertRaises(AppError) as ctx:
            io_service._validate_xlsx_zip_guard(buf_big.getvalue())
        self.assertEqual(ctx.exception.status, 400)

    def test_xlsx_missing_openpyxl_returns_503(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("xl/workbook.xml", b"<workbook/>")
        real_import = builtins.__import__

        def _fake_import(name, *args, **kwargs):
            if name == "openpyxl":
                raise ImportError("simulated missing openpyxl")
            return real_import(name, *args, **kwargs)

        with patch.object(builtins, "__import__", side_effect=_fake_import):
            with self.assertRaises(AppError) as ctx:
                io_service.import_repository_xlsx(None, self.actor, self.repo_id, buf.getvalue())
        self.assertEqual(ctx.exception.status, 503)

    def test_xlsx_single_sheet_and_multisheet_and_templates(self):
        import openpyxl

        conn = _FakeMergeConn()

        # Template generation (CSV & XLSX)
        csv_bytes, csv_mt, csv_fn = io_service.generate_import_template("csv")
        self.assertTrue(csv_bytes.startswith(b"\xef\xbb\xbf"))
        self.assertIn("text/csv", csv_mt)
        self.assertTrue(csv_fn.endswith(".csv"))

        xlsx_bytes, xlsx_mt, xlsx_fn = io_service.generate_import_template("xlsx")
        self.assertIn("spreadsheetml", xlsx_mt)
        self.assertTrue(xlsx_fn.endswith(".xlsx"))
        with patch.object(io_service, "get_repo_for_write", return_value=self.repo):
            tpl_res = io_service.import_repository_xlsx(
                conn, self.actor, self.repo_id, xlsx_bytes, dry_run=True
            )
        self.assertTrue(tpl_res["valid"], f"Template XLSX invalid: {tpl_res['errors']}")
        self.assertEqual(tpl_res["node_count"], 2)

        # Single-sheet minimal Vietnamese headers
        wb1 = openpyxl.Workbook()
        ws1 = wb1.active
        ws1.title = "Sheet1"
        ws1.append(["Tên thẻ", "Mô tả"])
        ws1.append(["Thuật toán A*", "Tìm đường đi ngắn nhất theo heuristic."])
        ws1.append(["Dijkstra", "Tìm đường đi ngắn nhất không có trọng số âm."])
        out1 = io.BytesIO()
        wb1.save(out1)
        with patch.object(io_service, "get_repo_for_write", return_value=self.repo):
            res1 = io_service.import_repository_xlsx(
                conn, self.actor, self.repo_id, out1.getvalue(), dry_run=True
            )
        self.assertTrue(res1["valid"])
        self.assertEqual(res1["node_count"], 2)

        # Multi-sheet layout (Nodes, Categories, Sections, Edges)
        wb2 = openpyxl.Workbook()
        ws_nodes = wb2.active
        ws_nodes.title = "Nodes"
        ws_nodes.append(["ref", "name", "description", "categories"])
        ws_nodes.append(["n1", "FastAPI", "Web framework Python", "c1"])
        ws_nodes.append(["n2", "Uvicorn", "ASGI server", "c1"])

        ws_cats = wb2.create_sheet("Categories")
        ws_cats.append(["ref", "name", "color"])
        ws_cats.append(["c1", "Backend", "#3b82f6"])

        ws_secs = wb2.create_sheet("Sections")
        ws_secs.append(["node_ref", "title", "content"])
        ws_secs.append(["n1", "Cài đặt", "pip install fastapi"])

        ws_edges = wb2.create_sheet("Edges")
        ws_edges.append(["from", "to"])
        ws_edges.append(["n1", "n2"])

        out2 = io.BytesIO()
        wb2.save(out2)
        with (
            patch.object(io_service, "get_repo_for_write", return_value=self.repo),
            patch.object(io_service.cache, "invalidate_repo"),
        ):
            res2 = io_service.import_repository_xlsx(
                conn, self.actor, self.repo_id, out2.getvalue(), dry_run=False
            )
        self.assertEqual(res2["created_nodes"], 2)
        self.assertEqual(res2["imported_edges"], 1)
        self.assertEqual(res2["imported_categories"], 1)
        fastapi_node = next(n for n in conn.nodes.values() if n["name"] == "FastAPI")
        self.assertEqual(len(fastapi_node["sections"]), 1)
        self.assertEqual(fastapi_node["sections"][0]["title"], "Cài đặt")


class TestPhase1MergeGraphBatchStrategies(unittest.TestCase):
    def setUp(self):
        self.actor = {"id": str(uuid.uuid4()), "role": "user"}
        self.repo_id = str(uuid.uuid4())
        self.existing_id = str(uuid.uuid4())
        self.other_existing_id = str(uuid.uuid4())
        self.repo = {"id": self.repo_id, "name": "Merge Repo", "home_node_id": self.existing_id}

    def _base_conn(self) -> _FakeMergeConn:
        return _FakeMergeConn(
            existing_nodes=[
                {
                    "id": self.existing_id,
                    "name": "Alpha",
                    "brief": "Old brief",
                    "description": "Old description",
                    "aliases": ["A1"],
                    "sections": [{"position": 0, "title": "Old Sec", "content": "Old body"}],
                },
                {
                    "id": self.other_existing_id,
                    "name": "Gamma",
                    "brief": "",
                    "description": "Existing gamma",
                },
            ],
            existing_edges={(min(self.existing_id, self.other_existing_id), max(self.existing_id, self.other_existing_id))},
        )

    def _payload(self) -> dict:
        return {
            "schema_version": "1.0",
            "categories": [{"ref": "c1", "name": "Core", "color": "#10b981"}],
            "nodes": [
                {
                    "ref": "n1",
                    "name": "Alpha",
                    "brief": "New brief",
                    "description": "New description",
                    "other_names": ["A1", "A2"],
                    "category_refs": ["c1"],
                    "sections": [{"title": "Added Sec", "content": "Added body"}],
                },
                {
                    "ref": "n2",
                    "name": "Beta",
                    "brief": "Beta brief",
                    "description": "Beta desc",
                    "category_refs": ["c1"],
                },
            ],
            "edges": [
                {"from": "n1", "to": "n2"},
                {"from": "n2", "to": "Gamma"},  # cross-batch edge to existing node
            ],
        }

    def test_strategy_fail(self):
        conn = self._base_conn()
        with patch.object(io_service, "get_repo_for_write", return_value=self.repo):
            dry = io_service.merge_graph_batch(
                conn, self.actor, self.repo_id, self._payload(), conflict_strategy="fail", dry_run=True
            )
            self.assertFalse(dry["valid"])
            self.assertTrue(any("đã tồn tại" in e for e in dry["errors"]))
            with self.assertRaises(AppError) as ctx:
                io_service.merge_graph_batch(
                    conn, self.actor, self.repo_id, self._payload(), conflict_strategy="fail", dry_run=False
                )
            self.assertEqual(ctx.exception.status, 400)

    def test_strategy_skip(self):
        conn = self._base_conn()
        with (
            patch.object(io_service, "get_repo_for_write", return_value=self.repo),
            patch.object(io_service.cache, "invalidate_repo"),
        ):
            dry = io_service.merge_graph_batch(
                conn, self.actor, self.repo_id, self._payload(), conflict_strategy="skip", dry_run=True
            )
            self.assertTrue(dry["valid"])
            self.assertEqual(dry["to_create"], 1)
            self.assertEqual(dry["to_skip"], 1)
            self.assertEqual(dry["to_merge"], 0)
            self.assertEqual(dry["cross_links"], 1)

            res = io_service.merge_graph_batch(
                conn, self.actor, self.repo_id, self._payload(), conflict_strategy="skip", dry_run=False
            )
        self.assertEqual(res["created_nodes"], 1)
        self.assertEqual(res["skipped_nodes"], 1)
        self.assertEqual(res["imported_edges"], 2)
        # Existing Alpha untouched
        self.assertEqual(conn.nodes[self.existing_id]["description"], "Old description")
        self.assertEqual(conn.nodes[self.existing_id]["brief"], "Old brief")

    def test_strategy_merge_append(self):
        conn = self._base_conn()
        with (
            patch.object(io_service, "get_repo_for_write", return_value=self.repo),
            patch.object(io_service.cache, "invalidate_repo"),
        ):
            res = io_service.merge_graph_batch(
                conn, self.actor, self.repo_id, self._payload(), conflict_strategy="merge_append", dry_run=False
            )
        self.assertEqual(res["created_nodes"], 1)
        self.assertEqual(res["merged_nodes"], 1)
        self.assertEqual(res["imported_edges"], 2)
        alpha = conn.nodes[self.existing_id]
        # Preserves existing brief & description; appends distinct incoming description as a section
        self.assertEqual(alpha["brief"], "Old brief")
        self.assertEqual(alpha["description"], "Old description")
        self.assertEqual(alpha["aliases"], {"A1", "A2"})
        sec_titles = [s["title"] for s in alpha["sections"]]
        self.assertIn("Old Sec", sec_titles)
        self.assertIn("Nội dung bổ sung", sec_titles)
        self.assertIn("Added Sec", sec_titles)

    def test_strategy_overwrite(self):
        conn = self._base_conn()
        existing_edge = (min(self.existing_id, self.other_existing_id), max(self.existing_id, self.other_existing_id))
        with (
            patch.object(io_service, "get_repo_for_write", return_value=self.repo),
            patch.object(io_service.cache, "invalidate_repo"),
        ):
            res = io_service.merge_graph_batch(
                conn, self.actor, self.repo_id, self._payload(), conflict_strategy="overwrite", dry_run=False
            )
        self.assertEqual(res["created_nodes"], 1)
        self.assertEqual(res["merged_nodes"], 1)
        alpha = conn.nodes[self.existing_id]
        self.assertEqual(alpha["brief"], "New brief")
        self.assertEqual(alpha["description"], "New description")
        self.assertEqual(alpha["aliases"], {"A1", "A2"})
        self.assertEqual([s["title"] for s in alpha["sections"]], ["Added Sec"])
        # Existing edge preserved!
        self.assertIn(existing_edge, conn.edges)

    def test_net_new_quota_enforcement(self):
        conn = self._base_conn()  # 2 existing nodes
        # Payload has 1 existing (Alpha) + 1 net-new (Beta) => total 3
        with (
            patch.object(io_service, "get_repo_for_write", return_value=self.repo),
            patch.object(io_service, "settings", type("S", (), {"node_quota": 3})()),
        ):
            dry_ok = io_service.merge_graph_batch(
                conn, self.actor, self.repo_id, self._payload(), conflict_strategy="merge_append", dry_run=True
            )
            self.assertTrue(dry_ok["valid"])

        with (
            patch.object(io_service, "get_repo_for_write", return_value=self.repo),
            patch.object(io_service, "settings", type("S", (), {"node_quota": 2})()),
        ):
            with self.assertRaises(AppError) as ctx:
                io_service.merge_graph_batch(
                    conn, self.actor, self.repo_id, self._payload(), conflict_strategy="merge_append", dry_run=False
                )
            self.assertEqual(ctx.exception.status, 409)


class TestPhase1ApiRoutes(unittest.TestCase):
    def test_fastapi_routes_registered(self):
        from knn.interfaces.http import api_v1

        routes = {(route.path, tuple(sorted(route.methods or []))) for route in api_v1.app.routes if hasattr(route, "methods")}
        expected = [
            ("/api/v1/repositories/{repo_id}/annotate-mentions", "POST"),
            ("/api/v1/repositories/{repo_id}/merge", "POST"),
            ("/api/v1/repositories/{repo_id}/import", "POST"),
            ("/api/v1/repositories/{repo_id}/import/csv", "POST"),
            ("/api/v1/repositories/{repo_id}/import/xlsx", "POST"),
            ("/api/v1/import/template", "GET"),
        ]
        for path, method in expected:
            self.assertTrue(
                any(r_path == path and method in r_methods for r_path, r_methods in routes),
                f"Route {method} {path} not registered on FastAPI app",
            )
        self.assertTrue(api_v1._is_import_path("/api/v1/repositories/abc/merge"))
        self.assertTrue(api_v1._is_import_path("/api/v1/repositories/abc/import/xlsx"))


class TestPhase1FrontendMentionMatcher(unittest.TestCase):
    def test_frontend_markdown_renderer_mentions_via_node(self):
        md_renderer_url = (REPO_ROOT / "frontend" / "app" / "markdown_renderer.js").resolve().as_uri()
        js_script = f"""
import assert from "node:assert/strict";
import {{ buildLexiconMatcher, scanPlainTextMentions, renderRichMarkdown }} from "{md_renderer_url}";

const nodes = [
  {{ id: "n-ai", name: "Trí tuệ nhân tạo", brief: "AI field", aliases: ["AI"], categories: ["AI"] }},
  {{ id: "n-short", name: "Trí tuệ", brief: "Short", aliases: [], categories: [] }},
  {{ id: "n-cpp", name: "C++", brief: "Systems", aliases: ["C#"], categories: ["Lang"] }},
  {{ id: "n-py", name: "Python", brief: "Scripting", aliases: [], categories: ["Lang"] }},
  {{ id: "n-self", name: "SelfNode", brief: "Current node", aliases: [], categories: [] }},
];

const matcher = buildLexiconMatcher(nodes, null, "n-self");

// 1. Plain text scan: longest match, Vietnamese diacritics, C++, skips URLs, skips self-node, word boundaries
const sample = "Trí tuệ nhân tạo dùng C++ và Python, bỏ qua Pythonic, https://example.com/Python và SelfNode.";
const hits = scanPlainTextMentions(sample, matcher);
const hitTexts = hits.map(h => h.text);
assert.deepEqual(hitTexts, ["Trí tuệ nhân tạo", "C++", "Python"]);

// 2. Full Markdown render with minimal fake DOM: skips fenced code blocks, inline code, links, [[wiki]] chips, self-node
function makeDoc() {{
  class Node {{
    constructor(tag, text = "") {{
      this.tagName = tag;
      this.textContent = text;
      this.children = [];
      this.attrs = {{}};
      this.className = "";
    }}
    setAttribute(k, v) {{ this.attrs[k] = String(v); }}
    addEventListener() {{}}
    append(...items) {{ this.children.push(...items); }}
    appendChild(item) {{ this.children.push(item); }}
  }}
  return {{
    createElement: (tag) => new Node(tag),
    createTextNode: (text) => new Node("#text", text),
    createDocumentFragment: () => new Node("#frag"),
  }};
}}

function collectByClass(root, cls, out = []) {{
  if (root.className && root.className.split(/\\s+/).includes(cls)) out.push(root);
  for (const ch of root.children || []) collectByClass(ch, cls, out);
  return out;
}}

const md = [
  "Đoạn văn nhắc tới Python và C++ và SelfNode và [[Trí tuệ nhân tạo]].",
  "Trong inline code `Python C++` và link [Python docs](https://python.org/Python) không được tự động highlight.",
  "```python",
  "# Python và C++ trong code block",
  "print('Python')",
  "```",
].join("\\n\\n");

const doc = makeDoc();
const frag = renderRichMarkdown(md, {{ doc, nodes, autoMentionMatcher: matcher }});
const autoMentions = collectByClass(frag, "auto-node-mention");
const mentionTexts = autoMentions.map(el => el.textContent);
assert.deepEqual(mentionTexts, ["Python", "C++"]);
const wikiChips = collectByClass(frag, "ai-wiki-chip");
assert.equal(wikiChips.length, 1);
console.log("FRONTEND_MENTION_TESTS_OK");
"""
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", js_script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"Node test failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        self.assertIn("FRONTEND_MENTION_TESTS_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
