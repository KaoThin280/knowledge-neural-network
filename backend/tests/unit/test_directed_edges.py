"""Unit tests for Hybrid Directed & Labeled Edges (Migration 006, backend service, and Arm K benchmark)."""

from __future__ import annotations

from pathlib import Path
import re
import sys
import types
import unittest

REPO_ROOT = Path(__file__).resolve().parents[3]
BACKEND_SRC = REPO_ROOT / "backend" / "src"
for _p in (str(BACKEND_SRC), str(REPO_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

# Allow importing backend modules in environments without optional runtime packages installed.
if "psycopg" not in sys.modules:
    try:
        __import__("psycopg")
    except ImportError:
        _fake_psycopg = types.ModuleType("psycopg")
        _fake_psycopg.__path__ = []  # type: ignore[attr-defined]
        _fake_errors = types.ModuleType("psycopg.errors")
        _fake_rows = types.ModuleType("psycopg.rows")

        class _PgError(Exception):
            pass

        class _IntegrityError(_PgError):
            pass

        class _UniqueViolation(_IntegrityError):
            pass

        class _ForeignKeyViolation(_IntegrityError):
            pass

        class _CheckViolation(_IntegrityError):
            pass

        class _OperationalError(_PgError):
            pass

        _fake_psycopg.Error = _PgError
        _fake_psycopg.IntegrityError = _IntegrityError
        _fake_psycopg.Connection = object
        _fake_errors.UniqueViolation = _UniqueViolation
        _fake_errors.ForeignKeyViolation = _ForeignKeyViolation
        _fake_errors.CheckViolation = _CheckViolation
        _fake_errors.OperationalError = _OperationalError
        _fake_rows.dict_row = object()
        _fake_psycopg.errors = _fake_errors
        _fake_psycopg.rows = _fake_rows
        sys.modules["psycopg"] = _fake_psycopg
        sys.modules["psycopg.errors"] = _fake_errors
        sys.modules["psycopg.rows"] = _fake_rows

from knn.core.errors import AppError
from knn.modules.knowledge_graph import service as graph_service
from benchmarks.token_eval.runner.arm_adapters import (
    InMemoryKNNGraph,
    KNN_COMPACT_TOOL_SCHEMAS,
    REPO_TOOL_SCHEMAS,
)
from benchmarks.token_eval.runner.openrouter_client import estimate_tool_schema_tokens


class TestBackendDirectedEdgeGuards(unittest.TestCase):
    def test_relation_type_presets_and_normalization(self) -> None:
        expected_presets = (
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
        self.assertEqual(graph_service.RELATION_TYPE_PRESETS, expected_presets)

        self.assertEqual(graph_service.normalize_relation_type(None), "related")
        self.assertEqual(graph_service.normalize_relation_type(""), "related")
        self.assertEqual(graph_service.normalize_relation_type("   ", default="depends_on"), "depends_on")
        self.assertEqual(graph_service.normalize_relation_type("  calls  "), "calls")
        self.assertEqual(graph_service.normalize_relation_type("a" * 64), "a" * 64)

        with self.assertRaises(AppError) as ctx_len:
            graph_service.normalize_relation_type("a" * 65)
        self.assertEqual(ctx_len.exception.status, 400)

        with self.assertRaises(AppError) as ctx_nul:
            graph_service.normalize_relation_type("calls\0bad")
        self.assertEqual(ctx_nul.exception.status, 400)

        with self.assertRaises(AppError) as ctx_type:
            graph_service.normalize_relation_type(123)  # type: ignore[arg-type]
        self.assertEqual(ctx_type.exception.status, 400)

    def test_no_legacy_edge_on_conflict_clauses_in_backend(self) -> None:
        knn_root = BACKEND_SRC / "knn"
        legacy_pattern = re.compile(
            r"ON\s+CONFLICT\s*\(\s*repository_id\s*,\s*node_a_id\s*,\s*node_b_id\s*\)",
            re.IGNORECASE,
        )
        offenders: list[str] = []
        for py_file in sorted(knn_root.rglob("*.py")):
            text = py_file.read_text(encoding="utf-8")
            if legacy_pattern.search(text):
                offenders.append(py_file.relative_to(REPO_ROOT).as_posix())
        self.assertEqual(offenders, [], f"Legacy ON CONFLICT found in: {offenders}")

    def test_migration_006_idempotent_ddl_and_constraints(self) -> None:
        mig_path = REPO_ROOT / "backend" / "migrations" / "006_directed_labeled_edges.sql"
        self.assertTrue(mig_path.exists(), f"Missing migration file: {mig_path}")
        sql = mig_path.read_text(encoding="utf-8")
        self.assertIn("IF NOT EXISTS", sql)
        self.assertIn("IF EXISTS", sql)
        self.assertIn("edges_undirected_uniq", sql)
        self.assertIn("edges_directed_uniq", sql)
        self.assertIn("edges_no_self_loop_chk", sql)
        self.assertIn("edges_relation_type_len_chk", sql)
        self.assertIn("edges_source_dir_idx", sql)
        self.assertIn("edges_target_dir_idx", sql)
        self.assertIn("WHERE NOT is_directed", sql)
        self.assertIn("WHERE is_directed", sql)


class TestInMemoryKNNGraphDirectedEdges(unittest.TestCase):
    def _sample_blueprint(self) -> dict:
        return {
            "project_name": "EdgeTestProject",
            "nodes": [
                {
                    "ref": "n_api",
                    "name": "API Gateway",
                    "brief": "HTTP entrypoint",
                    "categories": ["API & Contract"],
                    "files": ["api/gateway.py"],
                    "symbols": ["handle_request"],
                },
                {
                    "ref": "n_auth",
                    "name": "Auth Service",
                    "brief": "Validates JWT tokens",
                    "categories": ["Module"],
                    "files": ["auth/service.py"],
                    "symbols": ["verify_jwt"],
                },
                {
                    "ref": "n_db",
                    "name": "User Store",
                    "brief": "PostgreSQL user repository",
                    "categories": ["Data Model"],
                    "files": ["db/users.py"],
                    "symbols": ["fetch_user"],
                },
                {
                    "ref": "n_audit",
                    "name": "Audit Peer",
                    "brief": "Shared compliance peer",
                    "categories": ["Decision & Rule"],
                    "files": ["audit/log.py"],
                    "symbols": ["write_audit"],
                },
            ],
            "edges": [
                {
                    "from": "API Gateway",
                    "to": "Auth Service",
                    "is_directed": True,
                    "relation_type": "calls",
                },
                {
                    "from": "Auth Service",
                    "to": "User Store",
                    "is_directed": True,
                    "relation_type": "reads_from",
                },
                {
                    "from": "Auth Service",
                    "to": "Audit Peer",
                    "is_directed": False,
                    "relation_type": "related",
                },
            ],
        }

    def test_undirected_vs_directed_edge_dedup(self) -> None:
        graph = InMemoryKNNGraph(
            {
                "project_name": "DedupTest",
                "nodes": [
                    {"name": "Alpha", "brief": "Node A"},
                    {"name": "Beta", "brief": "Node B"},
                ],
                "edges": [],
            }
        )
        # Directed A->B and B->A coexist.
        self.assertTrue(graph._add_edge("alpha", "beta", is_directed=True, relation_type="calls"))
        self.assertTrue(graph._add_edge("beta", "alpha", is_directed=True, relation_type="calls"))
        # Duplicate directed A->B (case-insensitive relation) deduplicates.
        self.assertFalse(graph._add_edge("alpha", "beta", is_directed=True, relation_type="CALLS"))
        # Different relation_type on same directed pair coexists.
        self.assertTrue(graph._add_edge("alpha", "beta", is_directed=True, relation_type="depends_on"))

        # Undirected A--B and B--A deduplicate regardless of order & case.
        self.assertTrue(graph._add_edge("alpha", "beta", is_directed=False, relation_type="related"))
        self.assertFalse(graph._add_edge("beta", "alpha", is_directed=False, relation_type="related"))
        self.assertFalse(graph._add_edge("beta", "alpha", is_directed=False, relation_type="RELATED"))

        # Self-loops are rejected.
        self.assertFalse(graph._add_edge("alpha", "alpha", is_directed=True, relation_type="calls"))
        self.assertEqual(len(graph.edges), 4)

    def test_analyze_change_impact_directions_and_edge_labels(self) -> None:
        graph = InMemoryKNNGraph(self._sample_blueprint())

        # Upstream from Auth Service: includes API Gateway (caller) & undirected Audit Peer, NOT User Store.
        up_md = graph.analyze_change_impact(targets=["Auth Service"], depth=2, direction="upstream")
        self.assertIn("direction=upstream", up_md)
        self.assertIn("## Upstream Impact (Callers / Dependents)", up_md)
        self.assertNotIn("## Downstream Dependencies", up_md)
        self.assertIn("[[API Gateway]]", up_md)
        self.assertNotIn("[[User Store]]", up_md)
        self.assertIn("[[API Gateway]] --[calls]--> [[Auth Service]]", up_md)

        # Downstream from Auth Service: includes User Store (dependency) & undirected Audit Peer, NOT API Gateway.
        down_md = graph.analyze_change_impact(targets=["Auth Service"], depth=2, direction="downstream")
        self.assertIn("direction=downstream", down_md)
        self.assertIn("## Downstream Dependencies", down_md)
        self.assertNotIn("## Upstream Impact (Callers / Dependents)", down_md)
        self.assertIn("[[User Store]]", down_md)
        self.assertNotIn("[[API Gateway]]", down_md)
        self.assertIn("[[Auth Service]] --[reads_from]--> [[User Store]]", down_md)

        # Both directions: separates Upstream & Downstream and renders directed + undirected edge arrows.
        both_md = graph.analyze_change_impact(targets=["Auth Service"], depth=2, direction="both")
        self.assertIn("## Upstream Impact (Callers / Dependents)", both_md)
        self.assertIn("## Downstream Dependencies", both_md)
        self.assertIn("## Impacted Edges", both_md)
        self.assertIn("[[API Gateway]] --[calls]--> [[Auth Service]]", both_md)
        self.assertIn("[[Auth Service]] --[reads_from]--> [[User Store]]", both_md)
        self.assertIn("<--[related]-->", both_md)

    def test_sync_project_delta_preserves_relation_type_and_is_directed(self) -> None:
        graph = InMemoryKNNGraph(self._sample_blueprint())
        graph.sync_project_delta(
            commit_sha="abc1234",
            summary="Add cache dependency and peer link",
            nodes=[
                {
                    "name": "Session Cache",
                    "brief": "Redis token cache",
                    "categories": ["Data Model"],
                    "files": ["cache/redis.py"],
                    "symbols": ["get_session"],
                }
            ],
            edges=[
                {
                    "from": "Auth Service",
                    "to": "Session Cache",
                    "action": "create",
                    "is_directed": True,
                    "relation_type": "writes_to",
                },
                {
                    "from": "API Gateway",
                    "to": "Session Cache",
                    "action": "create",
                    "is_directed": False,
                    "relation_type": "shares_schema",
                },
            ],
        )

        # Verify stored edge metadata.
        dir_key = ("auth service", "session cache", True, "writes_to")
        self.assertIn(dir_key, graph.edges)
        self.assertTrue(graph.edges[dir_key]["is_directed"])
        self.assertEqual(graph.edges[dir_key]["relation_type"], "writes_to")

        undir_a, undir_b = sorted(("api gateway", "session cache"))
        undir_key = (undir_a, undir_b, False, "shares_schema")
        self.assertIn(undir_key, graph.edges)
        self.assertFalse(graph.edges[undir_key]["is_directed"])
        self.assertEqual(graph.edges[undir_key]["relation_type"], "shares_schema")

        # Verify formatting in get_node_details & get_project_digest.
        details = graph.get_node_details(name="Auth Service")
        self.assertIn("-> [writes_to] [[Session Cache]]", details)
        self.assertIn("<- [calls] [[API Gateway]]", details)
        self.assertIn("<-> [[Audit Peer]]", details)

        digest = graph.get_project_digest()
        self.assertIn("-> [writes_to] [[Session Cache]]", digest)

        # Remove directed edge specifically without affecting other edges.
        graph.sync_project_delta(
            commit_sha="def5678",
            edges=[
                {
                    "from": "Auth Service",
                    "to": "Session Cache",
                    "action": "remove",
                    "is_directed": True,
                    "relation_type": "writes_to",
                }
            ],
        )
        self.assertNotIn(dir_key, graph.edges)
        self.assertIn(undir_key, graph.edges)

    def test_arm_k_compact_schema_token_budget(self) -> None:
        compact_tools = REPO_TOOL_SCHEMAS + KNN_COMPACT_TOOL_SCHEMAS
        schema_tok = estimate_tool_schema_tokens(compact_tools)
        self.assertLessEqual(
            schema_tok,
            700,
            f"Arm K compact schema_tok={schema_tok} exceeds 700 tokens/turn budget",
        )


if __name__ == "__main__":
    unittest.main()
