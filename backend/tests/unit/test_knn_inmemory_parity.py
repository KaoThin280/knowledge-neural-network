"""Parity contract tests comparing benchmark InMemoryKNNGraph & ArmKAdapter against real backend MCP server.py."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import types
import unittest

REPO_ROOT = Path(__file__).resolve().parents[3]
BACKEND_SRC = REPO_ROOT / "backend" / "src"
for _p in (str(BACKEND_SRC), str(REPO_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

# Allow importing backend modules offline without poisoning sys.modules for other tests.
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

            class UniqueViolation(_PgError):
                pass

            class ForeignKeyViolation(_PgError):
                pass

            class CheckViolation(_PgError):
                pass

            class OperationalError(_PgError):
                pass

            psycopg_mod.Error = _PgError  # type: ignore[attr-defined]
            psycopg_errors.UniqueViolation = UniqueViolation  # type: ignore[attr-defined]
            psycopg_errors.ForeignKeyViolation = ForeignKeyViolation  # type: ignore[attr-defined]
            psycopg_errors.CheckViolation = CheckViolation  # type: ignore[attr-defined]
            psycopg_errors.OperationalError = OperationalError  # type: ignore[attr-defined]
            psycopg_rows.dict_row = object()  # type: ignore[attr-defined]
            psycopg_mod.errors = psycopg_errors  # type: ignore[attr-defined]
            psycopg_mod.rows = psycopg_rows  # type: ignore[attr-defined]
            psycopg_mod.Connection = object  # type: ignore[attr-defined]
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

            pool_mod.ConnectionPool = ConnectionPool  # type: ignore[attr-defined]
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

            jwt_mod.InvalidTokenError = InvalidTokenError  # type: ignore[attr-defined]
            jwt_mod.ExpiredSignatureError = ExpiredSignatureError  # type: ignore[attr-defined]
            jwt_mod.encode = lambda payload, secret, algorithm="HS256": json.dumps(payload, sort_keys=True)  # type: ignore[attr-defined]
            jwt_mod.decode = lambda token, secret, algorithms=None: json.loads(token)  # type: ignore[attr-defined]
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

            argon2_exc.VerifyMismatchError = VerifyMismatchError  # type: ignore[attr-defined]
            argon2_exc.InvalidHashError = InvalidHashError  # type: ignore[attr-defined]
            argon2_mod.PasswordHasher = PasswordHasher  # type: ignore[attr-defined]
            argon2_mod.exceptions = argon2_exc  # type: ignore[attr-defined]
            sys.modules["argon2"] = argon2_mod
            sys.modules["argon2.exceptions"] = argon2_exc


_install_offline_stubs()

from knn.interfaces.mcp import server as mcp_server
from benchmarks.token_eval.runner.arm_adapters import (
    ArmKAdapter,
    BENCHMARK_ACCESS_DENIED_MSG,
    InMemoryKNNGraph,
    KNN_COMPACT_TOOL_SCHEMAS,
    REPO_TOOL_SCHEMAS,
    RepoToolBox,
    build_arm_adapter,
)
from benchmarks.token_eval.runner.openrouter_client import (
    DEFAULT_MODEL,
    estimate_tokens,
    estimate_tool_schema_tokens,
)


KNN_SELF_FIXTURE = REPO_ROOT / "benchmarks" / "token_eval" / "fixtures" / "knn_self_v1"


class TestInMemoryVsRealMCPParity(unittest.TestCase):
    def setUp(self) -> None:
        bp_path = KNN_SELF_FIXTURE / "representations" / "K_knn" / "blueprint.json"
        self.blueprint = json.loads(bp_path.read_text(encoding="utf-8"))
        self.graph = InMemoryKNNGraph(self.blueprint)

    def test_compact_tool_names_and_budget_match_real_server(self) -> None:
        real_names = [t["name"] for t in mcp_server.COMPACT_TOOL_DEFINITIONS]
        bench_names = [t["function"]["name"] for t in KNN_COMPACT_TOOL_SCHEMAS]
        self.assertEqual(bench_names, real_names)

        # Combined Arm K compact schema stays within <= 700 token/turn budget.
        combined_tok = estimate_tool_schema_tokens(REPO_TOOL_SCHEMAS + KNN_COMPACT_TOOL_SCHEMAS)
        self.assertLessEqual(combined_tok, 700, f"Compact schema too large: {combined_tok}")

    def test_get_project_digest_is_bounded_top_hubs_not_full_dump(self) -> None:
        digest = self.graph.get_project_digest()
        self.assertIn("# Project Digest:", digest)
        self.assertIn("## Categories", digest)
        self.assertIn("## Top Hubs", digest)
        # Must NOT dump all 70 nodes at default budget=750 (parity with real server.py _tool_get_project_digest)
        hub_bullets = [line for line in digest.splitlines() if line.startswith("- [[")]
        self.assertLessEqual(len(hub_bullets), 10)
        self.assertLess(len(digest), 3200)

    def test_search_nodes_matches_real_server_format_and_anchors(self) -> None:
        # Search by symbol/file/section content (parity with upgraded backend search_nodes)
        res = self.graph.search_nodes(query="_NoRedirects")
        self.assertTrue(res.startswith("# Search: _NoRedirects ("))
        self.assertIn("CLI Stdio Bridge", res)
        self.assertIn("Files: `cli/knn_cli/bridge.py`", res)
        self.assertIn("Symbols:", res)
        # Must NOT emit unrequested L1 1-hop neighbor dump (that belongs to query_context)
        self.assertNotIn("## 1-Hop Neighbors", res)

        # query_context still provides 1-hop neighbors & edges
        ctx = self.graph.query_context(query="_NoRedirects")
        self.assertIn("## Matched Nodes", ctx)
        self.assertIn("## 1-Hop Neighbors", ctx)

    def test_get_node_l2_never_leaks_file_hashes(self) -> None:
        # Inject file_hashes metadata into a node and confirm neither InMemoryKNNGraph nor real format_node_l2 leaks it
        key = self.graph._resolve_key("CLI Stdio Bridge & Zero-LLM Scanner")
        self.assertIsNotNone(key)
        assert key is not None
        node = self.graph.nodes[key]
        node["metadata"]["file_hashes"] = {"cli/knn_cli/bridge.py": "deadbeef12345678"}
        node["metadata"]["last_synced_at"] = "2026-12-02T04:00:00Z"

        inmem_md = self.graph.get_node_details(name=node["name"])
        real_md = mcp_server.format_node_l2(node, [])
        self.assertNotIn("deadbeef12345678", inmem_md)
        self.assertNotIn("file_hashes", inmem_md)
        self.assertNotIn("deadbeef12345678", real_md)
        self.assertNotIn("file_hashes", real_md)
        self.assertIn("Synced: `2026-12-02`", inmem_md)
        self.assertIn("Synced: `2026-12-02`", real_md)

    def test_sync_project_delta_and_digest_drift_match_real_server_wire_format(self) -> None:
        sync_md = self.graph.sync_project_delta(
            commit_sha="c1deadbeef",
            summary="Update bridge hash and create handoff note",
            file_hashes={"cli/knn_cli/bridge.py": "aaaa1111bbbb2222"},
            nodes=[
                {
                    "name": "Handoff INC-209",
                    "brief": "Keep port 8000 alias until 2026-07-01",
                    "categories": ["Task & Handoff"],
                }
            ],
        )
        self.assertIn("# Project Delta Synced (`auto_applied`)", sync_md)
        self.assertIn("- Commit: `c1deadbeef` | Updated: 0 | Created: 1 | Edges: 0 | Revisions: 1", sync_md)

        # Passing a mismatched current_file_hashes reports Stale nodes in digest (parity with server.py)
        digest_drift = self.graph.get_project_digest(
            current_commit_sha="c2other",
            current_file_hashes={"cli/knn_cli/bridge.py": "ffff9999eeee8888"},
        )
        self.assertIn("Drift warning: graph commit `c1deadbeef` != current `c2other`.", digest_drift)
        self.assertIn("Stale nodes (", digest_drift)
        self.assertIn("CLI Stdio Bridge", digest_drift)

    def test_analyze_change_impact_includes_symbols_and_directions(self) -> None:
        md = self.graph.analyze_change_impact(
            files=["backend/src/knn/infrastructure/cache/redis_cache.py"],
            depth=1,
            token_budget=3000,
        )
        self.assertIn("# Change Impact Analysis (depth=1, direction=both)", md)
        self.assertIn("## Seed Nodes", md)
        self.assertIn("Redis Cache & Repo Invalidation", md)
        self.assertIn("invalidate_repo", md)
        self.assertIn("## Impacted Edges", md)

    def test_symmetric_system_prompts_across_all_arms(self) -> None:
        for arm in ("R", "M", "S", "O", "K"):
            adapter = build_arm_adapter(
                arm,
                target_repo=REPO_ROOT,
                fixture_dir=KNN_SELF_FIXTURE,
                knn_profile="compact",
            )
            try:
                prompt = adapter.system_prompt
                self.assertIn("5. If your provided knowledge source", prompt)
                self.assertNotIn(f"Arm {arm}", prompt)
                self.assertNotIn("CALL FIRST", prompt)
                self.assertNotIn("Trust verified graph anchors", prompt)
                for tool in adapter.tools:
                    desc = tool["function"]["description"]
                    self.assertNotIn("CALL FIRST", desc)
            finally:
                adapter.cleanup()

    def test_arm_k_live_endpoint_and_headers_carry_profile(self) -> None:
        # Instantiate with an unreachable localhost port (tools/list gracefully falls back; endpoint & headers verifiable)
        adapter = ArmKAdapter(
            target_repo=REPO_ROOT,
            fixture_dir=KNN_SELF_FIXTURE,
            knn_profile="compact",
            knn_url="http://127.0.0.1:19999",
            knn_token="test-token-redacted",
        )
        try:
            self.assertEqual(adapter._build_mcp_endpoint(), "http://127.0.0.1:19999/mcp?profile=compact")
            headers = adapter._mcp_headers()
            self.assertEqual(headers["X-KNN-MCP-Profile"], "compact")
            self.assertEqual(headers["Authorization"], "Bearer test-token-redacted")
        finally:
            adapter.cleanup()

    def test_repo_toolbox_blocks_benchmark_leakage(self) -> None:
        box = RepoToolBox(REPO_ROOT)

        # list_dir omits benchmarks/token_eval and eval unit tests
        bench_dir = box.list_dir(path="benchmarks")
        self.assertNotIn("token_eval", bench_dir)
        self.assertEqual(box.list_dir(path="benchmarks/token_eval"), BENCHMARK_ACCESS_DENIED_MSG)

        unit_tests_dir = box.list_dir(path="backend/tests/unit")
        self.assertNotIn("test_token_eval_scoring.py", unit_tests_dir)
        self.assertNotIn("test_knn_inmemory_parity.py", unit_tests_dir)

        # grep produces 0 matches for benchmark-only leak terms (T5b INC-209 & T6 vector_store.py)
        grep_inc = box.grep(pattern="INC-209")
        self.assertTrue(grep_inc.startswith("No matches"), f"Leaked INC-209 in repo_grep: {grep_inc}")
        grep_vec = box.grep(pattern="vector_store.py")
        self.assertTrue(grep_vec.startswith("No matches"), f"Leaked vector_store.py in repo_grep: {grep_vec}")
        self.assertEqual(
            box.grep(pattern="INC-209", path="benchmarks/token_eval"),
            BENCHMARK_ACCESS_DENIED_MSG,
        )

        # read_file denies direct access to fixtures and benchmark eval test files
        self.assertEqual(
            box.read_file(path="benchmarks/token_eval/fixtures/knn_self_v1/tasks.json"),
            BENCHMARK_ACCESS_DENIED_MSG,
        )
        self.assertEqual(
            box.read_file(path="backend/tests/unit/test_token_eval_scoring.py"),
            BENCHMARK_ACCESS_DENIED_MSG,
        )
        self.assertEqual(
            box.read_file(path="backend/tests/unit/test_knn_inmemory_parity.py"),
            BENCHMARK_ACCESS_DENIED_MSG,
        )

        # Normal source files remain readable
        bridge_head = box.read_file(path="cli/knn_cli/bridge.py", start_line=1, end_line=30)
        self.assertIn("DEFAULT_MCP_URL", bridge_head)

    def test_sync_project_delta_accepts_title_and_section_title(self) -> None:
        self.graph.sync_project_delta(
            commit_sha="c1sec",
            summary="Verify title and section_title support",
            sections=[
                {"node": "CLI Stdio Bridge & Zero-LLM Scanner", "title": "Rollout Note", "content": "Cutover A"},
                {
                    "node": "CLI Stdio Bridge & Zero-LLM Scanner",
                    "section_title": "Handoff Ticket",
                    "content": "Cutover B",
                },
            ],
        )
        details = self.graph.get_node_details(name="CLI Stdio Bridge & Zero-LLM Scanner", token_budget=4000)
        self.assertIn("## Rollout Note", details)
        self.assertIn("Cutover A", details)
        self.assertIn("## Handoff Ticket", details)
        self.assertIn("Cutover B", details)

    def test_knn_self_v1_dry_run_and_phep_b_zero_disk_edits(self) -> None:
        from benchmarks.token_eval.runner.harness import run_benchmark
        from benchmarks.token_eval.runner.setup_cost import build_compact_scan_summary, measure_setup_costs

        # Snapshot mtimes of T5a/T5b overlaid target files to prove zero disk mutations
        watched = [
            REPO_ROOT / "backend" / "src" / "knn" / "interfaces" / "mcp" / "server.py",
            REPO_ROOT / "backend" / "src" / "knn" / "modules" / "ai" / "service.py",
            REPO_ROOT / "cli" / "knn_cli" / "bridge.py",
        ]
        before = {p: p.read_bytes() for p in watched}

        with tempfile.TemporaryDirectory(prefix="knn_eval_test_") as tmp:
            tmp_dir = Path(tmp)
            init_path = tmp_dir / "init_overhead.json"
            setup_res = measure_setup_costs(
                target_repo=REPO_ROOT,
                arms=["R", "M", "S", "O", "K"],
                dry_run=True,
                output_path=init_path,
            )
            self.assertEqual(setup_res["model"], DEFAULT_MODEL)
            self.assertEqual(setup_res["arms"]["K"]["scan_llm_tokens"], 0)
            self.assertGreater(setup_res["arms"]["K"]["scan_nodes"], 10)
            self.assertGreater(setup_res["arms"]["K"]["scan_edges"], 20)
            self.assertLessEqual(setup_res["arms"]["K"]["scan_summary_tokens"], 1500)
            self.assertLessEqual(setup_res["arms"]["K"]["stage2_prompt_tokens"], 2000)

            # Verify compact summary builder enforces <= 1500 tokens even on large synthetic scans
            huge_bp = {
                "project_name": "HugeRepo",
                "tech_stack": ["Python", "TypeScript", "SQL"],
                "nodes": [
                    {
                        "ref": f"m_{i}",
                        "name": f"Module {i:03d} Component",
                        "categories": ["Module" if i % 2 == 0 else "Data Model"],
                        "metadata": {
                            "files": [f"src/pkg_{i}/file_{j}.py" for j in range(5)],
                            "symbols": [f"sym_{i}_{j}" for j in range(10)],
                        },
                    }
                    for i in range(120)
                ],
                "edges": [{"from": f"m_{i}", "to": f"m_{i+1}", "relation_type": "depends_on"} for i in range(119)],
            }
            compact = build_compact_scan_summary(huge_bp, max_tokens=1500)
            self.assertLessEqual(estimate_tokens(compact), 1500)
            self.assertIn("## Structural Hubs & Edge Summary", compact)
            self.assertIn("## Scanned Nodes by Category", compact)

            run_dir = run_benchmark(
                target_repo=REPO_ROOT,
                fixture="knn_self_v1",
                arms=["R", "M", "S", "O", "K"],
                mode="pilot",
                dry_run=True,
                repeats=1,
                max_turns=16,
                max_tokens=8192,
                long_task_max_tokens=16384,
                knn_profile="compact",
                init_overhead_path=init_path,
                results_dir=tmp_dir,
            )
            summary = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
            self.assertEqual(summary["traces_count"], 70)  # 5 arms x 14 tasks
            self.assertEqual(summary["run_meta"]["model"], DEFAULT_MODEL)
            self.assertEqual(summary["run_meta"]["long_task_max_tokens"], 16384)
            self.assertEqual(summary["run_meta"]["init_overhead_source"], "measured_phep_b")
            self.assertEqual(summary["run_meta"]["knn_backend_mode"], "in_memory_sim")
            self.assertFalse(summary["paired_bootstrap"]["R"]["effective_cost_usd"]["low_cluster_warning"])
            self.assertEqual(summary["paired_bootstrap"]["R"]["effective_cost_usd"]["n_tasks"], 14)
            self.assertIn("impact_analysis", summary["by_category"])
            self.assertIn("sync_handoff", summary["by_category"])
            # T5b handoff_decision should pass for writable K/O and fail for stateless R/M/S in dry-run
            t5b = summary["tasks"]["T5b"]["arms"]
            self.assertEqual(t5b["K"]["pass_rate"], 1.0)
            self.assertEqual(t5b["O"]["pass_rate"], 1.0)
            self.assertEqual(t5b["R"]["pass_rate"], 0.0)
            self.assertTrue((run_dir / "SUMMARY.md").is_file())

        # Verify zero disk edits on all target repo files
        for p, orig_bytes in before.items():
            self.assertEqual(p.read_bytes(), orig_bytes, f"Target repo file mutated on disk: {p}")


if __name__ == "__main__":
    unittest.main()
