"""Unit tests for MCP tool profiles, structuredContent wire control, retrieval/impact parity, and drift detection."""

from __future__ import annotations

from dataclasses import replace
import json
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import MagicMock, patch

REPO_ROOT = Path(__file__).resolve().parents[3]
BACKEND_SRC = REPO_ROOT / "backend" / "src"
for _p in (str(BACKEND_SRC), str(REPO_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

# Allow running offline without optional runtime packages installed (matching phase2_test.py).
def _install_offline_stubs() -> None:
    if "psycopg" not in sys.modules:
        try:
            __import__("psycopg")
        except ImportError:
            psycopg_mod = types.ModuleType("psycopg")
            psycopg_mod.__path__ = []  # type: ignore[attr-defined]
            psycopg_errors = types.ModuleType("psycopg.errors")
            psycopg_rows = types.ModuleType("psycopg.rows")

            class _PgError(Exception):
                pass

            class _IntegrityError(_PgError):
                pass

            class UniqueViolation(_IntegrityError):
                pass

            class ForeignKeyViolation(_IntegrityError):
                pass

            class CheckViolation(_IntegrityError):
                pass

            class OperationalError(_PgError):
                pass

            psycopg_mod.Error = _PgError
            psycopg_mod.IntegrityError = _IntegrityError
            psycopg_mod.Connection = object
            psycopg_errors.UniqueViolation = UniqueViolation
            psycopg_errors.ForeignKeyViolation = ForeignKeyViolation
            psycopg_errors.CheckViolation = CheckViolation
            psycopg_errors.OperationalError = OperationalError
            psycopg_rows.dict_row = object()
            psycopg_mod.errors = psycopg_errors
            psycopg_mod.rows = psycopg_rows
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
            argon2_mod.__path__ = []  # type: ignore[attr-defined]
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

from knn.core import config as config_mod
from knn.core import local_config
from knn.core.errors import AppError
from knn.interfaces.mcp import server as mcp_server
from knn.modules.import_export import service as io_service
from knn.modules.knowledge_graph import service as graph_service


def _estimate_schema_tokens(tools: list[dict]) -> int:
    raw = json.dumps(tools, ensure_ascii=False, separators=(",", ":"))
    return (len(raw) + 3) // 4


class TestConfigAndLocalConfigDefaults(unittest.TestCase):
    def test_server_config_defaults_500_nodes_and_compact_mcp(self) -> None:
        clean_env = {
            k: v
            for k, v in os.environ.items()
            if k
            not in {
                "KNN_NODE_QUOTA",
                "KNN_MAX_IMPORT_BODY_BYTES",
                "KNN_MAX_MCP_BODY_BYTES",
                "KNN_MCP_DEFAULT_PROFILE",
            }
        }
        with patch.dict(os.environ, clean_env, clear=True):
            cfg = config_mod.load_settings()
        self.assertEqual(cfg.node_quota, 500)
        self.assertEqual(cfg.max_import_body_bytes, 10_485_760)
        self.assertEqual(cfg.max_mcp_body_bytes, 2_097_152)
        self.assertEqual(cfg.mcp_default_profile, "compact")

    def test_local_config_mcp_profile_and_structured_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "knn.local.toml"
            default_cfg = local_config.get_local_config(cfg_path)
            self.assertEqual(default_cfg["mcp"]["default_profile"], "compact")
            self.assertFalse(default_cfg["mcp"]["include_structured_content"])

            saved = local_config.update_local_config(
                {"mcp": {"default_profile": "full", "include_structured_content": True}},
                cfg_path,
            )
            self.assertEqual(saved["mcp"]["default_profile"], "full")
            self.assertTrue(saved["mcp"]["include_structured_content"])

            reloaded = local_config.get_local_config(cfg_path)
            self.assertEqual(reloaded["mcp"]["default_profile"], "full")
            self.assertTrue(reloaded["mcp"]["include_structured_content"])

            with self.assertRaises(AppError) as bad_prof:
                local_config.update_local_config({"mcp": {"default_profile": "mega"}}, cfg_path)
            self.assertEqual(bad_prof.exception.status, 400)

            with self.assertRaises(AppError) as bad_struct:
                local_config.update_local_config({"mcp": {"include_structured_content": "yes"}}, cfg_path)
            self.assertEqual(bad_struct.exception.status, 400)


class TestMcpProfilesAndWireFormat(unittest.TestCase):
    def _base_ctx(self, **overrides) -> dict:
        ctx = {
            "actor": {"id": "00000000-0000-0000-0000-000000000001", "role": "user"},
            "authorization_id": "00000000-0000-0000-0000-000000000002",
            "repository_id": "00000000-0000-0000-0000-000000000003",
            "bound_repository_id": "00000000-0000-0000-0000-000000000003",
            "scopes": {
                "repository:read",
                "node:read",
                "graph:read",
                "proposal:create",
                "graph:write",
                "repository:write",
            },
            "approval_mode": "auto",
            "client_id": "unit-test",
        }
        ctx.update(overrides)
        return ctx

    def test_tool_counts_neutral_descriptions_and_compact_budget(self) -> None:
        self.assertEqual(len(mcp_server.TOOL_DEFINITIONS), 24)
        self.assertEqual(len(mcp_server.COMPACT_TOOL_DEFINITIONS), 6)

        for tool in (*mcp_server.TOOL_DEFINITIONS, *mcp_server.COMPACT_TOOL_DEFINITIONS):
            if tool["name"] == "analyze_change_impact":
                self.assertNotIn("CALL FIRST", tool["description"].upper())

        conn = MagicMock()
        # Default compact profile with write scopes -> 6 tools, no requiredScope
        compact_res = mcp_server.handle_mcp_rpc(
            conn,
            self._base_ctx(),
            {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
        )
        compact_tools = compact_res["result"]["tools"]
        self.assertEqual(len(compact_tools), 6)
        self.assertTrue(all("requiredScope" not in t for t in compact_tools))
        self.assertLessEqual(_estimate_schema_tokens(compact_tools), 450)

        # Strict JSON Schema validity & exact live OpenRouter/OpenAI wire budget (<=450 standalone, <=660 with 3 repo tools).
        for tool in compact_tools:
            schema = tool.get("inputSchema")
            self.assertIsInstance(schema, dict)
            self.assertEqual(schema.get("type"), "object")
            props = schema.get("properties")
            self.assertIsInstance(props, dict)
            for prop_name, prop_def in props.items():
                self.assertIsInstance(prop_def, dict, f"{tool['name']}.{prop_name} must be a dict")
                if prop_def.get("type") == "array":
                    self.assertIn("items", prop_def, f"{tool['name']}.{prop_name} array missing strict items schema")

        impact_tool = next(t for t in compact_tools if t["name"] == "analyze_change_impact")
        impact_desc_low = impact_tool["description"].lower()
        for expected_kw in ("files", "symbols", "targets", "upstream", "downstream"):
            self.assertIn(expected_kw, impact_desc_low)

        from benchmarks.token_eval.runner.arm_adapters import REPO_TOOL_SCHEMAS, _mcp_tool_to_openai_schema
        from benchmarks.token_eval.runner.openrouter_client import estimate_tool_schema_tokens

        oa_compact = [_mcp_tool_to_openai_schema(t) for t in compact_tools]
        standalone_tokens = estimate_tool_schema_tokens(oa_compact)
        combined_tokens = estimate_tool_schema_tokens(REPO_TOOL_SCHEMAS + oa_compact)
        self.assertLessEqual(standalone_tokens, 450)
        self.assertLessEqual(combined_tokens, 660)

        # Read-only scopes in compact profile -> 4 read-only tools
        ro_res = mcp_server.handle_mcp_rpc(
            conn,
            self._base_ctx(scopes={"repository:read", "node:read", "graph:read"}),
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        )
        ro_names = {t["name"] for t in ro_res["result"]["tools"]}
        self.assertEqual(ro_names, {"get_project_digest", "search_nodes", "get_node", "analyze_change_impact"})

        # Full profile -> 24 tools, no requiredScope
        full_res = mcp_server.handle_mcp_rpc(
            conn,
            self._base_ctx(profile="full"),
            {"jsonrpc": "2.0", "id": 3, "method": "tools/list", "params": {}},
        )
        full_tools = full_res["result"]["tools"]
        self.assertEqual(len(full_tools), 24)
        self.assertTrue(all("requiredScope" not in t for t in full_tools))

    def test_structured_content_matrix_and_full_handler_dispatch(self) -> None:
        conn = MagicMock()
        fake_repo = {"id": "00000000-0000-0000-0000-000000000003", "name": "Demo", "visibility": "private", "editable": True}

        with (
            patch.object(mcp_server.repo_service, "get_repo_for_read", return_value=fake_repo),
            patch.object(mcp_server, "write_audit"),
        ):
            # Compact default: dispatches non-compact tool `list_repositories` AND omits structuredContent
            res_compact = mcp_server.handle_mcp_rpc(
                conn,
                self._base_ctx(profile="compact"),
                {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "list_repositories", "arguments": {}}},
            )
            self.assertNotIn("structuredContent", res_compact["result"])
            self.assertIn("Demo", res_compact["result"]["content"][0]["text"])

            # Explicit override on compact: include_structured_content=True
            res_compact_inc = mcp_server.handle_mcp_rpc(
                conn,
                self._base_ctx(profile="compact", include_structured_content=True),
                {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "list_repositories", "arguments": {}}},
            )
            self.assertIn("structuredContent", res_compact_inc["result"])
            self.assertEqual(res_compact_inc["result"]["structuredContent"]["repository"]["name"], "Demo")

            # Full profile default: includes structuredContent
            res_full = mcp_server.handle_mcp_rpc(
                conn,
                self._base_ctx(profile="full"),
                {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "list_repositories", "arguments": {}}},
            )
            self.assertIn("structuredContent", res_full["result"])

            # Explicit override on full: include_structured_content=False
            res_full_no = mcp_server.handle_mcp_rpc(
                conn,
                self._base_ctx(profile="full", include_structured_content=False),
                {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "list_repositories", "arguments": {}}},
            )
            self.assertNotIn("structuredContent", res_full_no["result"])

    def test_auto_overwrite_max_nodes_respects_local_config(self) -> None:
        server_cfg = replace(config_mod.load_settings(), mode="server")
        with patch.object(mcp_server, "settings", server_cfg):
            self.assertEqual(mcp_server._effective_auto_overwrite_max_nodes(), 5)

        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "knn.local.toml"
            local_config.update_local_config({"limits": {"auto_overwrite_max_nodes": 33}}, cfg_path)
            local_cfg = replace(config_mod.load_settings(), mode="local", local_config_path=str(cfg_path))
            with (
                patch.dict(os.environ, {"KNN_LOCAL_CONFIG_PATH": str(cfg_path)}, clear=False),
                patch.object(mcp_server, "settings", local_cfg),
            ):
                self.assertEqual(mcp_server._effective_auto_overwrite_max_nodes(), 33)


