"""Comprehensive end-to-end integration tests for all KNN backend modules."""

from __future__ import annotations

import argparse
from contextlib import nullcontext
from datetime import datetime, timezone
from decimal import Decimal
import inspect
import json
import os
from pathlib import Path
import subprocess
import sys
import types
import unittest
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import uuid4

REPO_ROOT = Path(__file__).resolve().parents[3]
BACKEND_SRC = REPO_ROOT / "backend" / "src"
if str(BACKEND_SRC) not in sys.path:
    sys.path.insert(0, str(BACKEND_SRC))


def _load_ai_service_for_unit_tests():
    """Import knn.modules.ai.service, providing lightweight stubs if host Python lacks container deps."""
    try:
        import psycopg  # noqa: F401
    except ImportError:
        pg_mod = types.ModuleType("psycopg")
        pg_err = types.ModuleType("psycopg.errors")

        class UniqueViolation(Exception):
            pass

        pg_err.UniqueViolation = UniqueViolation
        pg_mod.errors = pg_err
        sys.modules["psycopg"] = pg_mod
        sys.modules["psycopg.errors"] = pg_err

    try:
        import redis  # noqa: F401
    except ImportError:
        redis_mod = types.ModuleType("redis")

        class _StubRedis:
            @classmethod
            def from_url(cls, *_args, **_kwargs):
                return cls()

            def ping(self) -> bool:
                return False

            def get(self, *_args, **_kwargs):
                return None

            def setex(self, *_args, **_kwargs):
                return None

            def delete(self, *_args, **_kwargs):
                return 0

        redis_mod.Redis = _StubRedis
        sys.modules["redis"] = redis_mod

    try:
        import httpx  # noqa: F401
    except ImportError:
        httpx_mod = types.ModuleType("httpx")

        class _StubClient:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

        httpx_mod.Client = _StubClient
        sys.modules["httpx"] = httpx_mod

    from knn.core.errors import AppError
    from knn.modules.ai import service as ai_service

    return ai_service, AppError


class _FakeCursor:
    def __init__(self, rows: list[dict] | None = None, one: dict | None = None):
        self._rows = list(rows or [])
        self._one = one if one is not None else (self._rows[0] if self._rows else None)

    def fetchall(self) -> list[dict]:
        return list(self._rows)

    def fetchone(self) -> dict | None:
        return self._one


class _FakeAiConn:
    """In-memory connection test double matching the SQL queries of knn.modules.ai.service."""

    def __init__(self, *, repo_row: dict, nodes: list[dict], sections: dict[str, list[dict]], edges: list[dict]):
        self.repo_row = dict(repo_row)
        self.nodes = [dict(n) for n in nodes]
        self.sections = {k: [dict(s) for s in v] for k, v in sections.items()}
        self.edges = [dict(e) for e in edges]
        self.used_today: dict[str, int] = {}
        self.proposals: list[dict] = []
        self.audits: list[tuple] = []

    def transaction(self):
        return nullcontext()

    def execute(self, sql: str, params: tuple = ()) -> _FakeCursor:
        norm_sql = " ".join(sql.split())
        if "FROM repositories r" in norm_sql:
            rid = str(params[0])
            return _FakeCursor(one=dict(self.repo_row) if rid == self.repo_row["id"] else None)
        if "SELECT id::text, name, version FROM nodes" in norm_sql:
            rid, nid = str(params[0]), str(params[1])
            found = next((n for n in self.nodes if rid == self.repo_row["id"] and n["id"] == nid), None)
            return _FakeCursor(
                one={"id": found["id"], "name": found["name"], "version": found["version"]} if found else None
            )
        if "FROM nodes n WHERE n.repository_id = %s" in norm_sql:
            rid = str(params[0])
            return _FakeCursor(rows=self.nodes if rid == self.repo_row["id"] else [])
        if "FROM node_sections WHERE node_id = %s" in norm_sql:
            nid = str(params[0])
            return _FakeCursor(rows=self.sections.get(nid, []))
        if "FROM edges e JOIN nodes n" in norm_sql:
            return _FakeCursor(rows=self.edges)
        if "INSERT INTO change_proposals" in norm_sql:
            now = datetime.now(timezone.utc)
            prop = {
                "id": str(uuid4()),
                "repository_id": str(params[0]),
                "actor_id": str(params[1]),
                "authorization_id": params[2],
                "status": "draft",
                "payload": json.loads(params[3]),
                "base_versions": json.loads(params[4]),
                "approved_by": None,
                "approved_at": None,
                "expires_at": params[5],
                "applied_at": None,
                "created_at": now,
                "updated_at": now,
            }
            self.proposals.append(prop)
            return _FakeCursor(one=prop)
        if "INSERT INTO audit_logs" in norm_sql:
            self.audits.append(params)
            return _FakeCursor()
        if "SELECT id FROM users WHERE id = %s FOR UPDATE" in norm_sql:
            return _FakeCursor(one={"id": str(params[0])})
        if "FROM ai_daily_usage WHERE user_id = %s AND usage_date = %s AND model_key = %s" in norm_sql:
            mkey = str(params[2])
            if mkey in self.used_today:
                return _FakeCursor(one={"question_count": self.used_today[mkey]})
            return _FakeCursor(one=None)
        raise AssertionError(f"Unexpected SQL in _FakeAiConn: {norm_sql}")


