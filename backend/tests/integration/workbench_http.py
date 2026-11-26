"""Exercise the local workbench against a running HTTP + PostgreSQL instance."""

import argparse
import json
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen


class WorkbenchTest(unittest.TestCase):
    base_url: str

    def call(self, method, path, body=None, *, status=(200, 201, 204)):
        request = Request(
            f"{self.base_url}{path}",
            method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Accept": "application/json", "Content-Type": "application/json"},
        )
        try:
            response = urlopen(request, timeout=15)
        except HTTPError as error:
            response = error
        with response:
            raw = response.read().decode()
            self.assertIn(response.status, status, f"{method} {path}: {response.status} {raw}")
            self.assertTrue(response.headers.get("X-Request-ID"))
            result = json.loads(raw) if raw else None
            if response.status >= 400:
                self.assertIsInstance(result["error"], str)
                self.assertTrue(result["error"].strip())
            return result

    def test_static_assets_served(self):
        for asset in ("/", "/app.js", "/style.css"):
            with urlopen(f"{self.base_url}{asset}", timeout=10) as response:
                self.assertEqual(response.status, 200)
                self.assertTrue(len(response.read()) > 50)

    def test_sample_repo_is_read_only(self):
        repos = self.call("GET", "/api/repos", status=(200,))
        sample = next((r for r in repos if r["is_sample"]), None)
        self.assertIsNotNone(sample, "Expected seeded Knowledge Orbit sample repository")
        self.assertFalse(sample["editable"])
        self.assertEqual(sample["visibility"], "public")
        self.assertEqual(sample["node_count"], 49)

        self.call(
            "PUT",
            f"/api/repos/{sample['id']}",
            {"version": sample["version"], "name": "Tampered"},
            status=(403,),
        )
        self.call(
            "POST",
            f"/api/repos/{sample['id']}/nodes",
            {"name": "Unauthorized Node"},
            status=(403,),
        )

    def test_full_repo_node_edge_lifecycle_and_quotas(self):
        # Clean up any leftover editable repo from a prior interrupted run.
        for repo in self.call("GET", "/api/repos", status=(200,)):
            if repo["editable"]:
                self.call("DELETE", f"/api/repos/{repo['id']}", {"version": repo["version"]}, status=(200,))

        repo = self.call(
            "POST",
            "/api/repos",
            {"name": "Workbench Test Repo", "description": "Testing CRUD", "visibility": "private"},
            status=(201,),
        )
        rid = repo["id"]
        try:
            # BR-01: regular account limited to 1 repo.
            self.call("POST", "/api/repos", {"name": "Second Repo"}, status=(409,))

            # Repo update and optimistic version conflict check.
            updated_repo = self.call(
                "PUT",
                f"/api/repos/{rid}",
                {"version": repo["version"], "name": "Workbench Test Repo v2", "visibility": "public"},
                status=(200,),
            )
            self.assertEqual(updated_repo["visibility"], "public")
            self.call(
                "PUT",
                f"/api/repos/{rid}",
                {"version": repo["version"], "name": "Stale Update"},
                status=(409,),
            )

            # Create nodes with aliases, sections, multiple categories, manual link.
            py = self.call(
                "POST",
                f"/api/repos/{rid}/nodes",
                {
                    "name": "Python",
                    "aliases": ["Py3", "SharedAlias"],
                    "categories": ["Programming", "Core"],
                    "brief": "Ngôn ngữ lập trình",
                    "description": "Python dùng cho backend và dữ liệu.",
                    "sections": [{"title": "Ghi chú", "content": "Hỗ trợ tốt **FastAPI**."}],
                },
                status=(201,),
            )
            self.assertEqual(py["aliases"], ["Py3", "SharedAlias"])
            self.assertEqual(len(py["sections"]), 1)
            self.assertEqual(set(py["categories"]), {"Programming", "Core"})

            # BR-06: duplicate normalized node name blocked.
            self.call("POST", f"/api/repos/{rid}/nodes", {"name": "  python  "}, status=(409,))

            api_node = self.call(
                "POST",
                f"/api/repos/{rid}/nodes",
                {"name": "API", "aliases": ["SharedAlias"], "categories": ["Architecture"]},
                status=(201,),
            )

            # BR-08..10: auto-link matches exact token "Py3", ignores "API" inside "FastAPI",
            # preserves manual edge, and flags ambiguous "SharedAlias".
            fastapi = self.call(
                "POST",
                f"/api/repos/{rid}/nodes",
                {
                    "name": "FastAPI",
                    "categories": ["Programming"],
                    "description": "FastAPI viết trên Py3 và dùng SharedAlias.",
                    "auto_link": True,
                },
                status=(201,),
            )
            self.assertIn(py["id"], fastapi["neighbors"])
            self.assertNotIn(api_node["id"], fastapi["neighbors"])
            self.assertTrue(any(item["term"] == "sharedalias" for item in fastapi["ambiguous_links"]))

            # Manual edge + BR-07 self-loop check + stale node version check.
            self.call(
                "PUT",
                f"/api/repos/{rid}/nodes/{fastapi['id']}",
                {"version": fastapi["version"], "neighbors": [fastapi["id"]]},
                status=(400,),
            )
            fastapi_v2 = self.call(
                "PUT",
                f"/api/repos/{rid}/nodes/{fastapi['id']}",
                {"version": fastapi["version"], "neighbors": [py["id"], api_node["id"]]},
                status=(200,),
            )
            self.assertEqual(set(fastapi_v2["neighbors"]), {py["id"], api_node["id"]})
            self.call(
                "PUT",
                f"/api/repos/{rid}/nodes/{fastapi['id']}",
                {"version": fastapi["version"], "brief": "stale"},
                status=(409,),
            )

            # BR-11 & BR-13: delete Home Node (Python) with reconnect to API transfers FastAPI—API edge.
            detail_before = self.call("GET", f"/api/repos/{rid}", status=(200,))
            self.assertEqual(detail_before["home_node_id"], py["id"])
            py_latest = next(n for n in detail_before["nodes"] if n["id"] == py["id"])
            deleted = self.call(
                "DELETE",
                f"/api/repos/{rid}/nodes/{py['id']}",
                {"version": py_latest["version"], "reconnect_to": api_node["id"]},
                status=(200,),
            )
            self.assertEqual(deleted["home_node_id"], api_node["id"])
            detail_after = self.call("GET", f"/api/repos/{rid}", status=(200,))
            self.assertEqual(detail_after["home_node_id"], api_node["id"])
            api_after = next(n for n in detail_after["nodes"] if n["id"] == api_node["id"])
            self.assertIn(fastapi["id"], api_after["neighbors"])

            # BR-12: bulk unlink by category removes edges touching Programming.
            unlinked = self.call(
                "POST",
                f"/api/repos/{rid}/unlink",
                {"scope": "category", "category": "Programming"},
                status=(200,),
            )
            self.assertEqual(unlinked["removed_edges"], 1)

            # BR-02 / AC-02: enforce 50-node quota (currently 2 nodes exist -> add 48, 51st fails).
            for idx in range(48):
                self.call("POST", f"/api/repos/{rid}/nodes", {"name": f"Quota Node {idx:02d}"}, status=(201,))
            self.call("POST", f"/api/repos/{rid}/nodes", {"name": "Quota Overflow 51"}, status=(409,))
        finally:
            final_detail = self.call("GET", f"/api/repos/{rid}", status=(200,))
            self.call("DELETE", f"/api/repos/{rid}", {"version": final_detail["version"]}, status=(200,))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base_url", help="Origin of the isolated test instance")
    WorkbenchTest.base_url = parser.parse_args().base_url.rstrip("/")
    unittest.main(argv=[__file__], verbosity=2)