class TestMetadataDriftAndRetrievalParity(unittest.TestCase):
    def test_file_hashes_validation_merge_and_l2_no_leak(self) -> None:
        cleaned = graph_service.normalize_node_metadata(
            {
                "node_type": "module",
                "files": ["./backend\\src\\auth.py"],
                "file_hashes": {"./backend\\src\\auth.py": "AABBCCDD11223344"},
                "last_synced_at": "2026-12-01T12:00:00+00:00",
            }
        )
        self.assertEqual(cleaned["files"], ["backend/src/auth.py"])
        self.assertEqual(cleaned["file_hashes"], {"backend/src/auth.py": "aabbccdd11223344"})
        self.assertEqual(cleaned["last_synced_at"], "2026-12-01T12:00:00+00:00")

        with self.assertRaises(AppError):
            graph_service.normalize_node_metadata({"file_hashes": {"a.py": "not-hex-hash!"}})
        with self.assertRaises(AppError):
            graph_service.normalize_node_metadata({"file_hashes": "bad"})
        with self.assertRaises(AppError):
            graph_service.normalize_node_metadata(
                {"file_hashes": {f"f{i}.py": "12345678" for i in range(201)}}
            )

        merged = io_service._merge_node_metadata(
            {"files": ["a.py"], "file_hashes": {"a.py": "11111111"}},
            {"files": ["b.py"], "file_hashes": {"b.py": "22222222"}, "last_synced_at": "2026-12-02T00:00:00Z"},
        )
        self.assertEqual(merged["file_hashes"], {"a.py": "11111111", "b.py": "22222222"})
        self.assertEqual(merged["last_synced_at"], "2026-12-02T00:00:00Z")

        md = mcp_server.format_node_l2(
            {
                "name": "Auth Service",
                "brief": "JWT auth",
                "version": 2,
                "metadata": cleaned,
                "sections": [],
            }
        )
        self.assertIn("Synced: `2026-12-01`", md)
        self.assertNotIn("aabbccdd11223344", md)

    def test_compute_drift_summary_detects_changed_missing_untracked(self) -> None:
        nodes = [
            {
                "id": "n1",
                "name": "Auth Service",
                "metadata": {
                    "files": ["src/auth.py", "src/old.py"],
                    "file_hashes": {"src/auth.py": "aaaa1111", "src/old.py": "bbbb2222"},
                },
            }
        ]
        clean = graph_service._compute_drift_summary(
            nodes,
            last_synced_commit="abc123",
            current_commit_sha="abc123",
            current_file_hashes={"src/auth.py": "aaaa1111", "src/old.py": "bbbb2222"},
        )
        self.assertFalse(clean["stale"])
        self.assertFalse(clean["commit_drift"])
        self.assertEqual(clean["tracked_file_count"], 2)
        self.assertEqual(clean["hashed_file_count"], 2)

        dirty = graph_service._compute_drift_summary(
            nodes,
            last_synced_commit="abc123",
            current_commit_sha="def456",
            current_file_hashes={"src/auth.py": "ffff9999", "src/new.py": "cccc3333"},
        )
        self.assertTrue(dirty["stale"])
        self.assertTrue(dirty["commit_drift"])
        self.assertEqual(len(dirty["stale_nodes"]), 1)
        self.assertEqual(dirty["stale_nodes"][0]["changed_files"], ["src/auth.py"])
        self.assertEqual(dirty["stale_nodes"][0]["missing_files"], ["src/old.py"])
        self.assertEqual(dirty["untracked_files"], ["src/new.py"])

    def test_snippet_extracts_from_sections_and_search_renders_anchors(self) -> None:
        node = {
            "id": "n1",
            "name": "Auth Service",
            "brief": "Handles login",
            "description": "Core authentication module.",
            "categories": ["Module"],
            "metadata": {"files": ["src/auth/mfa.py"], "symbols": ["verify_totp"]},
            "sections": [{"title": "MFA Flow", "content": "Supports TOTP verification during login."}],
        }
        snip = graph_service._build_snippet(node, "TOTP verification")
        self.assertIn("[MFA Flow]", snip)
        self.assertIn("TOTP verification", snip)

        conn = MagicMock()
        ctx = {"actor": {"id": "u1"}}
        with patch.object(mcp_server.graph_service, "search_nodes", return_value=[{**node, "snippet": snip}]):
            _, md = mcp_server._tool_search_nodes(conn, ctx, "r1", {"query": "verify_totp"}, "req1")
        self.assertIn("Files: `src/auth/mfa.py`", md)
        self.assertIn("Symbols: `verify_totp`", md)

    def test_analyze_change_impact_single_traversal_and_symbols_md(self) -> None:
        fake_impact = {
            "repository_id": "r1",
            "depth": 2,
            "direction": "both",
            "seed_nodes": [
                {
                    "id": "n_auth",
                    "name": "Auth Service",
                    "brief": "JWT auth",
                    "categories": ["Module"],
                    "metadata": {"files": ["auth/service.py"], "symbols": ["verify_jwt"]},
                }
            ],
            "impacted_nodes": [
                {
                    "id": "n_api",
                    "name": "API Gateway",
                    "brief": "HTTP entrypoint",
                    "categories": ["API & Contract"],
                    "hop": 1,
                    "metadata": {"files": ["api/gw.py"], "symbols": ["handle_req"]},
                },
                {
                    "id": "n_db",
                    "name": "User Store",
                    "brief": "PG users",
                    "categories": ["Data Model"],
                    "hop": 1,
                    "metadata": {"files": ["db/users.py"], "symbols": ["fetch_user"]},
                },
            ],
            "hops": {"n_api": 1, "n_db": 1},
            "upstream_ids": ["n_api"],
            "downstream_ids": ["n_db"],
            "edges": [
                {"node_a_id": "n_api", "node_b_id": "n_auth", "is_directed": True, "relation_type": "calls"},
                {"node_a_id": "n_auth", "node_b_id": "n_db", "is_directed": True, "relation_type": "reads_from"},
            ],
            "unresolved_targets": ["missing.py"],
        }
        conn = MagicMock()
        ctx = {"actor": {"id": "u1"}}
        with (
            patch.object(mcp_server.graph_service, "analyze_change_impact", return_value=fake_impact) as m_imp,
            patch.object(mcp_server.graph_service, "traverse_impact_graph") as m_trav,
            patch.object(mcp_server.graph_service, "get_snapshot") as m_snap,
        ):
            structured, md = mcp_server._tool_analyze_change_impact(
                conn, ctx, "r1", {"files": ["auth/service.py"], "depth": 2}, "req1"
            )
        m_imp.assert_called_once()
        m_trav.assert_not_called()
        m_snap.assert_not_called()
        self.assertIn("`verify_jwt`", md)
        self.assertIn("`handle_req`", md)
        self.assertIn("`fetch_user`", md)
        self.assertIn("[[API Gateway]] --[calls]--> [[Auth Service]]", md)
        self.assertEqual(structured["hops"], {"n_api": 1, "n_db": 1})

    def test_get_project_digest_canonical_order_hubs_symbols_and_drift(self) -> None:
        fake_digest = {
            "repository": {
                "id": "r1",
                "name": "Demo",
                "description": "Demo repo",
                "version": 3,
                "node_count": 12,
                "edge_count": 18,
                "metadata": {"last_synced_commit": "aaa111", "last_synced_at": "2026-12-01T00:00:00Z"},
            },
            "home_node": None,
            "categories": [
                {"name": "Workflow", "node_count": 2},
                {"name": "Architecture", "node_count": 1},
                {"name": "Module", "node_count": 5},
            ],
            "hub_nodes": [
                {
                    "id": f"n{i}",
                    "name": f"Hub {i}",
                    "brief": f"Hub {i} brief",
                    "neighbor_count": 10 - i,
                    "metadata": {"files": [f"src/h{i}.py"], "symbols": [f"fn_{i}"]},
                }
                for i in range(6)
            ],
            "delta_nodes": [],
            "freshness": {
                "stale": True,
                "commit_drift": True,
                "last_synced_commit": "aaa111",
                "current_commit_sha": "bbb222",
                "tracked_file_count": 6,
                "hashed_file_count": 6,
                "stale_nodes": [],
            },
        }
        fake_snap = {"nodes": [{"id": f"n{i}", "name": f"Hub {i}"} for i in range(6)], "edges": []}
        conn = MagicMock()
        ctx = {"actor": {"id": "u1"}}
        with (
            patch.object(mcp_server.graph_service, "get_project_digest", return_value=fake_digest),
            patch.object(mcp_server.graph_service, "get_snapshot", return_value=fake_snap),
        ):
            _, md = mcp_server._tool_get_project_digest(
                conn, ctx, "r1", {"token_budget": 1200, "current_commit_sha": "bbb222"}, "req1"
            )
        self.assertIn("Architecture (1), Module (5), Workflow (2)", md)
        self.assertIn("Drift warning", md)
        self.assertIn("`fn_0`", md)
        self.assertIn("[[Hub 5]]", md)

    def test_sync_project_delta_delegates_auto_mode_with_sections_and_hashes(self) -> None:
        conn = MagicMock()
        ctx = {
            "actor": {"id": "u1"},
            "authorization_id": "a1",
            "approval_mode": "auto",
            "scopes": {"graph:write"},
        }
        fake_res = {
            "mode": "auto_applied",
            "repository_id": "r1",
            "commit_sha": "c1",
            "created_nodes": [],
            "updated_nodes": [{"id": "n1", "name": "Auth Service", "version": 2}],
            "applied_edges": [],
            "revision_ids": ["rev1"],
            "repository_metadata": {"last_synced_commit": "c1"},
        }
        payload = {
            "commit_sha": "c1",
            "file_hashes": {"src/auth.py": "12345678"},
            "sections": [{"name": "Auth Service", "section_title": "Delta", "content": "Updated TTL"}],
        }
        with patch.object(mcp_server.graph_service, "sync_project_delta", return_value=fake_res) as m_sync:
            res, md = mcp_server._tool_sync_project_delta(conn, ctx, "r1", payload, "req1")
        m_sync.assert_called_once_with(
            conn,
            ctx["actor"],
            "r1",
            payload,
            authorization_id="a1",
            source="mcp",
            request_id="req1",
            default_directed=True,
        )
        self.assertEqual(res["mode"], "auto_applied")
        self.assertIn("Updated: 1", md)

    def test_patch_node_section_accepts_title_and_section_title_fallback(self) -> None:
        conn = MagicMock()
        actor = {"id": "00000000-0000-0000-0000-000000000001"}
        rid = "00000000-0000-0000-0000-000000000003"
        nid = "00000000-0000-0000-0000-000000000010"
        state = {
            "id": nid,
            "name": "Auth Service",
            "brief": "Auth",
            "description": "Core auth",
            "version": 1,
            "metadata": {},
            "sections": [{"title": "Overview", "content": "Initial"}],
        }

        def _fake_set_sections(_conn, _nid, sections):
            state["sections"] = [
                {"title": s.get("section_title") or s.get("title") or "", "content": s.get("content") or ""}
                for s in sections
            ]

        def _fake_fetch(_conn, _rid, _nid):
            state["version"] += 1
            return {**state, "sections": [dict(s) for s in state["sections"]]}

        with (
            patch.object(graph_service, "get_repo_for_write", return_value={"id": rid, "version": 1}),
            patch.object(graph_service, "resolve_node_ref", side_effect=lambda *_: {**state, "sections": [dict(s) for s in state["sections"]]}),
            patch.object(graph_service, "_set_sections", side_effect=_fake_set_sections),
            patch.object(graph_service, "_fetch_node", side_effect=_fake_fetch),
            patch.object(graph_service.cache, "invalidate_repo"),
        ):
            # 1. Accepts "title" without "section_title" or "action" (defaults action="upsert")
            updated = graph_service.patch_node_section(
                conn,
                actor,
                rid,
                "Auth Service",
                {"node": "Auth Service", "title": "Token TTL", "content": "Changed to 900s"},
            )
            titles = {s["title"]: s["content"] for s in updated["sections"]}
            self.assertEqual(titles["Overview"], "Initial")
            self.assertEqual(titles["Token TTL"], "Changed to 900s")

            # 2. Fallback order: section_title takes precedence over title
            updated2 = graph_service.patch_node_section(
                conn,
                actor,
                rid,
                "Auth Service",
                {"section_title": "Primary", "title": "Secondary", "content": "Prefers section_title"},
            )
            titles2 = {s["title"]: s["content"] for s in updated2["sections"]}
            self.assertIn("Primary", titles2)
            self.assertNotIn("Secondary", titles2)

            # 3. Still rejects completely empty patch payload
            with self.assertRaises(AppError) as empty_err:
                graph_service.patch_node_section(conn, actor, rid, "Auth Service", {})
            self.assertEqual(empty_err.exception.status, 400)

    def test_sync_project_delta_title_nested_sections_and_noop_node_touch(self) -> None:
        conn = MagicMock()
        conn.execute.return_value.fetchone.return_value = {"metadata": {}, "version": 2}
        actor = {"id": "00000000-0000-0000-0000-000000000001"}
        rid = "00000000-0000-0000-0000-000000000003"
        nid = "00000000-0000-0000-0000-000000000010"
        state = {
            "id": nid,
            "name": "Auth Service",
            "brief": "Auth",
            "description": "Core auth",
            "version": 1,
            "metadata": {},
            "sections": [{"title": "Overview", "content": "Initial"}],
        }

        def _fake_set_sections(_conn, _nid, sections):
            state["sections"] = [
                {"title": s.get("section_title") or s.get("title") or "", "content": s.get("content") or ""}
                for s in sections
            ]

        def _fake_fetch(_conn, _rid, _nid):
            state["version"] += 1
            return {**state, "sections": [dict(s) for s in state["sections"]]}

        with (
            patch.object(graph_service, "get_repo_for_write", return_value={"id": rid, "version": 1}),
            patch.object(graph_service, "resolve_node_ref", side_effect=lambda *_: {**state, "sections": [dict(s) for s in state["sections"]]}),
            patch.object(graph_service, "get_node", side_effect=lambda *_: {**state, "sections": [dict(s) for s in state["sections"]]}),
            patch.object(graph_service, "_set_sections", side_effect=_fake_set_sections),
            patch.object(graph_service, "_fetch_node", side_effect=_fake_fetch),
            patch.object(graph_service, "update_node") as m_update_node,
            patch.object(graph_service, "record_revision", side_effect=lambda *a, **kw: {"id": "rev-1"}),
            patch.object(graph_service.cache, "invalidate_repo"),
        ):
            # 1. No-op nodes: [{"name": "..."}] + top-level sections using "node" + "title"
            res = graph_service.sync_project_delta(
                conn,
                actor,
                rid,
                {
                    "nodes": [{"name": "Auth Service"}],
                    "sections": [{"node": "Auth Service", "title": "Token TTL", "content": "900s (15m)"}],
                },
            )
            self.assertEqual(res["mode"], "auto_applied")
            m_update_node.assert_not_called()
            sec_map = {s["title"]: s["content"] for s in state["sections"]}
            self.assertEqual(sec_map["Overview"], "Initial")
            self.assertEqual(sec_map["Token TTL"], "900s (15m)")

            # 2. Top-level sections using "node_ref" + "section_title" updates existing section
            res2 = graph_service.sync_project_delta(
                conn,
                actor,
                rid,
                {
                    "sections": [{"node_ref": "Auth Service", "section_title": "Token TTL", "content": "900s verified"}],
                },
            )
            self.assertEqual(res2["mode"], "auto_applied")
            sec_map2 = {s["title"]: s["content"] for s in state["sections"]}
            self.assertEqual(sec_map2["Token TTL"], "900s verified")

            # 3. Node entry in nodes[] with nested sections: [{"title": ..., "content": ...}] merges cleanly
            res3 = graph_service.sync_project_delta(
                conn,
                actor,
                rid,
                {
                    "nodes": [
                        {
                            "node": "Auth Service",
                            "sections": [{"title": "Cookie Name", "content": "steam_session_jwt"}],
                        }
                    ],
                },
            )
            self.assertEqual(res3["mode"], "auto_applied")
            sec_map3 = {s["title"]: s["content"] for s in state["sections"]}
            self.assertEqual(sec_map3["Overview"], "Initial")
            self.assertEqual(sec_map3["Token TTL"], "900s verified")
            self.assertEqual(sec_map3["Cookie Name"], "steam_session_jwt")

            # 4. Pure no-op nodes: [{"name": "..."}] alone succeeds without raising 400
            res4 = graph_service.sync_project_delta(conn, actor, rid, {"nodes": [{"name": "Auth Service"}]})
            self.assertEqual(res4["mode"], "auto_applied")
            self.assertEqual(len(res4["revision_ids"]), 1)

        # 5. Review mode in MCP server: no-op node produces no bogus proposal, title section creates proposal
        review_ctx = {
            "actor": actor,
            "authorization_id": "auth-1",
            "approval_mode": "review",
            "scopes": {"proposal:create"},
        }
        with (
            patch.object(mcp_server.graph_service, "resolve_node_ref", return_value=state),
            patch.object(mcp_server.graph_service, "get_node", return_value=state),
            patch.object(
                mcp_server.ai_service,
                "create_proposal",
                side_effect=lambda _c, _a, _r, payload, **kw: {"id": "prop-1", "payload": payload},
            ) as m_prop,
        ):
            rev_res, _ = mcp_server._tool_sync_project_delta(
                conn,
                review_ctx,
                rid,
                {
                    "nodes": [{"name": "Auth Service"}],
                    "sections": [{"node": "Auth Service", "title": "Review Delta", "content": "Pending review"}],
                },
                "req-rev",
            )
        self.assertEqual(rev_res["mode"], "proposal_created")
        self.assertEqual(len(rev_res["proposals"]), 1)
        m_prop.assert_called_once()
        prop_sections = {s["title"]: s["content"] for s in rev_res["proposals"][0]["payload"]["sections"]}
        self.assertEqual(prop_sections["Review Delta"], "Pending review")


