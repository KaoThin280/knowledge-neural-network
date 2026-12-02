"""End-to-end integration tests for /api/v1 (JWT, OAuth2, OTP, Redis cache, Graph CRUD, Admin)."""

import argparse
import json
import unittest
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import uuid4


class ApiV1Test(unittest.TestCase):
    base_url: str
    admin_email: str
    admin_password: str

    def call(self, method, path, body=None, *, token=None, form=None, status=(200, 201, 204)):
        headers = {"Accept": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if form is not None:
            data = urlencode(form).encode("utf-8")
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        elif body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        else:
            data = None

        req = Request(f"{self.base_url}{path}", method=method, data=data, headers=headers)
        try:
            resp = urlopen(req, timeout=15)
        except HTTPError as err:
            resp = err
        with resp:
            raw = resp.read().decode("utf-8")
            self.assertIn(resp.status, status, f"{method} {path}: {resp.status} {raw}")
            self.assertTrue(resp.headers.get("X-Request-ID"))
            parsed = json.loads(raw) if raw else None
            if resp.status >= 400:
                self.assertIn("code", parsed)
                self.assertIn("error", parsed)
            return parsed

    def test_01_health_and_service_info(self):
        health = self.call("GET", "/api/v1/health", status=(200,))
        self.assertTrue(health["postgres"])
        self.assertTrue(health["redis"])
        root = self.call("GET", "/", status=(200,))
        self.assertEqual(root["service"], "knn-api")
        self.assertEqual(root["mcp"], "/mcp")

    def test_02_guest_community_redis_cache_and_auth_guard(self):
        first = self.call("GET", "/api/v1/community/repositories", status=(200,))
        self.assertTrue(any(r["is_sample"] for r in first["items"]))
        second = self.call("GET", "/api/v1/community/repositories", status=(200,))
        self.assertTrue(second["cache_hit"])

        # Guest cannot create a repository.
        self.call("POST", "/api/v1/repositories", {"name": "Blocked"}, status=(401,))

    def test_03_auth_jwt_oauth2_otp_and_graph_lifecycle(self):
        suffix = uuid4().hex[:8]
        email = f"tester_{suffix}@knn.local"
        username = f"tester_{suffix}"
        password = "StrongPass123!"

        # Register + verify email via dev_otp.
        reg = self.call(
            "POST",
            "/api/v1/auth/register",
            {"email": email, "username": username, "password": password},
            status=(201,),
        )
        self.assertTrue(reg.get("dev_otp"), "Expected dev_otp in local dev mode")
        verified = self.call(
            "POST",
            "/api/v1/auth/verify-email",
            {"email": email, "otp": reg["dev_otp"]},
            status=(200,),
        )
        token = verified["access_token"]
        refresh = verified["refresh_token"]

        # OAuth2 password grant endpoint (/api/v1/auth/token) works with form data.
        oauth_tok = self.call(
            "POST",
            "/api/v1/auth/token",
            form={"username": email, "password": password},
            status=(200,),
        )
        self.assertEqual(oauth_tok["token_type"], "bearer")

        # Refresh token rotates cleanly.
        rotated = self.call("POST", "/api/v1/auth/refresh", {"refresh_token": refresh}, status=(200,))
        token = rotated["access_token"]

        # Google OAuth2 returns 503 guidance when unconfigured, or 200 authorize_url when configured.
        self.call("GET", "/api/v1/auth/oauth/google/login", status=(200, 503))

        # Repo CRUD + BR-01 quota + private isolation.
        repo = self.call(
            "POST",
            "/api/v1/repositories",
            {"name": f"Repo {suffix}", "description": "Private test", "visibility": "private"},
            token=token,
            status=(201,),
        )
        rid = repo["id"]
        repo2 = self.call(
            "POST",
            "/api/v1/repositories",
            {"name": f"Repo 2 {suffix}", "description": "Second personal repo", "visibility": "private"},
            token=token,
            status=(201,),
        )
        rid2 = repo2["id"]
        try:
            self.call("POST", "/api/v1/repositories", {"name": "Repo 3 Blocked"}, token=token, status=(409,))
            self.call("DELETE", f"/api/v1/repositories/{rid2}", {"version": repo2["version"]}, token=token, status=(200,))
            rid2 = None
            # Guest cannot read private repo.
            self.call("GET", f"/api/v1/repositories/{rid}/snapshot", status=(404,))

            # Node CRUD + aliases + sections + auto-link + Redis snapshot cache hit & invalidation.
            py = self.call(
                "POST",
                f"/api/v1/repositories/{rid}/nodes",
                {
                    "name": "Python",
                    "aliases": ["Py3"],
                    "categories": ["Backend", "Core"],
                    "brief": "Language",
                    "description": "Python language",
                    "sections": [{"title": "Notes", "content": "Details"}],
                },
                token=token,
                status=(201,),
            )
            api_node = self.call(
                "POST",
                f"/api/v1/repositories/{rid}/nodes",
                {"name": "API", "categories": ["Arch"]},
                token=token,
                status=(201,),
            )
            fastapi = self.call(
                "POST",
                f"/api/v1/repositories/{rid}/nodes",
                {"name": "FastAPI", "description": "FastAPI uses Py3.", "auto_link": True},
                token=token,
                status=(201,),
            )
            self.assertIn(py["id"], fastapi["neighbors"])
            self.assertNotIn(api_node["id"], fastapi["neighbors"])

            # Snapshot cache MISS -> HIT.
            snap1 = self.call("GET", f"/api/v1/repositories/{rid}/snapshot", token=token, status=(200,))
            self.assertFalse(snap1["cache_hit"])
            snap2 = self.call("GET", f"/api/v1/repositories/{rid}/snapshot", token=token, status=(200,))
            self.assertTrue(snap2["cache_hit"])

            # Delete Home Node (Python) with reconnect to API invalidates cache and reassigns Home Node.
            py_latest = next(n for n in snap2["nodes"] if n["id"] == py["id"])
            deleted = self.call(
                "DELETE",
                f"/api/v1/repositories/{rid}/nodes/{py['id']}",
                {"version": py_latest["version"], "reconnect_to": api_node["id"]},
                token=token,
                status=(200,),
            )
            self.assertEqual(deleted["home_node_id"], api_node["id"])
            snap3 = self.call("GET", f"/api/v1/repositories/{rid}/snapshot", token=token, status=(200,))
            self.assertFalse(snap3["cache_hit"])
        finally:
            cur = self.call("GET", f"/api/v1/repositories/{rid}/snapshot", token=token, status=(200,))
            self.call("DELETE", f"/api/v1/repositories/{rid}", {"version": cur["repository"]["version"]}, token=token, status=(200,))

        # Logout revokes JWT immediately via Redis jti blacklist.
        self.call("POST", "/api/v1/auth/logout", token=token, status=(200,))
        self.call("GET", "/api/v1/users/me", token=token, status=(401,))

        # Forgot & reset password with OTP.
        forgot = self.call("POST", "/api/v1/auth/forgot-password", {"email": email}, status=(200,))
        self.call(
            "POST",
            "/api/v1/auth/reset-password",
            {"email": email, "otp": forgot["dev_otp"], "new_password": "NewStrongPassword123!"},
            status=(200,),
        )
        self.call("POST", "/api/v1/auth/login", {"email": email, "password": "NewStrongPassword123!"}, status=(200,))

    def test_04_admin_endpoints_and_rbac(self):
        admin_login = self.call(
            "POST",
            "/api/v1/auth/login",
            {"email": self.admin_email, "password": self.admin_password},
            status=(200,),
        )
        admin_token = admin_login["access_token"]
        stats = self.call("POST", "/api/v1/admin/statistics/refresh", token=admin_token, status=(200,))
        self.assertIsNotNone(stats["latest"])
        self.assertGreaterEqual(stats["latest"]["node_count"], 49)
        users = self.call("GET", "/api/v1/admin/users", token=admin_token, status=(200,))
        self.assertTrue(any(u["email"] == self.admin_email for u in users))

        # Admin can manage and edit seeded sample repositories (is_sample=true).
        admin_repos = self.call("GET", "/api/v1/repositories", token=admin_token, status=(200,))
        sample = next((r for r in admin_repos if r["is_sample"]), None)
        self.assertIsNotNone(sample, "Expected seeded sample repo in admin repository list")
        self.assertTrue(sample["editable"])
        snap = self.call("GET", f"/api/v1/repositories/{sample['id']}/snapshot", token=admin_token, status=(200,))
        self.assertTrue(snap["repository"]["editable"])

    def _register_and_verify_user(self, prefix: str) -> str:
        suffix = uuid4().hex[:8]
        email = f"{prefix}_{suffix}@knn.local"
        username = f"{prefix}_{suffix}"
        password = "StrongPass123!"
        reg = self.call(
            "POST",
            "/api/v1/auth/register",
            {"email": email, "username": username, "password": password},
            status=(201,),
        )
        self.assertTrue(reg.get("dev_otp"), "Expected dev_otp in local dev mode")
        verified = self.call(
            "POST",
            "/api/v1/auth/verify-email",
            {"email": email, "otp": reg["dev_otp"]},
            status=(200,),
        )
        return verified["access_token"]

    def test_05_clone_repository_and_quota(self):
        token = self._register_and_verify_user("cloner")
        community = self.call("GET", "/api/v1/community/repositories", status=(200,))
        sample = next((r for r in community["items"] if r["is_sample"]), None)
        self.assertIsNotNone(sample, "Expected seeded sample repository in community list")

        cloned = self.call(
            "POST",
            f"/api/v1/repositories/{sample['id']}/clone",
            {},
            token=token,
            status=(201,),
        )
        cloned_id = cloned["id"]
        try:
            self.assertEqual(cloned["node_count"], sample["node_count"])
            self.assertTrue(cloned["editable"])
            self.assertEqual(cloned["visibility"], "private")
            self.assertFalse(cloned["is_sample"])
            self.assertIsNotNone(cloned["home_node_id"])
            self.assertNotEqual(cloned["home_node_id"], sample["home_node_id"])

            snap = self.call("GET", f"/api/v1/repositories/{cloned_id}/snapshot", token=token, status=(200,))
            self.assertEqual(len(snap["nodes"]), sample["node_count"])
            self.assertEqual(snap["home_node_id"], cloned["home_node_id"])
            self.assertTrue(any(n["id"] == cloned["home_node_id"] for n in snap["nodes"]))

            # BR-01 quota allows a 2nd personal repository, then blocks a 3rd.
            second_repo = self.call(
                "POST",
                "/api/v1/repositories",
                {"name": "Second Personal Repo"},
                token=token,
                status=(201,),
            )
            self.call(
                "POST",
                f"/api/v1/repositories/{sample['id']}/clone",
                {"name": "Third Clone Blocked"},
                token=token,
                status=(409,),
            )
            self.call("POST", "/api/v1/repositories", {"name": "Blocked Third Repo"}, token=token, status=(409,))
            self.call(
                "DELETE",
                f"/api/v1/repositories/{second_repo['id']}",
                {"version": second_repo["version"]},
                token=token,
                status=(200,),
            )
        finally:
            cur = self.call("GET", f"/api/v1/repositories/{cloned_id}/snapshot", token=token, status=(200,))
            self.call(
                "DELETE",
                f"/api/v1/repositories/{cloned_id}",
                {"version": cur["repository"]["version"]},
                token=token,
                status=(200,),
            )

    def test_06_inline_references_new_and_wikilinks(self):
        token = self._register_and_verify_user("refs")
        repo = self.call(
            "POST",
            "/api/v1/repositories",
            {"name": f"Inline Refs {uuid4().hex[:6]}", "visibility": "private"},
            token=token,
            status=(201,),
        )
        rid = repo["id"]
        try:
            existing = self.call(
                "POST",
                f"/api/v1/repositories/{rid}/nodes",
                {"name": "Existing Node", "aliases": ["ENode"]},
                token=token,
                status=(201,),
            )

            # Create node with new(...) and [[...]] inline references.
            source = self.call(
                "POST",
                f"/api/v1/repositories/{rid}/nodes",
                {
                    "name": "Root Concept",
                    "description": "Khám phá new(Khái niệm mới) và liên kết tới [[Existing Node]].",
                },
                token=token,
                status=(201,),
            )
            self.assertEqual(
                source["description"],
                "Khám phá [[Khái niệm mới]] và liên kết tới [[Existing Node]].",
            )
            self.assertIn("created_nodes", source)
            self.assertEqual(len(source["created_nodes"]), 1)
            created_target = source["created_nodes"][0]
            self.assertEqual(created_target["name"], "Khái niệm mới")
            self.assertIn(created_target["id"], source["neighbors"])
            self.assertIn(existing["id"], source["neighbors"])

            # Update node with #new(...) and alias [[ENode]] reference.
            updated = self.call(
                "PUT",
                f"/api/v1/repositories/{rid}/nodes/{source['id']}",
                {
                    "version": source["version"],
                    "description": "Mở rộng #new(Khái niệm phụ) cùng [[ENode]].",
                },
                token=token,
                status=(200,),
            )
            self.assertEqual(updated["description"], "Mở rộng [[Khái niệm phụ]] cùng [[ENode]].")
            self.assertIn("created_nodes", updated)
            self.assertEqual(len(updated["created_nodes"]), 1)
            sub_target = updated["created_nodes"][0]
            self.assertEqual(sub_target["name"], "Khái niệm phụ")
            self.assertIn(sub_target["id"], updated["neighbors"])
            self.assertIn(existing["id"], updated["neighbors"])
        finally:
            cur = self.call("GET", f"/api/v1/repositories/{rid}/snapshot", token=token, status=(200,))
            self.call(
                "DELETE",
                f"/api/v1/repositories/{rid}",
                {"version": cur["repository"]["version"]},
                token=token,
                status=(200,),
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base_url", help="Base URL of running KNN API (e.g. http://127.0.0.1:8000)")
    parser.add_argument("--admin-email", default="admin@knn.local")
    parser.add_argument("--admin-password", default="Admin12345!")
    args = parser.parse_args()
    ApiV1Test.base_url = args.base_url.rstrip("/")
    ApiV1Test.admin_email = args.admin_email
    ApiV1Test.admin_password = args.admin_password
    unittest.main(argv=[__file__], verbosity=2)