class FullBackendTest(unittest.TestCase):
    base_url: str
    admin_email: str
    admin_password: str

    def call(
        self,
        method: str,
        path: str,
        body=None,
        *,
        token: str | None = None,
        raw_body: bytes | None = None,
        content_type: str | None = None,
        form: dict | None = None,
        status=(200, 201, 204),
        timeout: float = 30.0,
    ):
        headers = {"Accept": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if raw_body is not None:
            data = raw_body
            headers["Content-Type"] = content_type or "text/plain; charset=utf-8"
        elif form is not None:
            data = urlencode(form).encode("utf-8")
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        elif body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = content_type or "application/json"
        else:
            data = None

        req = Request(f"{self.base_url}{path}", method=method, data=data, headers=headers)
        try:
            resp = urlopen(req, timeout=timeout)
        except HTTPError as err:
            resp = err
        with resp:
            raw = resp.read().decode("utf-8")
            self.assertIn(resp.status, status, f"{method} {path}: {resp.status} {raw}")
            self.assertTrue(resp.headers.get("X-Request-ID"))
            parsed = json.loads(raw) if raw else None
            if resp.status >= 400 and isinstance(parsed, dict):
                self.assertIn("code", parsed)
                self.assertIn("error", parsed)
            return parsed

    def _register_user(self, prefix: str) -> tuple[str, str, str, dict]:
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
        return verified["access_token"], email, password, verified["user"]

    def _login_admin(self) -> str:
        res = self.call(
            "POST",
            "/api/v1/auth/login",
            {"email": self.admin_email, "password": self.admin_password},
            status=(200,),
        )
        return res["access_token"]

    def _cleanup_repo(self, rid: str, token: str) -> None:
        try:
            snap = self.call("GET", f"/api/v1/repositories/{rid}/snapshot", token=token, status=(200,))
            self.call(
                "DELETE",
                f"/api/v1/repositories/{rid}",
                {"version": snap["repository"]["version"]},
                token=token,
                status=(200,),
            )
        except AssertionError:
            pass

    def test_01_change_password_otp_flow(self):
        token1, email, old_password, _user = self._register_user("chgpw")
        session2 = self.call(
            "POST",
            "/api/v1/auth/login",
            {"email": email, "password": old_password},
            status=(200,),
        )
        token2 = session2["access_token"]

        otp_resp = self.call("POST", "/api/v1/auth/change-password/request-otp", token=token1, status=(200,))
        self.assertTrue(otp_resp.get("dev_otp"))
        otp = otp_resp["dev_otp"]

        # Wrong current password is rejected without consuming OTP.
        self.call(
            "POST",
            "/api/v1/auth/change-password",
            {"current_password": "WrongPassword1!", "otp": otp, "new_password": "UpdatedPass456!"},
            token=token1,
            status=(400,),
        )

        # Valid change-password succeeds, keeps current session active, revokes other sessions.
        new_password = "UpdatedPass456!"
        self.call(
            "POST",
            "/api/v1/auth/change-password",
            {"current_password": old_password, "otp": otp, "new_password": new_password},
            token=token1,
            status=(200,),
        )
        self.call("GET", "/api/v1/users/me", token=token1, status=(200,))
        self.call("GET", "/api/v1/users/me", token=token2, status=(401,))

        # Old password fails, new password succeeds.
        self.call("POST", "/api/v1/auth/login", {"email": email, "password": old_password}, status=(401,))
        self.call("POST", "/api/v1/auth/login", {"email": email, "password": new_password}, status=(200,))

    def test_02_categories_search_neighbors_and_delete_by_category(self):
        token, _email, _pw, _user = self._register_user("catgraph")
        repo = self.call(
            "POST",
            "/api/v1/repositories",
            {"name": f"Graph Extras {uuid4().hex[:6]}", "visibility": "private"},
            token=token,
            status=(201,),
        )
        rid = repo["id"]
        try:
            # Categories CRUD
            cat = self.call(
                "POST",
                f"/api/v1/repositories/{rid}/categories",
                {"name": "Backend", "color": "#22c55e"},
                token=token,
                status=(201,),
            )
            self.assertEqual(cat["name"], "Backend")
            self.assertEqual(cat["color"], "#22c55e")

            cats = self.call("GET", f"/api/v1/repositories/{rid}/categories", token=token, status=(200,))
            self.assertTrue(any(c["id"] == cat["id"] for c in cats))

            cat_updated = self.call(
                "PATCH",
                f"/api/v1/repositories/{rid}/categories/{cat['id']}",
                {"name": "Platform", "color": "#3b82f6"},
                token=token,
                status=(200,),
            )
            self.assertEqual(cat_updated["name"], "Platform")
            self.assertEqual(cat_updated["color"], "#3b82f6")

            # Create 3 nodes: Alpha <-> Beta <-> Gamma
            alpha = self.call(
                "POST",
                f"/api/v1/repositories/{rid}/nodes",
                {"name": "Alpha Node", "aliases": ["ANode"], "categories": ["TempBatch", "Platform"], "brief": "First"},
                token=token,
                status=(201,),
            )
            beta = self.call(
                "POST",
                f"/api/v1/repositories/{rid}/nodes",
                {"name": "Beta Node", "categories": ["TempBatch"], "neighbors": [alpha["id"]]},
                token=token,
                status=(201,),
            )
            gamma = self.call(
                "POST",
                f"/api/v1/repositories/{rid}/nodes",
                {"name": "Gamma Node", "categories": ["Platform"], "neighbors": [beta["id"]]},
                token=token,
                status=(201,),
            )

            # Search nodes (by name and by alias)
            found_name = self.call(
                "GET", f"/api/v1/repositories/{rid}/nodes/search?q=Alpha", token=token, status=(200,)
            )
            self.assertTrue(any(n["id"] == alpha["id"] for n in found_name))
            found_alias = self.call(
                "GET", f"/api/v1/repositories/{rid}/nodes/search?q=ANode", token=token, status=(200,)
            )
            self.assertTrue(any(n["id"] == alpha["id"] for n in found_alias))

            # Single node get
            single = self.call("GET", f"/api/v1/repositories/{rid}/nodes/{alpha['id']}", token=token, status=(200,))
            self.assertEqual(single["name"], "Alpha Node")

            # Neighbors depth=1 and depth=2
            nb1 = self.call(
                "GET", f"/api/v1/repositories/{rid}/nodes/{alpha['id']}/neighbors?depth=1", token=token, status=(200,)
            )
            nb1_ids = {n["id"] for n in nb1["neighbors"]}
            self.assertEqual(nb1_ids, {beta["id"]})

            nb2 = self.call(
                "GET", f"/api/v1/repositories/{rid}/nodes/{alpha['id']}/neighbors?depth=2", token=token, status=(200,)
            )
            nb2_ids = {n["id"] for n in nb2["neighbors"]}
            self.assertEqual(nb2_ids, {beta["id"], gamma["id"]})

            # Delete nodes by category: dry-run then apply (verifies BR-13 home_node_id reassignment)
            preview = self.call(
                "POST",
                f"/api/v1/repositories/{rid}/nodes/delete-by-category",
                {"category": "TempBatch", "dry_run": True},
                token=token,
                status=(200,),
            )
            self.assertTrue(preview["dry_run"])
            self.assertEqual(preview["node_count"], 2)
            self.assertGreaterEqual(preview["edge_count"], 2)

            applied = self.call(
                "POST",
                f"/api/v1/repositories/{rid}/nodes/delete-by-category",
                {"category": "TempBatch", "dry_run": False},
                token=token,
                status=(200,),
            )
            self.assertFalse(applied["dry_run"])
            self.assertEqual(applied["deleted_nodes"], 2)
            self.assertEqual(applied["home_node_id"], gamma["id"])

            # Delete category preserves Gamma Node
            del_cat = self.call(
                "DELETE", f"/api/v1/repositories/{rid}/categories/{cat['id']}", token=token, status=(200,)
            )
            self.assertTrue(del_cat["deleted"])
            gamma_still = self.call(
                "GET", f"/api/v1/repositories/{rid}/nodes/{gamma['id']}", token=token, status=(200,)
            )
            self.assertEqual(gamma_still["categories"], [])
        finally:
            self._cleanup_repo(rid, token)

    def test_03_community_votes_reviews_reports_and_admin_moderation(self):
        owner_token, _e1, _p1, _u1 = self._register_user("comm_owner")
        voter_token, _e2, _p2, _u2 = self._register_user("comm_voter")
        admin_token = self._login_admin()

        repo_name = f"Community Repo {uuid4().hex[:6]}"
        repo = self.call(
            "POST",
            "/api/v1/repositories",
            {"name": repo_name, "description": "Public for voting", "visibility": "public"},
            token=owner_token,
            status=(201,),
        )
        rid = repo["id"]
        try:
            # Self-vote is blocked (403)
            self.call("PUT", f"/api/v1/repositories/{rid}/vote", {"value": 1}, token=owner_token, status=(403,))

            # Downvote (-1) is rejected in upvote-only mode (400)
            self.call("PUT", f"/api/v1/repositories/{rid}/vote", {"value": -1}, token=voter_token, status=(400,))

            # Voter upvote -> verify community list -> remove
            v1 = self.call("PUT", f"/api/v1/repositories/{rid}/vote", {"value": 1}, token=voter_token, status=(200,))
            self.assertEqual(v1["upvotes"], 1)
            self.assertTrue(v1["upvoted"])
            self.assertEqual(v1["my_vote"], 1)
            self.assertNotIn("downvotes", v1)
            self.assertNotIn("support_ratio", v1)

            # Community list reflects upvotes only
            comm = self.call(
                "GET", f"/api/v1/community/repositories?{urlencode({'q': repo_name})}", status=(200,)
            )
            listed = next((r for r in comm["items"] if r["id"] == rid), None)
            self.assertIsNotNone(listed)
            self.assertEqual(listed["upvotes"], 1)
            self.assertNotIn("downvotes", listed)
            self.assertNotIn("support_ratio", listed)

            v3 = self.call("DELETE", f"/api/v1/repositories/{rid}/vote", token=voter_token, status=(200,))
            self.assertEqual(v3["upvotes"], 0)
            self.assertFalse(v3["upvoted"])
            self.assertIsNone(v3["my_vote"])

            # App reviews (1-5)
            self.call("PUT", "/api/v1/reviews/me", {"rating": 6}, token=voter_token, status=(400,))
            rev = self.call(
                "PUT",
                "/api/v1/reviews/me",
                {"rating": 5, "comment": "Excellent knowledge graph!"},
                token=voter_token,
                status=(200,),
            )
            self.assertEqual(rev["rating"], 5)
            reviews = self.call("GET", "/api/v1/reviews", status=(200,))
            self.assertGreaterEqual(reviews["total"], 1)
            self.assertIsNotNone(reviews["avg_rating"])
            deleted_rev = self.call("DELETE", "/api/v1/reviews/me", token=voter_token, status=(200,))
            self.assertTrue(deleted_rev["deleted"])

            # Reports + Admin moderation with hide_repository
            report = self.call(
                "POST",
                f"/api/v1/repositories/{rid}/reports",
                {"reason": "Contains test spam content"},
                token=voter_token,
                status=(201,),
            )
            self.assertEqual(report["status"], "open")

            open_reports = self.call("GET", "/api/v1/admin/reports?status=open", token=admin_token, status=(200,))
            self.assertTrue(any(r["id"] == report["id"] for r in open_reports))

            resolved = self.call(
                "PATCH",
                f"/api/v1/admin/reports/{report['id']}",
                {"status": "resolved", "hide_repository": True},
                token=admin_token,
                status=(200,),
            )
            self.assertEqual(resolved["status"], "resolved")
            self.assertTrue(resolved["repository_hidden"])

            # Repository is now private -> guest gets 404
            self.call("GET", f"/api/v1/repositories/{rid}/snapshot", status=(404,))
        finally:
            self._cleanup_repo(rid, owner_token)

    def test_04_view_preferences_roundtrip(self):
        token, _email, _pw, _user = self._register_user("prefs")
        repo = self.call(
            "POST",
            "/api/v1/repositories",
            {"name": f"Prefs Repo {uuid4().hex[:6]}", "visibility": "private"},
            token=token,
            status=(201,),
        )
        rid = repo["id"]
        try:
            default_prefs = self.call("GET", f"/api/v1/repositories/{rid}/preferences", token=token, status=(200,))
            self.assertEqual(default_prefs["view_mode"], "3d")

            updated = self.call(
                "PUT",
                f"/api/v1/repositories/{rid}/preferences",
                {
                    "view_mode": "2d",
                    "float_settings": {"enabled": True, "amplitude": 1.25},
                    "layout_json": {"zoom": 1.4, "center": [10, -20]},
                },
                token=token,
                status=(200,),
            )
            self.assertEqual(updated["view_mode"], "2d")
            self.assertEqual(updated["float_settings"]["amplitude"], 1.25)

            fetched = self.call("GET", f"/api/v1/repositories/{rid}/preferences", token=token, status=(200,))
            self.assertEqual(fetched["view_mode"], "2d")
            self.assertEqual(fetched["layout_json"]["zoom"], 1.4)
        finally:
            self._cleanup_repo(rid, token)

    def test_05_export_import_json_and_csv(self):
        t1, _e1, _p1, _u1 = self._register_user("io_exp")
        t2, _e2, _p2, _u2 = self._register_user("io_imp_json")
        t3, _e3, _p3, _u3 = self._register_user("io_imp_csv")
        admin_token = self._login_admin()

        r1 = self.call(
            "POST", "/api/v1/repositories", {"name": f"Export Src {uuid4().hex[:6]}", "visibility": "private"}, token=t1, status=(201,)
        )
        r2 = self.call(
            "POST", "/api/v1/repositories", {"name": f"Import JSON {uuid4().hex[:6]}", "visibility": "private"}, token=t2, status=(201,)
        )
        r3 = self.call(
            "POST", "/api/v1/repositories", {"name": f"Import CSV {uuid4().hex[:6]}", "visibility": "private"}, token=t3, status=(201,)
        )
        rid1, rid2, rid3 = r1["id"], r2["id"], r3["id"]
        try:
            n1 = self.call(
                "POST",
                f"/api/v1/repositories/{rid1}/nodes",
                {
                    "name": "PostgreSQL",
                    "aliases": ["Postgres"],
                    "categories": ["Database"],
                    "brief": "Relational DB",
                    "sections": [{"title": "ACID", "content": "Transactions"}],
                },
                token=t1,
                status=(201,),
            )
            self.call(
                "POST",
                f"/api/v1/repositories/{rid1}/nodes",
                {
                    "name": "Redis",
                    "categories": ["Cache"],
                    "brief": "In-memory store",
                    "neighbors": [n1["id"]],
                },
                token=t1,
                status=(201,),
            )

            exported = self.call("GET", f"/api/v1/repositories/{rid1}/export", token=t1, status=(200,))
            self.assertEqual(exported["schema_version"], "1.0")
            self.assertEqual(len(exported["nodes"]), 2)
            self.assertEqual(len(exported["edges"]), 1)
            raw_export_str = json.dumps(exported).lower()
            for secret_word in ("password_hash", "refresh_token", "access_token"):
                self.assertNotIn(secret_word, raw_export_str)

            # Invalid orphan edge -> dry-run reports invalid, commit rejects (400) with 0 nodes inserted
            bad_payload = json.loads(json.dumps(exported))
            bad_payload["edges"].append({"from": "node_1", "to": "node_missing", "source": "manual"})
            bad_dry = self.call(
                "POST", f"/api/v1/repositories/{rid2}/import?dry_run=true", bad_payload, token=t2, status=(200,)
            )
            self.assertFalse(bad_dry["valid"])
            self.assertTrue(bad_dry["errors"])

            self.call("POST", f"/api/v1/repositories/{rid2}/import", bad_payload, token=t2, status=(400,))
            snap_after_fail = self.call("GET", f"/api/v1/repositories/{rid2}/snapshot", token=t2, status=(200,))
            self.assertEqual(len(snap_after_fail["nodes"]), 0)

            # Valid dry-run + atomic commit
            ok_dry = self.call(
                "POST", f"/api/v1/repositories/{rid2}/import?dry_run=true", exported, token=t2, status=(200,)
            )
            self.assertTrue(ok_dry["valid"])
            self.assertEqual(ok_dry["node_count"], 2)
            self.assertEqual(ok_dry["edge_count"], 1)

            committed = self.call("POST", f"/api/v1/repositories/{rid2}/import", exported, token=t2, status=(200,))
            self.assertEqual(committed["imported_nodes"], 2)
            self.assertEqual(committed["imported_edges"], 1)
            self.assertTrue(committed["job_id"])

            snap_ok = self.call("GET", f"/api/v1/repositories/{rid2}/snapshot", token=t2, status=(200,))
            self.assertEqual(len(snap_ok["nodes"]), 2)
            self.assertEqual(len(snap_ok["edges"]), 1)
            self.assertIsNotNone(snap_ok["home_node_id"])

            # CSV import (dry-run + commit)
            csv_body = (
                "name,other_names,categories,brief,description\n"
                "Docker,Containers,DevOps;Infra,Container runtime,Packages apps\n"
                "Kubernetes,K8s,DevOps,Orchestrator,Manages containers\n"
            ).encode("utf-8")
            csv_dry = self.call(
                "POST",
                f"/api/v1/repositories/{rid3}/import/csv?dry_run=true",
                raw_body=csv_body,
                content_type="text/csv; charset=utf-8",
                token=t3,
                status=(200,),
            )
            self.assertTrue(csv_dry["valid"])
            self.assertEqual(csv_dry["node_count"], 2)

            csv_commit = self.call(
                "POST",
                f"/api/v1/repositories/{rid3}/import/csv",
                raw_body=csv_body,
                content_type="text/csv; charset=utf-8",
                token=t3,
                status=(200,),
            )
            self.assertEqual(csv_commit["imported_nodes"], 2)
            self.assertGreaterEqual(csv_commit["imported_categories"], 2)

            # Admin import jobs observability
            jobs = self.call("GET", "/api/v1/admin/import-jobs?limit=50", token=admin_token, status=(200,))
            job_ids = {j["id"] for j in jobs}
            self.assertIn(committed["job_id"], job_ids)
            self.assertIn(csv_commit["job_id"], job_ids)
        finally:
            self._cleanup_repo(rid1, t1)
            self._cleanup_repo(rid2, t2)
            self._cleanup_repo(rid3, t3)

    def test_06_ai_chat_and_change_proposals_lifecycle(self):
        token, _email, _pw, _user = self._register_user("ai_prop")
        repo = self.call(
            "POST",
            "/api/v1/repositories",
            {"name": f"AI Repo {uuid4().hex[:6]}", "visibility": "private"},
            token=token,
            status=(201,),
        )
        rid = repo["id"]
        try:
            # 1. Model catalog & daily quotas (unauthenticated -> 401; authenticated -> 200)
            self.call("GET", "/api/v1/ai/models", status=(401,))
            models_res = self.call("GET", "/api/v1/ai/models", token=token, status=(200,))
            self.assertEqual(models_res["default_model_key"], "deepseek")
            self.assertEqual(models_res["default_thinking_level"], "none")
            self.assertEqual(
                [lvl["key"] for lvl in models_res["thinking_levels"]],
                ["none", "low", "medium", "high"],
            )
            models_by_key = {m["key"]: m for m in models_res["models"]}
            self.assertEqual(set(models_by_key.keys()), {"deepseek", "gpt6_luna", "haiku_5_5"})
            self.assertEqual(models_by_key["deepseek"]["daily_limit"], 10)
            self.assertEqual(models_by_key["deepseek"]["used_today"], 0)
            self.assertEqual(models_by_key["deepseek"]["remaining_today"], 10)
            self.assertTrue(models_by_key["deepseek"]["is_default"])
            self.assertEqual(models_by_key["gpt6_luna"]["daily_limit"], 3)
            self.assertEqual(models_by_key["haiku_5_5"]["daily_limit"], 3)

            # 2. Chat session CRUD: POST -> PATCH (rename + model/thinking) -> GET -> DELETE
            temp_conv = self.call(
                "POST",
                f"/api/v1/repositories/{rid}/ai/conversations",
                {},
                token=token,
                status=(201,),
            )
            self.assertEqual(temp_conv["title"], "Cuộc hội thoại mới")
            self.assertEqual(temp_conv["model_key"], "deepseek")
            self.assertEqual(temp_conv["thinking_level"], "none")
            self.assertEqual(temp_conv["message_count"], 0)
            self.assertEqual(temp_conv["total_tokens"], 0)
            self.assertEqual(temp_conv["total_cost_credits"], 0.0)

            patched_conv = self.call(
                "PATCH",
                f"/api/v1/ai/conversations/{temp_conv['id']}",
                {"title": "Phiên nháp đổi tên", "model_key": "gpt6_luna", "thinking_level": "medium"},
                token=token,
                status=(200,),
            )
            self.assertEqual(patched_conv["title"], "Phiên nháp đổi tên")
            self.assertEqual(patched_conv["model_key"], "gpt6_luna")
            self.assertEqual(patched_conv["thinking_level"], "medium")

            # Validation rejects unknown model_key or thinking_level
            self.call(
                "PATCH",
                f"/api/v1/ai/conversations/{temp_conv['id']}",
                {"model_key": "invalid_model"},
                token=token,
                status=(400,),
            )
            self.call(
                "PATCH",
                f"/api/v1/ai/conversations/{temp_conv['id']}",
                {"thinking_level": "ultra"},
                token=token,
                status=(400,),
            )

            fetched_temp = self.call("GET", f"/api/v1/ai/conversations/{temp_conv['id']}", token=token, status=(200,))
            self.assertEqual(fetched_temp["title"], "Phiên nháp đổi tên")
            self.assertEqual(fetched_temp["messages"], [])

            deleted_temp = self.call(
                "DELETE", f"/api/v1/ai/conversations/{temp_conv['id']}", token=token, status=(200,)
            )
            self.assertTrue(deleted_temp["deleted"])
            self.assertEqual(deleted_temp["id"], temp_conv["id"])
            self.call("GET", f"/api/v1/ai/conversations/{temp_conv['id']}", token=token, status=(404,))

            # 3. Graph setup: center node + 6 neighbors to verify center + <=5 neighbor context
            nn = self.call(
                "POST",
                f"/api/v1/repositories/{rid}/nodes",
                {"name": "Neural Network", "brief": "Layered computational graph", "categories": ["AI"]},
                token=token,
                status=(201,),
            )
            neighbor_specs = [
                ("Transformer", "Attention architecture"),
                ("Backpropagation", "Reverse-mode gradient calculation"),
                ("CNN", "Convolutional feature extractor"),
                ("RNN", "Sequential recurrent state network"),
                ("Attention", "Weighted context mechanism"),
                ("Gradient Descent", "Iterative loss optimization"),
            ]
            for nb_name, nb_brief in neighbor_specs:
                self.call(
                    "POST",
                    f"/api/v1/repositories/{rid}/nodes",
                    {"name": nb_name, "brief": nb_brief, "neighbors": [nn["id"]]},
                    token=token,
                    status=(201,),
                )

            # Create main session with default placeholder title to verify auto-title on first message
            main_conv = self.call(
                "POST",
                f"/api/v1/repositories/{rid}/ai/conversations",
                {"model_key": "deepseek", "thinking_level": "none"},
                token=token,
                status=(201,),
            )
            cid = main_conv["id"]

            # 4. Single lightweight AI chat query (deepseek + thinking_level="low" + center_node_id)
            chat_res = self.call(
                "POST",
                f"/api/v1/repositories/{rid}/ai/chat",
                {
                    "conversation_id": cid,
                    "message": "Tóm tắt thật ngắn gọn (1-2 câu) về Node Neural Network (giữ cụm từ Neural Network).",
                    "model_key": "deepseek",
                    "thinking_level": "low",
                    "center_node_id": nn["id"],
                },
                token=token,
                status=(200,),
                timeout=65.0,
            )
            self.assertEqual(chat_res["conversation_id"], cid)
            self.assertNotEqual(chat_res["conversation_title"], "Cuộc hội thoại mới")
            self.assertIn("Neural Network", chat_res["conversation_title"])
            self.assertTrue(chat_res["message_id"])
            self.assertTrue(chat_res["reply"].strip())
            self.assertTrue(
                any(
                    term in chat_res["reply"].lower()
                    for term in ("neural network", "neural", "nơ-ron", "no-ron")
                ),
                f"Expected reply to discuss Neural Network, got: {chat_res['reply']!r}",
            )
            self.assertFalse(chat_res["read_only"])
            self.assertEqual(chat_res["model_key"], "deepseek")
            self.assertEqual(chat_res["thinking_level"], "low")
            self.assertIn(chat_res["mode"], ("llm", "grounded_local"))

            # Center node + neighbors populated (center + up to 5 neighbors from center lookup)
            ref_ids = [n["id"] for n in chat_res["referenced_nodes"]]
            self.assertIn(nn["id"], ref_ids)
            self.assertGreaterEqual(len(ref_ids), 6)

            usage = chat_res["usage"]
            for ukey in (
                "prompt_tokens",
                "completion_tokens",
                "reasoning_tokens",
                "total_tokens",
                "cost_credits",
                "llm_calls",
            ):
                self.assertIn(ukey, usage)

            quota = chat_res["quota"]
            self.assertEqual(quota["model_key"], "deepseek")
            self.assertEqual(quota["daily_limit"], 10)

            if chat_res["mode"] == "llm":
                self.assertEqual(chat_res["model_id"], models_by_key["deepseek"]["model_id"])
                self.assertGreater(usage["total_tokens"], 0)
                self.assertGreaterEqual(usage["llm_calls"], 1)
                self.assertGreaterEqual(usage["cost_credits"], 0.0)
                self.assertGreaterEqual(quota["used_today"], 1)
                self.assertEqual(quota["remaining_today"], 10 - quota["used_today"])
                models_after = self.call("GET", "/api/v1/ai/models", token=token, status=(200,))
                ds_after = next(m for m in models_after["models"] if m["key"] == "deepseek")
                self.assertEqual(ds_after["used_today"], quota["used_today"])
            else:
                self.assertEqual(chat_res["model_id"], "grounded_local")
                self.assertEqual(usage["total_tokens"], 0)
                self.assertEqual(len(ref_ids), 6)

            # Verify conversation list & message detail persistence
            convs = self.call("GET", f"/api/v1/repositories/{rid}/ai/conversations", token=token, status=(200,))
            listed_conv = next((c for c in convs if c["id"] == cid), None)
            self.assertIsNotNone(listed_conv)
            self.assertEqual(listed_conv["message_count"], 2)
            self.assertEqual(listed_conv["title"], chat_res["conversation_title"])
            self.assertEqual(listed_conv["model_key"], "deepseek")
            self.assertEqual(listed_conv["thinking_level"], "low")
            self.assertEqual(listed_conv["total_tokens"], usage["total_tokens"])

            conv_detail = self.call("GET", f"/api/v1/ai/conversations/{cid}", token=token, status=(200,))
            self.assertEqual(len(conv_detail["messages"]), 2)
            self.assertEqual(conv_detail["total_tokens"], usage["total_tokens"])
            assistant_msg = conv_detail["messages"][1]
            self.assertEqual(assistant_msg["role"], "assistant")
            self.assertEqual(assistant_msg["model_id"], chat_res["model_id"])
            self.assertEqual(assistant_msg["thinking_level"], "low")
            self.assertEqual(assistant_msg["total_tokens"], usage["total_tokens"])
            self.assertTrue(any(n["id"] == nn["id"] for n in assistant_msg["referenced_nodes"]))
            self.assertIsInstance(assistant_msg["tool_calls"], list)
            self.assertIsInstance(assistant_msg["proposals"], list)

            # Proposal 1: create_node -> approve -> node exists
            p1 = self.call(
                "POST",
                f"/api/v1/repositories/{rid}/proposals",
                {"op": "create_node", "name": "Diffusion Model", "brief": "Generative model"},
                token=token,
                status=(201,),
            )
            self.assertEqual(p1["status"], "draft")
            approved = self.call(
                "POST", f"/api/v1/repositories/{rid}/proposals/{p1['id']}/approve", token=token, status=(200,)
            )
            self.assertEqual(approved["proposal"]["status"], "applied")
            self.assertEqual(approved["result"]["name"], "Diffusion Model")

            # Proposal 2: update_node -> stale version conflict 409
            p2 = self.call(
                "POST",
                f"/api/v1/repositories/{rid}/proposals",
                {"op": "update_node", "node_id": nn["id"], "brief": "Proposal brief update"},
                token=token,
                status=(201,),
            )
            # Concurrent manual edit bumps node version
            nn_latest = self.call("GET", f"/api/v1/repositories/{rid}/nodes/{nn['id']}", token=token, status=(200,))
            self.call(
                "PUT",
                f"/api/v1/repositories/{rid}/nodes/{nn['id']}",
                {"version": nn_latest["version"], "brief": "Manual edit first"},
                token=token,
                status=(200,),
            )
            self.call(
                "POST", f"/api/v1/repositories/{rid}/proposals/{p2['id']}/approve", token=token, status=(409,)
            )

            # Reject stale proposal cleanly
            rejected = self.call(
                "POST", f"/api/v1/repositories/{rid}/proposals/{p2['id']}/reject", token=token, status=(200,)
            )
            self.assertEqual(rejected["status"], "rejected")
        finally:
            self._cleanup_repo(rid, token)

    def test_07_mcp_full_lifecycle_and_audit_logs(self):
        token, _email, _pw, _user = self._register_user("mcp_owner")
        admin_token = self._login_admin()
        repo = self.call(
            "POST",
            "/api/v1/repositories",
            {"name": f"MCP Repo {uuid4().hex[:6]}", "visibility": "private"},
            token=token,
            status=(201,),
        )
        rid = repo["id"]
        try:
            vdb = self.call(
                "POST",
                f"/api/v1/repositories/{rid}/nodes",
                {"name": "Vector Database", "brief": "Stores dense embeddings", "categories": ["Search"]},
                token=token,
                status=(201,),
            )
            self.call(
                "POST",
                f"/api/v1/repositories/{rid}/nodes",
                {"name": "Embeddings", "brief": "Semantic vectors", "neighbors": [vdb["id"]]},
                token=token,
                status=(201,),
            )

            # Create scoped MCP authorization
            auth_resp = self.call(
                "POST",
                "/api/v1/mcp/authorizations",
                {
                    "repository_id": rid,
                    "client_id": "claude-desktop-test",
                    "scopes": ["repository:read", "node:read", "graph:read", "proposal:create"],
                    "expires_days": 7,
                },
                token=token,
                status=(201,),
            )
            auth_id = auth_resp["authorization"]["id"]
            mcp_token = auth_resp["mcp_token"]
            self.assertTrue(auth_resp["authorization"]["active"])

            auths = self.call("GET", "/api/v1/mcp/authorizations", token=token, status=(200,))
            self.assertTrue(any(a["id"] == auth_id for a in auths))

            # 1. initialize
            init_res = self.call(
                "POST",
                "/mcp",
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                token=mcp_token,
                status=(200,),
            )
            self.assertEqual(init_res["result"]["serverInfo"]["name"], "knn-mcp")

            # 2a. Default /mcp profile is compact (6 tools, no requiredScope, omits structuredContent)
            compact_list = self.call(
                "POST",
                "/mcp",
                {"jsonrpc": "2.0", "id": 20, "method": "tools/list", "params": {}},
                token=mcp_token,
                status=(200,),
            )
            compact_tools = compact_list["result"]["tools"]
            self.assertEqual(len(compact_tools), 6)
            self.assertTrue(all("requiredScope" not in t for t in compact_tools))
            compact_search = self.call(
                "POST",
                "/mcp",
                {
                    "jsonrpc": "2.0",
                    "id": 21,
                    "method": "tools/call",
                    "params": {"name": "search_nodes", "arguments": {"query": "Vector"}},
                },
                token=mcp_token,
                status=(200,),
            )
            self.assertNotIn("structuredContent", compact_search["result"])
            self.assertTrue(compact_search["result"]["content"][0]["text"])

            # 2b. tools/list with ?profile=full exposes all 24 tools including legacy aliases
            list_res = self.call(
                "POST",
                "/mcp?profile=full",
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
                token=mcp_token,
                status=(200,),
            )
            tool_names = {t["name"] for t in list_res["result"]["tools"]}
            self.assertTrue({"get_repository", "search_nodes", "get_graph_context", "propose_node"} <= tool_names)

            # 3. tools/call get_repository (?profile=full includes structuredContent)
            repo_res = self.call(
                "POST",
                "/mcp?profile=full",
                {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "get_repository", "arguments": {}}},
                token=mcp_token,
                status=(200,),
            )
            self.assertEqual(repo_res["result"]["structuredContent"]["id"], rid)

            # 4. tools/call search_nodes
            search_res = self.call(
                "POST",
                "/mcp?profile=full",
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {"name": "search_nodes", "arguments": {"query": "Vector"}},
                },
                token=mcp_token,
                status=(200,),
            )
            self.assertGreaterEqual(search_res["result"]["structuredContent"]["total"], 1)

            # 5. tools/call get_graph_context
            ctx_res = self.call(
                "POST",
                "/mcp?profile=full",
                {
                    "jsonrpc": "2.0",
                    "id": 5,
                    "method": "tools/call",
                    "params": {"name": "get_graph_context", "arguments": {"query": "Vector"}},
                },
                token=mcp_token,
                status=(200,),
            )
            self.assertEqual(ctx_res["result"]["structuredContent"]["repository"]["id"], rid)
            self.assertGreaterEqual(len(ctx_res["result"]["structuredContent"]["nodes"]), 1)

            # 6. tools/call propose_node -> draft proposal -> owner approves
            prop_res = self.call(
                "POST",
                "/mcp?profile=full",
                {
                    "jsonrpc": "2.0",
                    "id": 6,
                    "method": "tools/call",
                    "params": {
                        "name": "propose_node",
                        "arguments": {"name": "HNSW Index", "brief": "Hierarchical navigable small world"},
                    },
                },
                token=mcp_token,
                status=(200,),
            )
            proposal = prop_res["result"]["structuredContent"]
            self.assertEqual(proposal["status"], "draft")
            self.assertEqual(proposal["authorization_id"], auth_id)

            approved = self.call(
                "POST",
                f"/api/v1/repositories/{rid}/proposals/{proposal['id']}/approve",
                token=token,
                status=(200,),
            )
            self.assertEqual(approved["proposal"]["status"], "applied")
            self.assertEqual(approved["result"]["name"], "HNSW Index")

            # Verify node exists in graph snapshot
            snap = self.call("GET", f"/api/v1/repositories/{rid}/snapshot", token=token, status=(200,))
            self.assertTrue(any(n["name"] == "HNSW Index" for n in snap["nodes"]))

            # Revoke MCP authorization -> next /mcp call fails 401
            revoked = self.call("DELETE", f"/api/v1/mcp/authorizations/{auth_id}", token=token, status=(200,))
            self.assertFalse(revoked["active"])
            self.call(
                "POST",
                "/mcp",
                {"jsonrpc": "2.0", "id": 7, "method": "ping", "params": {}},
                token=mcp_token,
                status=(401,),
            )

            # Verify audit_logs recorded MCP and AI events
            logs = self.call("GET", "/api/v1/admin/audit-logs?limit=200", token=admin_token, status=(200,))
            actions = {entry["action"] for entry in logs}
            self.assertIn("mcp.authorize", actions)
            self.assertIn("mcp.tool.propose_node", actions)
            self.assertIn("mcp.revoke", actions)
            self.assertIn("proposal.approve", actions)
            self.assertIn("ai.chat", actions)
        finally:
            self._cleanup_repo(rid, token)

    def test_08_ai_agent_tools_loop_and_quota_unit(self):
        if sys.version_info >= (3, 10):
            _run_ai_service_unit_suite()
            return

        # Host Python < 3.10 cannot parse PEP 604 unions in modules without future annotations;
        # execute the unit suite inside the running Python 3.12 API container against /app/src.
        preamble = (
            "from __future__ import annotations\n"
            "from contextlib import nullcontext\n"
            "from datetime import datetime, timezone\n"
            "from decimal import Decimal\n"
            "import json, os, sys, types, unittest\n"
            "from uuid import uuid4\n\n"
        )
        sources = "\n\n".join(
            inspect.getsource(obj)
            for obj in (
                _load_ai_service_for_unit_tests,
                _FakeCursor,
                _FakeAiConn,
                _run_ai_service_unit_suite,
            )
        )
        script = f"{preamble}{sources}\n\n_run_ai_service_unit_suite()\nprint('AI_UNIT_SUITE_OK')\n"
        proc = subprocess.run(
            [
                "docker",
                "compose",
                "-f",
                str(REPO_ROOT / "infra" / "compose.yaml"),
                "-f",
                str(REPO_ROOT / "infra" / "compose.app.yaml"),
                "exec",
                "-T",
                "api",
                "python",
                "-",
            ],
            input=script,
            text=True,
            encoding="utf-8",
            capture_output=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(
            proc.returncode,
            0,
            f"Container AI unit suite failed (rc={proc.returncode}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
        )
        self.assertIn("AI_UNIT_SUITE_OK", proc.stdout)


def _run_ai_service_unit_suite() -> None:
    tc = unittest.TestCase()
    ai_service, AppError = _load_ai_service_for_unit_tests()

    owner_id = str(uuid4())
    repo_id = str(uuid4())
    center_id = str(uuid4())
    neighbor_ids = [str(uuid4()) for _ in range(7)]
    now = datetime.now(timezone.utc)

    nodes = [
        {
            "id": center_id,
            "name": "Python",
            "normalized_name": "python",
            "brief": "High-level programming language",
            "description": "Core ecosystem node.",
            "version": 2,
            "aliases": ["Py"],
            "normalized_aliases": ["py"],
            "categories": ["Language"],
            "neighbors": neighbor_ids,
        }
    ]
    edges = []
    for idx, nid in enumerate(neighbor_ids, start=1):
        nodes.append(
            {
                "id": nid,
                "name": f"Neighbor {idx}",
                "normalized_name": f"neighbor {idx}",
                "brief": f"Brief {idx}",
                "description": ("D" * 620) if idx == 1 else f"Short description {idx}",
                "version": 1,
                "aliases": [],
                "normalized_aliases": [],
                "categories": ["Subtopic"],
                "neighbors": [center_id],
            }
        )
        edges.append({"neighbor_id": nid, "edge_source": "manual" if idx <= 3 else "auto"})

    repo_row = {
        "id": repo_id,
        "owner_id": owner_id,
        "name": "Unit AI Graph",
        "description": "Test repo",
        "visibility": "private",
        "is_sample": False,
        "home_node_id": center_id,
        "version": 4,
        "created_at": now,
        "updated_at": now,
        "owner_username": "tester",
        "node_count": len(nodes),
        "upvotes": 0,
        "editable": True,
    }
    sections = {center_id: [{"title": "Typing", "content": "Dynamic with type hints"}]}
    conn = _FakeAiConn(repo_row=repo_row, nodes=nodes, sections=sections, edges=edges)
    actor = {"id": owner_id, "role": "user"}

    # 1. tool_get_center_and_neighbors: returns center + <=5 neighbors, truncates neighbor desc <=500
    refs: list[dict] = []
    bundle = ai_service.tool_get_center_and_neighbors(
        conn, repo_row, {}, center_node_id=center_id, referenced_nodes=refs
    )
    tc.assertEqual(bundle["center_node"]["id"], center_id)
    tc.assertEqual(bundle["center_node"]["total_neighbors"], 7)
    tc.assertEqual(len(bundle["center_node"]["sections"]), 1)
    tc.assertEqual(len(bundle["neighbors"]), 5)
    tc.assertLessEqual(len(bundle["neighbors"][0]["description"]), 500)
    tc.assertEqual(len(refs), 6)

    # Alias resolution in tool_get_center_and_neighbors
    alias_bundle = ai_service.tool_get_center_and_neighbors(conn, repo_row, {"node_name": "Py"})
    tc.assertEqual(alias_bundle["center_node"]["id"], center_id)

    # 2. Tool exposure & read-only guard for create_node
    ro_tools = [t["function"]["name"] for t in ai_service._build_agent_tools_schema(editable=False)]
    rw_tools = [t["function"]["name"] for t in ai_service._build_agent_tools_schema(editable=True)]
    tc.assertEqual(ro_tools, ["get_center_and_neighbors"])
    tc.assertEqual(rw_tools, ["get_center_and_neighbors", "create_node", "patch_node_section"])

    read_only_repo = {**repo_row, "editable": False}
    with tc.assertRaises(AppError) as ro_ctx:
        ai_service.tool_create_node(conn, actor, read_only_repo, {"name": "Blocked Node"})
    tc.assertEqual(ro_ctx.exception.status, 403)
    tc.assertEqual(ro_ctx.exception.code, "forbidden")

    # Duplicate node name guard
    with tc.assertRaises(AppError) as dup_ctx:
        ai_service.tool_create_node(conn, actor, repo_row, {"name": "python"})
    tc.assertEqual(dup_ctx.exception.status, 409)

    # Editable repo: create_node resolves neighbor alias ("Py") + UUID and creates BR-17 draft proposal
    created_props: list[dict] = []
    tool_res = ai_service.tool_create_node(
        conn,
        actor,
        repo_row,
        {
            "name": "FastAPI",
            "brief": "Modern async Python API framework",
            "categories": ["Framework"],
            "neighbors": ["Py", neighbor_ids[0]],
        },
        created_proposals=created_props,
        request_id="req-unit-1",
    )
    tc.assertEqual(tool_res["status"], "proposal_created")
    tc.assertEqual(len(created_props), 1)
    draft = created_props[0]
    tc.assertEqual(draft["status"], "draft")
    tc.assertEqual(draft["payload"]["op"], "create_node")
    tc.assertEqual(draft["payload"]["neighbors"], [center_id, neighbor_ids[0]])
    tc.assertEqual(draft["base_versions"]["nodes"][center_id], 2)
    tc.assertEqual(draft["base_versions"]["nodes"][neighbor_ids[0]], 1)

    # 3. Multi-turn OpenRouter loop: reasoning 400 fallback + 2 tool calls + Decimal credit summation
    posted_payloads: list[dict] = []

    class _MockResp:
        def __init__(self, status_code: int, body: dict):
            self.status_code = status_code
            self._body = body

        def raise_for_status(self):
            if self.status_code >= 400:
                raise RuntimeError(f"HTTP {self.status_code}")

        def json(self) -> dict:
            return self._body

    class _MockHttpxClient:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def post(self, _url: str, *, headers: dict, json: dict, timeout: float):
            posted_payloads.append(dict(json))
            if "reasoning" in json:
                return _MockResp(400, {"error": {"message": "reasoning not supported"}})
            if len([p for p in posted_payloads if "reasoning" not in p]) == 1:
                return _MockResp(
                    200,
                    {
                        "id": "gen_round_1",
                        "choices": [
                            {
                                "message": {
                                    "role": "assistant",
                                    "content": "",
                                    "reasoning": "Inspecting center node and proposing Pydantic.",
                                    "tool_calls": [
                                        {
                                            "id": "tc_1",
                                            "type": "function",
                                            "function": {
                                                "name": "get_center_and_neighbors",
                                                "arguments": "{}",
                                            },
                                        },
                                        {
                                            "id": "tc_2",
                                            "type": "function",
                                            "function": {
                                                "name": "create_node",
                                                "arguments": '{"name":"Pydantic","brief":"Data validation","neighbors":["Python"]}',
                                            },
                                        },
                                    ],
                                }
                            }
                        ],
                        "usage": {
                            "prompt_tokens": 150,
                            "completion_tokens": 45,
                            "completion_tokens_details": {"reasoning_tokens": 20},
                            "total_tokens": 195,
                            "cost": "0.00012500",
                        },
                    },
                )
            return _MockResp(
                200,
                {
                    "id": "gen_round_2",
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "Đã đọc Node Python và tạo đề xuất Node Pydantic chờ bạn duyệt.",
                            }
                        }
                    ],
                    "usage": {
                        "prompt_tokens": 260,
                        "completion_tokens": 60,
                        "completion_tokens_details": {"reasoning_tokens": 15},
                        "total_tokens": 320,
                        "cost": "0.00027550",
                    },
                },
            )

    orig_client = ai_service.httpx.Client
    ai_service.httpx.Client = _MockHttpxClient
    try:
        loop_refs: list[dict] = []
        loop_props: list[dict] = []
        loop_tools: list[dict] = []
        reply, usage_snap = ai_service._run_openrouter_agent_loop(
            conn,
            actor=actor,
            repo=repo_row,
            api_key="test-dummy-key",
            api_base="https://openrouter.ai/api/v1",
            model_id="deepseek/deepseek-v4-flash",
            thinking_level="medium",
            timeout=30.0,
            context_text="Repository: Unit AI Graph",
            history=[],
            user_message="Xem Python và thêm Node Pydantic",
            center_node_id=center_id,
            referenced_nodes=loop_refs,
            created_proposals=loop_props,
            executed_tool_calls=loop_tools,
            request_id="req-unit-loop",
        )
        tc.assertIn("Pydantic", reply)
        tc.assertEqual(usage_snap["llm_calls"], 2)
        tc.assertEqual(usage_snap["prompt_tokens"], 410)
        tc.assertEqual(usage_snap["completion_tokens"], 105)
        tc.assertEqual(usage_snap["reasoning_tokens"], 35)
        tc.assertEqual(usage_snap["total_tokens"], 515)
        tc.assertEqual(usage_snap["cost_credits"], Decimal("0.00040050"))
        tc.assertEqual([t["name"] for t in loop_tools], ["get_center_and_neighbors", "create_node"])
        tc.assertEqual(len(loop_props), 1)
        tc.assertEqual(loop_props[0]["payload"]["name"], "Pydantic")
        tc.assertTrue(any("reasoning" in p for p in posted_payloads))
    finally:
        ai_service.httpx.Client = orig_client

    # 4. Daily quota enforcement (429 quota_exceeded when used_today >= daily_limit)
    conn.used_today["gpt6_luna"] = 3
    saved_key = os.environ.get("OPENROUTER_API_KEY")
    os.environ["OPENROUTER_API_KEY"] = "quota-check-dummy-key"
    try:
        with tc.assertRaises(AppError) as quota_ctx:
            ai_service.chat(
                conn,
                actor,
                repo_id,
                {"message": "Test quota limit", "model_key": "gpt6_luna", "thinking_level": "none"},
            )
        tc.assertEqual(quota_ctx.exception.status, 429)
        tc.assertEqual(quota_ctx.exception.code, "quota_exceeded")
    finally:
        if saved_key is None:
            os.environ.pop("OPENROUTER_API_KEY", None)
        else:
            os.environ["OPENROUTER_API_KEY"] = saved_key


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base_url", help="Base URL of running KNN API (e.g. http://127.0.0.1:8000)")
    parser.add_argument("--admin-email", default="admin@knn.local")
    parser.add_argument("--admin-password", default="Admin12345!")
    args = parser.parse_args()
    FullBackendTest.base_url = args.base_url.rstrip("/")
    FullBackendTest.admin_email = args.admin_email
    FullBackendTest.admin_password = args.admin_password
    unittest.main(argv=[__file__], verbosity=2)