class TestHttpWireOptionsAndDriftRoute(unittest.TestCase):
    def test_resolve_mcp_wire_options_precedence_and_drift_route(self) -> None:
        try:
            from knn.interfaces.http import api_v1
        except Exception as exc:  # pragma: no cover - optional FastAPI in offline envs
            self.skipTest(f"FastAPI unavailable: {exc}")

        def _fake_req(query: dict | None = None, headers: dict | None = None):
            req = MagicMock()
            req.query_params = query or {}
            req.headers = {k.lower(): v for k, v in (headers or {}).items()}
            return req

        # 1. Default server mode -> compact, no structuredContent
        self.assertEqual(api_v1._resolve_mcp_wire_options(_fake_req(), None), ("compact", False))
        # 2. Header X-KNN-MCP-Profile: full -> full + structuredContent
        self.assertEqual(
            api_v1._resolve_mcp_wire_options(_fake_req(headers={"x-knn-mcp-profile": "full"}), None),
            ("full", True),
        )
        # 3. Query param overrides header
        self.assertEqual(
            api_v1._resolve_mcp_wire_options(
                _fake_req(query={"profile": "compact", "structured": "true"}, headers={"x-knn-mcp-profile": "full"}),
                None,
            ),
            ("compact", True),
        )
        # 4. Local config default respected when no query/header
        self.assertEqual(
            api_v1._resolve_mcp_wire_options(
                _fake_req(),
                {"default_profile": "full", "include_structured_content": True},
            ),
            ("full", True),
        )
        # 5. Invalid profile raises 400
        with self.assertRaises(AppError) as bad:
            api_v1._resolve_mcp_wire_options(_fake_req(query={"profile": "bad"}), None)
        self.assertEqual(bad.exception.status, 400)

        # 6. Drift endpoint registered
        routes = {
            (route.path, tuple(sorted(route.methods or [])))
            for route in api_v1.app.routes
            if hasattr(route, "methods")
        }
        self.assertIn(("/api/v1/repositories/{repo_id}/drift", ("POST",)), routes)


