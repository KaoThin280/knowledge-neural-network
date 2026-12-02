"""Unit tests for the zero-LLM stdlib CLI scanner (`knn scan`), MCP stdio headers, and bridge shim."""

from __future__ import annotations

import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

REPO_ROOT = Path(__file__).resolve().parents[3]
CLI_DIR = REPO_ROOT / "cli"
SCRIPTS_DIR = REPO_ROOT / "scripts"
for _p in (CLI_DIR, SCRIPTS_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from knn_cli import bridge  # noqa: E402
from knn_cli import main as cli_main  # noqa: E402
import knn_agent_bridge  # noqa: E402


def _node_by_folder(blueprint: dict, folder: str, language: str | None = None) -> dict:
    for node in blueprint["nodes"]:
        name = node["name"]
        if language is not None:
            if name == f"{language} · {folder}":
                return node
        elif name.endswith(f"· {folder}"):
            return node
    raise AssertionError(f"Node for ({language}, {folder}) not found in {[n['name'] for n in blueprint['nodes']]}")


def _edge_tuples(blueprint: dict) -> set[tuple[str, str, str, bool]]:
    ref_to_name = {n["ref"]: n["name"] for n in blueprint["nodes"]}
    return {
        (ref_to_name[e["from"]], ref_to_name[e["to"]], e["relation_type"], bool(e["is_directed"]))
        for e in blueprint["edges"]
    }


class TestCliScannerEdgesAndHashes(unittest.TestCase):
    def test_python_ast_imports_relative_absolute_and_lazy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "backend" / "src" / "app").mkdir(parents=True)
            (root / "backend" / "src" / "app" / "__init__.py").write_text("", encoding="utf-8")
            (root / "backend" / "src" / "app" / "core").mkdir()
            (root / "backend" / "src" / "app" / "core" / "__init__.py").write_text("", encoding="utf-8")
            (root / "backend" / "src" / "app" / "core" / "config.py").write_text(
                "def load_config():\n    return {}\n",
                encoding="utf-8",
            )
            (root / "backend" / "src" / "app" / "api").mkdir()
            (root / "backend" / "src" / "app" / "api" / "__init__.py").write_text("", encoding="utf-8")
            (root / "backend" / "src" / "app" / "api" / "helpers.py").write_text(
                "def helper_fn():\n    return 1\n",
                encoding="utf-8",
            )
            (root / "backend" / "src" / "app" / "api" / "routes.py").write_text(
                "from ..core import config\n"
                "from . import helpers\n"
                "def get_route():\n"
                "    import app.workers.jobs\n"
                "    return config.load_config(), helpers.helper_fn()\n",
                encoding="utf-8",
            )
            (root / "backend" / "src" / "app" / "workers").mkdir()
            (root / "backend" / "src" / "app" / "workers" / "__init__.py").write_text("", encoding="utf-8")
            (root / "backend" / "src" / "app" / "workers" / "jobs.py").write_text(
                "from app.core.config import load_config\n"
                "def run_job():\n    return load_config()\n",
                encoding="utf-8",
            )
            # Syntax-error file should still retain file anchor and file hash.
            (root / "backend" / "src" / "app" / "workers" / "broken.py").write_text(
                "def broken(:\n",
                encoding="utf-8",
            )

            stderr_buf = io.StringIO()
            with patch.object(sys, "stderr", stderr_buf):
                bp = bridge.scan_directory(root)

            edges = _edge_tuples(bp)
            api_name = "Python · backend/src/app/api"
            core_name = "Python · backend/src/app/core"
            workers_name = "Python · backend/src/app/workers"

            self.assertIn((api_name, core_name, "depends_on", True), edges)
            self.assertIn((api_name, workers_name, "depends_on", True), edges)
            self.assertIn((workers_name, core_name, "depends_on", True), edges)
            # Same-folder import (`from . import helpers`) must not create a self-loop.
            self.assertNotIn((api_name, api_name, "depends_on", True), edges)

            # Broken python file still anchored + hashed.
            workers_node = _node_by_folder(bp, "backend/src/app/workers", "Python")
            self.assertIn("backend/src/app/workers/broken.py", workers_node["metadata"]["files"])
            self.assertIn("backend/src/app/workers/broken.py", workers_node["metadata"]["file_hashes"])
            self.assertIn("broken.py", stderr_buf.getvalue())

    def test_js_ts_imports_comments_aliases_and_esm_remap(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tsconfig.json").write_text(
                """{
                  // JSONC comment allowed
                  "compilerOptions": {
                    "baseUrl": ".",
                    "paths": {
                      "@/*": ["src/*"],
                    }
                  }
                }""",
                encoding="utf-8",
            )
            (root / "src" / "utils").mkdir(parents=True)
            (root / "src" / "utils" / "format.ts").write_text(
                "export function fmt(x: string) { return x; }\n",
                encoding="utf-8",
            )
            (root / "src" / "shared").mkdir(parents=True)
            (root / "src" / "shared" / "index.ts").write_text(
                "export const VERSION = '1.0';\n",
                encoding="utf-8",
            )
            (root / "src" / "legacy").mkdir(parents=True)
            (root / "src" / "legacy" / "helper.js").write_text(
                "function oldHelp() { return 1; }\n",
                encoding="utf-8",
            )
            (root / "src" / "pages").mkdir(parents=True)
            (root / "src" / "pages" / "home.ts").write_text(
                "// import { ghost } from '../ghost/nope';\n"
                "/* import '../ghost/block'; */\n"
                "import React from 'react';\n"
                "import { fmt } from '../utils/format.js';\n"
                "export { VERSION } from '@/shared';\n"
                "const fake = `import '../ghost/multiline\nstill string'`;\n"
                "async function boot() {\n"
                "  const h = require('../legacy/helper');\n"
                "  return fmt(String(h));\n"
                "}\n",
                encoding="utf-8",
            )
            (root / "src" / "ghost").mkdir(parents=True)
            (root / "src" / "ghost" / "nope.ts").write_text("export const ghost = 1;\n", encoding="utf-8")

            bp = bridge.scan_directory(root)
            edges = _edge_tuples(bp)

            pages = "TypeScript · src/pages"
            utils = "TypeScript · src/utils"
            shared = "TypeScript · src/shared"
            legacy = "JavaScript · src/legacy"
            ghost = "TypeScript · src/ghost"

            self.assertIn((pages, utils, "depends_on", True), edges)
            self.assertIn((pages, shared, "depends_on", True), edges)
            self.assertIn((pages, legacy, "depends_on", True), edges)
            # Commented / multiline template string imports must NOT generate edges.
            self.assertNotIn((pages, ghost, "depends_on", True), edges)

    def test_sql_fk_view_and_cross_language_dml_edges(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "db" / "core").mkdir(parents=True)
            (root / "db" / "core" / "001_orders.sql").write_text(
                "CREATE TABLE public.orders (id uuid PRIMARY KEY, total int);\n"
                "CREATE TABLE public.customers (id uuid PRIMARY KEY);\n",
                encoding="utf-8",
            )
            (root / "db" / "analytics").mkdir(parents=True)
            (root / "db" / "analytics" / "002_views.sql").write_text(
                "CREATE TABLE order_events (id uuid PRIMARY KEY, order_id uuid REFERENCES orders(id));\n"
                "CREATE VIEW customer_totals AS SELECT c.id FROM customers c JOIN orders o ON o.id = c.id;\n",
                encoding="utf-8",
            )
            (root / "services" / "orders").mkdir(parents=True)
            (root / "services" / "orders" / "repo.py").write_text(
                "def list_orders(conn):\n"
                '    return conn.execute("SELECT id FROM orders WHERE total > 0").fetchall()\n'
                "def save_order(conn):\n"
                '    conn.execute("INSERT INTO orders (id, total) VALUES (%s, %s)")\n'
                '    conn.execute("UPDATE orders SET total = 10")\n',
                encoding="utf-8",
            )
            (root / "services" / "docs_only").mkdir(parents=True)
            (root / "services" / "docs_only" / "notes.py").write_text(
                'MSG = "Please select from options and update settings"\n',
                encoding="utf-8",
            )

            bp = bridge.scan_directory(root)
            edges = _edge_tuples(bp)

            sql_core = "SQL · db/core"
            sql_analytics = "SQL · db/analytics"
            py_orders = "Python · services/orders"
            py_notes = "Python · services/docs_only"

            self.assertIn((sql_analytics, sql_core, "depends_on", True), edges)
            self.assertIn((sql_analytics, sql_core, "reads_from", True), edges)
            self.assertIn((py_orders, sql_core, "reads_from", True), edges)
            self.assertIn((py_orders, sql_core, "writes_to", True), edges)
            # Non-SQL prose must not create spurious edges.
            self.assertFalse(any(src == py_notes for src, _dst, _rel, _dir in edges))

    def test_crlf_normalized_file_hashes_and_git_commit_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp1, tempfile.TemporaryDirectory() as tmp2:
            r1 = Path(tmp1)
            r2 = Path(tmp2)
            (r1 / "mod.py").write_bytes(b"def hello():\r\n    return 42\r\n")
            (r2 / "mod.py").write_bytes(b"def hello():\n    return 42\n")

            bp1 = bridge.scan_directory(r1)
            bp2 = bridge.scan_directory(r2)

            h1 = bp1["nodes"][0]["metadata"]["file_hashes"]["mod.py"]
            h2 = bp2["nodes"][0]["metadata"]["file_hashes"]["mod.py"]
            self.assertEqual(h1, h2)
            self.assertRegex(h1, re.compile(r"^[0-9a-f]{16}$"))
            # Non-git directory omits last_synced_commit and commit_sha.
            self.assertNotIn("last_synced_commit", bp1)
            self.assertNotIn("commit_sha", bp1["nodes"][0]["metadata"])

            # Pure-Python .git/HEAD fallback when git subprocess fails.
            fake_sha = "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678"
            (r1 / ".git" / "refs" / "heads").mkdir(parents=True)
            (r1 / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
            (r1 / ".git" / "refs" / "heads" / "main").write_text(fake_sha + "\n", encoding="utf-8")

            with patch.object(subprocess, "run", side_effect=OSError("git not installed")):
                bp_git = bridge.scan_directory(r1)

            self.assertEqual(bp_git["last_synced_commit"], fake_sha)
            self.assertEqual(bp_git["nodes"][0]["metadata"]["commit_sha"], fake_sha)

    def test_cli_scan_flags_compact_no_edges_no_hashes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a").mkdir()
            (root / "b").mkdir()
            (root / "a" / "x.py").write_text("import b.y\n", encoding="utf-8")
            (root / "b" / "y.py").write_text("def y():\n    return 1\n", encoding="utf-8")

            out_buf = io.BytesIO()
            fake_stdout = MagicMock()
            fake_stdout.buffer = out_buf

            with patch.object(sys, "stdout", fake_stdout):
                rc = cli_main.main(["scan", "--dir", str(root), "--compact", "--no-edges", "--no-hashes"])

            self.assertEqual(rc, 0)
            raw = out_buf.getvalue().decode("utf-8")
            # Compact JSON is a single line with trailing newline.
            self.assertEqual(len(raw.splitlines()), 1)
            bp = json.loads(raw)
            self.assertEqual(bp["edges"], [])
            for node in bp["nodes"]:
                self.assertNotIn("file_hashes", node["metadata"])

    def test_mcp_profile_and_structured_headers(self) -> None:
        h_default = bridge.build_mcp_headers("tok-123")
        self.assertEqual(h_default["Authorization"], "Bearer tok-123")
        self.assertNotIn("X-KNN-MCP-Profile", h_default)
        self.assertNotIn("X-KNN-MCP-Structured", h_default)

        h_compact = bridge.build_mcp_headers("tok-123", profile="compact", include_structured=False)
        self.assertEqual(h_compact["X-KNN-MCP-Profile"], "compact")
        self.assertEqual(h_compact["X-KNN-MCP-Structured"], "false")

        h_full = bridge.build_mcp_headers("", profile="full", include_structured=True)
        self.assertNotIn("Authorization", h_full)
        self.assertEqual(h_full["X-KNN-MCP-Profile"], "full")
        self.assertEqual(h_full["X-KNN-MCP-Structured"], "true")

        with self.assertRaises(ValueError):
            bridge.build_mcp_headers("", profile="invalid")

        # Verify `knn mcp --profile full --structured` forwards headers via run_mcp_stdio.
        with patch.object(cli_main, "run_mcp_stdio", return_value=0) as mock_run:
            rc = cli_main.main(["mcp", "--url", "http://127.0.0.1:8000/mcp", "--profile", "full", "--structured"])
            self.assertEqual(rc, 0)
            mock_run.assert_called_once_with(
                url="http://127.0.0.1:8000/mcp",
                token=None,
                timeout=None,
                profile="full",
                include_structured=True,
            )

        with patch.object(cli_main, "run_mcp_stdio", return_value=0) as mock_run:
            rc = cli_main.main(["mcp", "--profile", "compact", "--no-structured"])
            self.assertEqual(rc, 0)
            mock_run.assert_called_once_with(
                url=None,
                token=None,
                timeout=None,
                profile="compact",
                include_structured=False,
            )

        # Verify env var fallback in run_mcp_stdio.
        fake_stdin = MagicMock()
        fake_stdin.buffer = io.BytesIO(b"")
        with (
            patch.dict(
                os.environ,
                {"KNN_MCP_TOKEN": "", "KNN_MCP_PROFILE": "compact", "KNN_MCP_STRUCTURED": "false"},
                clear=False,
            ),
            patch.object(sys, "stdin", fake_stdin),
            patch.object(bridge, "build_mcp_headers", wraps=bridge.build_mcp_headers) as spy_headers,
        ):
            rc = bridge.run_mcp_stdio(url="http://127.0.0.1:8000/mcp")
            self.assertEqual(rc, 0)
            spy_headers.assert_called_once_with("", profile="compact", include_structured=False)

    def test_legacy_script_shim_delegates_to_cli_bridge(self) -> None:
        self.assertIs(knn_agent_bridge.scan_directory, bridge.scan_directory)
        self.assertIs(knn_agent_bridge.run_mcp_stdio, bridge.run_mcp_stdio)
        self.assertTrue(callable(knn_agent_bridge.stdio))


if __name__ == "__main__":
    unittest.main()