class TestAliasFixHeadingAndContentGuard(unittest.TestCase):
    def test_resolve_node_ref_alias_sql_order_by_matches_distinct_select(self) -> None:
        executed_sql: list[str] = []
        rid = "00000000-0000-0000-0000-000000000003"
        nid = "00000000-0000-0000-0000-000000000010"

        class _FakeCursor:
            def __init__(self, sql: str):
                self._sql = sql

            def fetchone(self):
                return None

            def fetchall(self):
                if "a.normalized_alias = %s" in self._sql:
                    return [{"id": nid, "name": "Auth Service"}]
                return []

        conn = MagicMock()

        def _fake_exec(sql, params=None):
            executed_sql.append(sql)
            return _FakeCursor(sql)

        conn.execute.side_effect = _fake_exec
        fake_node = {"id": nid, "name": "Auth Service"}
        with patch.object(graph_service, "_fetch_node", return_value=fake_node):
            resolved = graph_service.resolve_node_ref(conn, rid, "auth-alias")

        self.assertEqual(resolved["id"], nid)
        alias_queries = [q for q in executed_sql if "a.normalized_alias = %s" in q]
        self.assertEqual(len(alias_queries), 1)
        self.assertIn("SELECT DISTINCT n.id::text AS id, n.name", alias_queries[0])
        self.assertIn("ORDER BY n.name, id", alias_queries[0])
        self.assertNotIn("ORDER BY n.name, n.id", alias_queries[0])

    def test_section_title_precedence_and_patch_node_section_heading(self) -> None:
        # Strict precedence: section_title > title > heading (whitespace/empty falls through)
        cases = [
            ({"section_title": "S", "title": "T", "heading": "H"}, "S"),
            ({"section_title": "   ", "title": "T", "heading": "H"}, "T"),
            ({"section_title": "", "title": "  ", "heading": "H"}, "H"),
            ({"heading": "  Only Heading  "}, "Only Heading"),
            ({}, ""),
        ]
        for payload, expected in cases:
            self.assertEqual(mcp_server._resolve_section_title(payload), expected)
            raw_extracted = graph_service._extract_section_title(payload)
            if expected:
                self.assertEqual(raw_extracted.strip(), expected)
            else:
                self.assertIsNone(raw_extracted)

        # Full-profile patch_node_section schema exposes heading; compact schema stays unchanged
        full_patch = next(t for t in mcp_server.TOOL_DEFINITIONS if t["name"] == "patch_node_section")
        self.assertIn("heading", full_patch["inputSchema"]["properties"])
        self.assertEqual(len(mcp_server.COMPACT_TOOL_DEFINITIONS), 6)
        self.assertLessEqual(_estimate_schema_tokens(mcp_server.COMPACT_TOOL_DEFINITIONS), 450)

        # patch_node_section accepts heading and mentions heading in empty-payload 400 error
        conn = MagicMock()
        actor = {"id": "00000000-0000-0000-0000-000000000001"}
        rid = "00000000-0000-0000-0000-000000000003"
        nid = "00000000-0000-0000-0000-000000000010"
        state = {
            "id": nid,
            "name": "Auth Service",
            "brief": "Auth",
            "description": "Core auth",
            "version": 1,
            "metadata": {},
            "sections": [],
        }

        def _fake_set_sections(_conn, _nid, sections):
            state["sections"] = [
                {"title": s.get("title") or "", "content": s.get("content") or ""}
                for s in sections
            ]

        with (
            patch.object(graph_service, "get_repo_for_write", return_value={"id": rid, "version": 1}),
            patch.object(graph_service, "resolve_node_ref", side_effect=lambda *_: {**state, "sections": [dict(s) for s in state["sections"]]}),
            patch.object(graph_service, "_set_sections", side_effect=_fake_set_sections),
            patch.object(graph_service, "_fetch_node", side_effect=lambda *_: {**state, "sections": [dict(s) for s in state["sections"]]}),
            patch.object(graph_service.cache, "invalidate_repo"),
        ):
            updated = graph_service.patch_node_section(
                conn, actor, rid, "Auth Service", {"heading": "Rate Limits", "content": "100 rpm"}
            )
            self.assertEqual(updated["sections"], [{"title": "Rate Limits", "content": "100 rpm"}])

            with self.assertRaises(AppError) as empty_err:
                graph_service.patch_node_section(conn, actor, rid, "Auth Service", {})
            self.assertEqual(empty_err.exception.status, 400)
            self.assertIn("heading", empty_err.exception.message)

    def test_sync_project_delta_content_description_alias_and_collision_guard(self) -> None:
        conn = MagicMock()
        conn.execute.return_value.fetchone.return_value = {"metadata": {}, "version": 2}
        actor = {"id": "00000000-0000-0000-0000-000000000001"}
        rid = "00000000-0000-0000-0000-000000000003"
        nid = "00000000-0000-0000-0000-000000000010"

        # 1. Create path: node-level content -> description, explicit description="" wins, non-string passed raw
        created_payloads: list[dict] = []

        def _fake_create(_conn, _actor, _rid, payload):
            created_payloads.append(dict(payload))
            return {"id": nid, "name": payload["name"], "version": 1, "description": payload["description"], "sections": payload.get("sections", [])}

        with (
            patch.object(graph_service, "get_repo_for_write", return_value={"id": rid, "version": 1}),
            patch.object(graph_service, "resolve_node_ref", side_effect=AppError(404, "not_found", "missing")),
            patch.object(graph_service, "create_node", side_effect=_fake_create),
            patch.object(graph_service, "record_revision", return_value={"id": "rev-1"}),
            patch.object(graph_service.cache, "invalidate_repo"),
        ):
            graph_service.sync_project_delta(
                conn,
                actor,
                rid,
                {
                    "nodes": [
                        {"name": "NewContent", "content": "Body from content"},
                        {"name": "EmptyDescWins", "description": "", "content": "Should not override"},
                        {"name": "InlineGuard", "heading": "H", "content": "Section body"},
                        {"name": "Combined", "content": "Main body", "sections": [{"heading": "H", "content": "sec"}]},
                        {"name": "NonStringRaw", "content": 12345},
                    ]
                },
            )

        by_name = {p["name"]: p for p in created_payloads}
        self.assertEqual(by_name["NewContent"]["description"], "Body from content")
        self.assertEqual(by_name["EmptyDescWins"]["description"], "")
        self.assertEqual(by_name["InlineGuard"]["description"], "")
        self.assertEqual(by_name["InlineGuard"]["sections"], [{"title": "H", "content": "Section body"}])
        self.assertEqual(by_name["Combined"]["description"], "Main body")
        self.assertEqual(by_name["Combined"]["sections"], [{"heading": "H", "content": "sec"}])
        self.assertEqual(by_name["NonStringRaw"]["description"], 12345)

        # 2. Update path: content -> description, collision guard, description="" wins, combined sections+content
        existing = {
            "id": nid,
            "name": "Existing",
            "brief": "Brief",
            "description": "Original desc",
            "version": 1,
            "metadata": {},
            "sections": [],
        }
        update_payloads: list[dict] = []
        patch_payloads: list[dict] = []

        def _fake_update(_conn, _actor, _rid, _nid, payload):
            update_payloads.append(dict(payload))
            return {**existing, "version": existing["version"] + 1}

        def _fake_patch(_conn, _actor, _rid, _nid, payload):
            patch_payloads.append(dict(payload))
            return {**existing, "version": existing["version"] + 1}

        with (
            patch.object(graph_service, "get_repo_for_write", return_value={"id": rid, "version": 1}),
            patch.object(graph_service, "resolve_node_ref", return_value=existing),
            patch.object(graph_service, "get_node", return_value=existing),
            patch.object(graph_service, "update_node", side_effect=_fake_update),
            patch.object(graph_service, "patch_node_section", side_effect=_fake_patch),
            patch.object(graph_service, "record_revision", return_value={"id": "rev-2"}),
            patch.object(graph_service.cache, "invalidate_repo"),
        ):
            # 2a. Collision guard: inline heading + content updates section ONLY, leaves description untouched
            graph_service.sync_project_delta(
                conn, actor, rid, {"nodes": [{"name": "Existing", "heading": "H", "content": "sec"}]}
            )
            self.assertEqual(len(update_payloads), 0)
            self.assertEqual(len(patch_payloads), 1)
            self.assertEqual(patch_payloads[0]["section_title"], "H")
            self.assertEqual(patch_payloads[0]["content"], "sec")

            # 2b. Pure node-level content updates description
            graph_service.sync_project_delta(
                conn, actor, rid, {"nodes": [{"name": "Existing", "content": "Updated via content"}]}
            )
            self.assertEqual(update_payloads[-1]["description"], "Updated via content")

            # 2c. Explicit description="" wins over content
            graph_service.sync_project_delta(
                conn, actor, rid, {"nodes": [{"name": "Existing", "description": "", "content": "Ignored"}]}
            )
            self.assertEqual(update_payloads[-1]["description"], "")

            # 2d. Combined node-level content + sections[{heading, content}]
            patch_payloads.clear()
            graph_service.sync_project_delta(
                conn,
                actor,
                rid,
                {"nodes": [{"name": "Existing", "content": "body", "sections": [{"heading": "H", "content": "sec"}]}]},
            )
            self.assertEqual(update_payloads[-1]["description"], "body")
            self.assertEqual(len(patch_payloads), 1)
            self.assertEqual(patch_payloads[0]["section_title"], "H")
            self.assertEqual(patch_payloads[0]["content"], "sec")

    def test_sync_project_delta_review_mode_normalizes_content_and_heading(self) -> None:
        conn = MagicMock()
        actor = {"id": "00000000-0000-0000-0000-000000000001"}
        rid = "00000000-0000-0000-0000-000000000003"
        nid = "00000000-0000-0000-0000-000000000010"
        review_ctx = {
            "actor": actor,
            "authorization_id": "auth-1",
            "approval_mode": "review",
            "scopes": {"proposal:create"},
        }
        existing = {
            "id": nid,
            "name": "Existing",
            "brief": "Brief",
            "description": "Original desc",
            "version": 1,
            "metadata": {},
            "sections": [],
        }

        def _fake_resolve(_conn, _rid, ref):
            if ref == "Existing":
                return existing
            raise AppError(404, "not_found", "missing")

        captured: list[dict] = []

        def _fake_proposal(_conn, _actor, _rid, payload, **kw):
            captured.append(dict(payload))
            return {"id": f"prop-{len(captured)}", "payload": payload}

        with (
            patch.object(mcp_server.graph_service, "resolve_node_ref", side_effect=_fake_resolve),
            patch.object(mcp_server.graph_service, "get_node", return_value=existing),
            patch.object(mcp_server.ai_service, "create_proposal", side_effect=_fake_proposal),
        ):
            res, _ = mcp_server._tool_sync_project_delta(
                conn,
                review_ctx,
                rid,
                {
                    "nodes": [
                        # New node with content + sections[{heading, content}]
                        {"name": "NewNode", "content": "New body", "sections": [{"heading": "H1", "content": "S1"}]},
                        # New node with explicit description="" wins over content
                        {"name": "NewEmptyDesc", "description": "", "content": "Ignored"},
                        # Existing node with inline heading + content -> section only, no description overwrite
                        {"name": "Existing", "heading": "H2", "content": "S2"},
                        # Existing node with pure content -> updates description
                        {"name": "Existing", "content": "Updated body"},
                    ]
                },
                "req-rev-2",
            )

        self.assertEqual(res["mode"], "proposal_created")
        self.assertEqual(len(captured), 4)

        p_new = captured[0]
        self.assertEqual(p_new["op"], "create_node")
        self.assertEqual(p_new["description"], "New body")
        self.assertEqual(p_new["sections"][0]["title"], "H1")

        p_empty = captured[1]
        self.assertEqual(p_empty["op"], "create_node")
        self.assertEqual(p_empty["description"], "")

        p_inline = captured[2]
        self.assertEqual(p_inline["op"], "update_node")
        self.assertNotIn("description", p_inline)
        self.assertEqual(p_inline["sections"], [{"title": "H2", "content": "S2"}])

        p_upd = captured[3]
        self.assertEqual(p_upd["op"], "update_node")
        self.assertEqual(p_upd["description"], "Updated body")


if __name__ == "__main__":
    unittest.main()
