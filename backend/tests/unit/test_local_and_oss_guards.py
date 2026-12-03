"""Unit tests for production security guards, local_config TOML persistence, and quota/mode compatibility."""

from __future__ import annotations

from dataclasses import replace
import importlib.util
import inspect
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import MagicMock, patch

BACKEND_SRC = Path(__file__).resolve().parents[2] / "src"
if str(BACKEND_SRC) not in sys.path:
    sys.path.insert(0, str(BACKEND_SRC))

from knn.core import config as config_mod
from knn.core import local_config
from knn.core.errors import AppError


def _make_settings(**overrides):
    with patch.dict(os.environ, {}, clear=False):
        base = config_mod.load_settings()
    return replace(base, **overrides)


class TestProductionSecurityGuards(unittest.TestCase):
    def test_fails_fast_on_default_jwt_secret_in_production(self) -> None:
        cfg = _make_settings(
            env="production",
            jwt_secret="dev-insecure-change-me",
            admin_password="StrongAdminPassword!2026",
        )
        with self.assertRaises(RuntimeError) as ctx:
            config_mod.validate_production_settings(cfg)
        self.assertIn("KNN_JWT_SECRET", str(ctx.exception))

    def test_fails_fast_on_short_jwt_secret_in_production(self) -> None:
        cfg = _make_settings(
            env="production",
            jwt_secret="short-secret-under-32-chars",
            admin_password="StrongAdminPassword!2026",
        )
        with self.assertRaises(RuntimeError) as ctx:
            config_mod.validate_production_settings(cfg)
        self.assertIn("KNN_JWT_SECRET", str(ctx.exception))

    def test_fails_fast_on_default_admin_password_in_production(self) -> None:
        cfg = _make_settings(
            env="production",
            jwt_secret="a" * 40,
            admin_password="Admin12345!",
        )
        with self.assertRaises(RuntimeError) as ctx:
            config_mod.validate_production_settings(cfg)
        self.assertIn("KNN_ADMIN_PASSWORD", str(ctx.exception))

    def test_passes_with_strong_secrets_in_production(self) -> None:
        cfg = _make_settings(
            env="production",
            jwt_secret="super-strong-production-jwt-secret-key-64-chars-minimum-value",
            admin_password="StrongAdminPassword!2026",
        )
        config_mod.validate_production_settings(cfg)

    def test_passes_with_default_secrets_in_development(self) -> None:
        cfg = _make_settings(
            env="development",
            jwt_secret="dev-insecure-change-me",
            admin_password="Admin12345!",
        )
        config_mod.validate_production_settings(cfg)


class TestLocalConfigToml(unittest.TestCase):
    def test_default_load_when_file_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "missing.local.toml"
            cfg = local_config.get_local_config(cfg_path)
            self.assertEqual(cfg["limits"]["max_repositories"], 0)
            self.assertEqual(cfg["limits"]["max_nodes_per_repo"], 0)
            self.assertEqual(cfg["mcp"]["auth_mode"], "none")
            self.assertEqual(cfg["mcp"]["default_approval_mode"], "auto")
            self.assertEqual(cfg["llm"]["daily_quota"], 0)
            keys = [m["key"] for m in cfg["llm"]["models"]]
            self.assertIn("ollama-local", keys)
            self.assertIn("openrouter-deepseek", keys)

    def test_toml_persistence_masking_and_secret_preservation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / ".knn" / "knn.local.toml"

            saved = local_config.update_local_config(
                {
                    "limits": {
                        "max_repositories": 0,
                        "max_nodes_per_repo": 250,
                        "max_json_body_mb": 16,
                    },
                    "mcp": {
                        "auth_mode": "token",
                        "token": "my-secret-mcp-token-123",
                        "default_approval_mode": "review",
                    },
                    "llm": {
                        "default_model": "custom-openai",
                        "daily_quota": 0,
                        "timeout_seconds": 45.0,
                        "models": [
                            {
                                "key": "ollama-local",
                                "label": "Ollama Local",
                                "api_base": "http://host.docker.internal:11434/v1",
                                "api_key": "",
                                "api_key_env": "",
                                "model": "llama3.2",
                            },
                            {
                                "key": "custom-openai",
                                "label": "OpenAI GPT",
                                "api_base": "https://api.openai.com/v1",
                                "api_key": "sk-live-secret-999",
                                "api_key_env": "",
                                "model": "gpt-4o-mini",
                            },
                        ],
                    },
                },
                cfg_path,
            )
            self.assertTrue(cfg_path.exists())
            self.assertEqual(saved["limits"]["max_nodes_per_repo"], 250)
            self.assertEqual(saved["mcp"]["token"], "my-secret-mcp-token-123")

            # Public view masks non-empty secrets and leaves empty secrets empty.
            pub = local_config.get_public_local_config(cfg_path)
            self.assertEqual(pub["mcp"]["token"], local_config.MASKED_SECRET)
            pub_models = {m["key"]: m for m in pub["llm"]["models"]}
            self.assertEqual(pub_models["ollama-local"]["api_key"], "")
            self.assertEqual(pub_models["custom-openai"]["api_key"], local_config.MASKED_SECRET)

            # PATCH with "***" preserves existing MCP token and model API key.
            patched = local_config.update_local_config(
                {
                    "mcp": {
                        "auth_mode": "token",
                        "token": local_config.MASKED_SECRET,
                    },
                    "llm": {
                        "default_model": "custom-openai",
                        "models": [
                            {
                                "key": "custom-openai",
                                "label": "OpenAI GPT Updated",
                                "api_base": "https://api.openai.com/v1",
                                "api_key": local_config.MASKED_SECRET,
                                "api_key_env": "",
                                "model": "gpt-4o",
                            }
                        ],
                    },
                },
                cfg_path,
            )
            self.assertEqual(patched["mcp"]["token"], "my-secret-mcp-token-123")
            self.assertEqual(patched["llm"]["models"][0]["api_key"], "sk-live-secret-999")
            self.assertEqual(patched["llm"]["models"][0]["model"], "gpt-4o")

            # Reload from disk confirms TOML persistence.
            reloaded = local_config.get_local_config(cfg_path)
            self.assertEqual(reloaded["mcp"]["token"], "my-secret-mcp-token-123")
            self.assertEqual(reloaded["llm"]["models"][0]["api_key"], "sk-live-secret-999")
            self.assertEqual(reloaded["limits"]["max_json_body_mb"], 16)

    def test_resolve_model_api_key_precedence(self) -> None:
        with patch.dict(os.environ, {"TEST_KNN_LLM_KEY": "env-secret-key"}, clear=False):
            self.assertEqual(
                local_config.resolve_model_api_key({"api_key": "direct-key", "api_key_env": "TEST_KNN_LLM_KEY"}),
                "direct-key",
            )
            self.assertEqual(
                local_config.resolve_model_api_key({"api_key": "", "api_key_env": "TEST_KNN_LLM_KEY"}),
                "env-secret-key",
            )
            self.assertEqual(
                local_config.resolve_model_api_key({"api_key": local_config.MASKED_SECRET, "api_key_env": "TEST_KNN_LLM_KEY"}),
                "env-secret-key",
            )
            self.assertEqual(
                local_config.resolve_model_api_key({"api_key": "", "api_key_env": ""}),
                "",
            )


class TestQuotaAndModeCompatibility(unittest.TestCase):
    def test_server_mode_is_default_and_local_mode_opt_in(self) -> None:
        with patch.dict(os.environ, {"KNN_MODE": ""}, clear=False):
            os.environ.pop("KNN_MODE", None)
            server_cfg = config_mod.load_settings()
            self.assertEqual(server_cfg.mode, "server")
            self.assertFalse(server_cfg.is_local_mode)

        with patch.dict(os.environ, {"KNN_MODE": "local"}, clear=False):
            local_cfg = config_mod.load_settings()
            self.assertEqual(local_cfg.mode, "local")
            self.assertTrue(local_cfg.is_local_mode)

    def test_effective_quotas_in_server_vs_local_mode(self) -> None:
        import types

        if "psycopg" not in sys.modules:
            fake_psycopg = types.ModuleType("psycopg")
            fake_errors = types.ModuleType("psycopg.errors")
            fake_errors.UniqueViolation = type("UniqueViolation", (Exception,), {})
            fake_errors.ForeignKeyViolation = type("ForeignKeyViolation", (Exception,), {})
            fake_psycopg.errors = fake_errors
            sys.modules["psycopg"] = fake_psycopg
            sys.modules["psycopg.errors"] = fake_errors

        from knn.modules.repositories import service as repo_service
        from knn.modules.knowledge_graph import service as graph_service

        server_cfg = _make_settings(mode="server", user_repo_quota=1, node_quota=500)
        with patch.object(repo_service, "settings", server_cfg), patch.object(graph_service, "settings", server_cfg):
            self.assertEqual(repo_service._effective_repo_quota(), 1)
            self.assertEqual(graph_service._effective_node_quota(), 500)

        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "knn.local.toml"
            local_cfg = _make_settings(mode="local", local_config_path=str(cfg_path))
            with (
                patch.dict(os.environ, {"KNN_LOCAL_CONFIG_PATH": str(cfg_path)}, clear=False),
                patch.object(repo_service, "settings", local_cfg),
                patch.object(graph_service, "settings", local_cfg),
            ):
                # Default local mode: 0 = unlimited.
                self.assertEqual(repo_service._effective_repo_quota(), 0)
                self.assertEqual(graph_service._effective_node_quota(), 0)

                # Dynamic TOML update takes effect immediately.
                local_config.update_local_config(
                    {"limits": {"max_repositories": 7, "max_nodes_per_repo": 1234}},
                    cfg_path,
                )
                self.assertEqual(repo_service._effective_repo_quota(), 7)
                self.assertEqual(graph_service._effective_node_quota(), 1234)

    def test_create_repo_allows_unlimited_when_quota_zero_and_enforces_positive_quota(self) -> None:
        from knn.modules.repositories import service as repo_service

        actor = {"id": "00000000-0000-0000-0000-000000000001", "role": "user"}

        # Case 1: quota == 1 and user already has 1 repo -> raises 409 AppError.
        conn_blocked = MagicMock()
        count_cursor = MagicMock()
        count_cursor.fetchone.return_value = {"n": 1}
        conn_blocked.execute.side_effect = [MagicMock(), count_cursor]

        with patch.object(repo_service, "_effective_repo_quota", return_value=1):
            with self.assertRaises(AppError) as ctx:
                repo_service.create_repo(
                    conn_blocked,
                    actor,
                    {"name": "Second Repo", "visibility": "private"},
                )
            self.assertEqual(ctx.exception.status, 409)

        # Case 2: quota == 0 (unlimited) and user already has 50 repos -> proceeds to INSERT.
        conn_unlimited = MagicMock()
        count_cursor_50 = MagicMock()
        count_cursor_50.fetchone.return_value = {"n": 50}
        insert_cursor = MagicMock()
        insert_cursor.fetchone.return_value = {"id": "00000000-0000-0000-0000-000000000099"}
        conn_unlimited.execute.side_effect = [MagicMock(), count_cursor_50, insert_cursor]

        with (
            patch.object(repo_service, "_effective_repo_quota", return_value=0),
            patch.object(repo_service.cache, "invalidate_repo"),
            patch.object(
                repo_service,
                "get_repo_for_read",
                return_value={"id": "00000000-0000-0000-0000-000000000099", "name": "Repo 51"},
            ),
        ):
            created = repo_service.create_repo(
                conn_unlimited,
                actor,
                {"name": "Repo 51", "visibility": "private"},
            )
            self.assertEqual(created["name"], "Repo 51")


def _import_api_v1():
    """Import api_v1, installing lightweight stubs only for missing third-party packages."""
    if "knn.interfaces.http.api_v1" in sys.modules:
        return sys.modules["knn.interfaces.http.api_v1"]

    if "fastapi" not in sys.modules and importlib.util.find_spec("fastapi") is None:
        class _Depends:
            def __init__(self, dependency=None):
                self.dependency = dependency

        class _FastAPI:
            def __init__(self, *args, **kwargs):
                self.registered_routes = []

            def add_middleware(self, *args, **kwargs):
                pass

            def middleware(self, *args, **kwargs):
                return lambda fn: fn

            def exception_handler(self, *args, **kwargs):
                return lambda fn: fn

            def _route(self, method, path, **kwargs):
                deps = kwargs.get("dependencies") or []

                def decorator(fn):
                    self.registered_routes.append((method, path, deps, fn))
                    return fn

                return decorator

            def get(self, path, **kwargs):
                return self._route("GET", path, **kwargs)

            def post(self, path, **kwargs):
                return self._route("POST", path, **kwargs)

            def put(self, path, **kwargs):
                return self._route("PUT", path, **kwargs)

            def patch(self, path, **kwargs):
                return self._route("PATCH", path, **kwargs)

            def delete(self, path, **kwargs):
                return self._route("DELETE", path, **kwargs)

        fastapi_mod = types.ModuleType("fastapi")
        fastapi_mod.Depends = _Depends
        fastapi_mod.FastAPI = _FastAPI
        fastapi_mod.Query = lambda default=None, **kwargs: default
        fastapi_mod.Request = object

        cors_mod = types.ModuleType("fastapi.middleware.cors")
        cors_mod.CORSMiddleware = object

        mw_mod = types.ModuleType("fastapi.middleware")
        mw_mod.cors = cors_mod

        resp_mod = types.ModuleType("fastapi.responses")
        resp_mod.JSONResponse = MagicMock
        resp_mod.PlainTextResponse = MagicMock
        resp_mod.RedirectResponse = MagicMock
        resp_mod.Response = MagicMock

        sec_mod = types.ModuleType("fastapi.security")
        sec_mod.OAuth2PasswordBearer = lambda *a, **kw: MagicMock()
        sec_mod.OAuth2PasswordRequestForm = object

        sys.modules["fastapi"] = fastapi_mod
        sys.modules["fastapi.middleware"] = mw_mod
        sys.modules["fastapi.middleware.cors"] = cors_mod
        sys.modules["fastapi.responses"] = resp_mod
        sys.modules["fastapi.security"] = sec_mod

    if "psycopg" not in sys.modules and importlib.util.find_spec("psycopg") is None:
        fake_psycopg = types.ModuleType("psycopg")
        fake_psycopg.Connection = object
        fake_psycopg.Error = type("Error", (Exception,), {})
        fake_psycopg.IntegrityError = type("IntegrityError", (fake_psycopg.Error,), {})
        fake_errors = types.ModuleType("psycopg.errors")
        fake_errors.UniqueViolation = type("UniqueViolation", (fake_psycopg.IntegrityError,), {})
        fake_errors.ForeignKeyViolation = type("ForeignKeyViolation", (fake_psycopg.IntegrityError,), {})
        fake_rows = types.ModuleType("psycopg.rows")
        fake_rows.dict_row = object()
        fake_types = types.ModuleType("psycopg.types")
        fake_types_json = types.ModuleType("psycopg.types.json")
        fake_types_json.Jsonb = lambda v: v
        fake_types.json = fake_types_json
        fake_psycopg.errors = fake_errors
        fake_psycopg.rows = fake_rows
        fake_psycopg.types = fake_types
        sys.modules["psycopg"] = fake_psycopg
        sys.modules["psycopg.errors"] = fake_errors
        sys.modules["psycopg.rows"] = fake_rows
        sys.modules["psycopg.types"] = fake_types
        sys.modules["psycopg.types.json"] = fake_types_json
    elif "psycopg" in sys.modules:
        fake_psycopg = sys.modules["psycopg"]
        if not hasattr(fake_psycopg, "Connection"):
            fake_psycopg.Connection = object
        if not hasattr(fake_psycopg, "Error"):
            fake_psycopg.Error = type("Error", (Exception,), {})
        if not hasattr(fake_psycopg, "IntegrityError"):
            fake_psycopg.IntegrityError = type("IntegrityError", (fake_psycopg.Error,), {})
        if "psycopg.rows" not in sys.modules:
            fake_rows = types.ModuleType("psycopg.rows")
            fake_rows.dict_row = object()
            fake_psycopg.rows = fake_rows
            sys.modules["psycopg.rows"] = fake_rows
        if "psycopg.types.json" not in sys.modules:
            fake_types = types.ModuleType("psycopg.types")
            fake_types_json = types.ModuleType("psycopg.types.json")
            fake_types_json.Jsonb = lambda v: v
            fake_types.json = fake_types_json
            fake_psycopg.types = fake_types
            sys.modules["psycopg.types"] = fake_types
            sys.modules["psycopg.types.json"] = fake_types_json

    if "psycopg_pool" not in sys.modules and importlib.util.find_spec("psycopg_pool") is None:
        pool_mod = types.ModuleType("psycopg_pool")
        pool_mod.ConnectionPool = MagicMock
        sys.modules["psycopg_pool"] = pool_mod

    if "argon2" not in sys.modules and importlib.util.find_spec("argon2") is None:
        argon2_mod = types.ModuleType("argon2")
        argon2_mod.PasswordHasher = MagicMock
        argon2_exc = types.ModuleType("argon2.exceptions")
        argon2_exc.VerifyMismatchError = type("VerifyMismatchError", (Exception,), {})
        argon2_mod.exceptions = argon2_exc
        sys.modules["argon2"] = argon2_mod
        sys.modules["argon2.exceptions"] = argon2_exc

    for optional_mod in ("redis", "jwt", "bcrypt", "httpx", "openpyxl"):
        if optional_mod not in sys.modules and importlib.util.find_spec(optional_mod) is None:
            sys.modules[optional_mod] = types.ModuleType(optional_mod)

    from knn.interfaces.http import api_v1

    return api_v1


class TestLocalAuthAndAdminGuards(unittest.TestCase):
    def test_no_auto_login_for_unauthenticated_requests_in_local_mode(self) -> None:
        api_v1 = _import_api_v1()
        local_cfg = _make_settings(mode="local", env="development")

        with (
            patch.object(api_v1, "settings", local_cfg),
            patch.object(api_v1, "_get_local_user", side_effect=AssertionError("must not auto-login")) as mock_local,
        ):
            self.assertIsNone(api_v1._optional_actor(token=None))
            with self.assertRaises(AppError) as ctx:
                api_v1._required_actor(token=None)
            self.assertEqual(ctx.exception.status, 401)
            self.assertEqual(ctx.exception.code, "unauthorized")
            mock_local.assert_not_called()

    def test_local_config_and_llm_test_enforce_admin_rbac(self) -> None:
        api_v1 = _import_api_v1()

        # Non-admin user receives 403 Forbidden.
        with self.assertRaises(AppError) as ctx:
            api_v1._required_admin_actor({"id": "user-1", "role": "user"})
        self.assertEqual(ctx.exception.status, 403)
        self.assertEqual(ctx.exception.code, "forbidden")

        # Admin and system_admin accounts are permitted.
        admin_actor = {"id": "admin-1", "role": "admin"}
        sysadmin_actor = {"id": "admin-2", "role": "system_admin"}
        self.assertEqual(api_v1._required_admin_actor(admin_actor), admin_actor)
        self.assertEqual(api_v1._required_admin_actor(sysadmin_actor), sysadmin_actor)

        # Verify all 3 local config/LLM endpoints wire _required_admin_actor (not plain _required_actor).
        for endpoint in (api_v1.get_local_mode_config, api_v1.patch_local_mode_config, api_v1.test_local_llm):
            actor_param = inspect.signature(endpoint).parameters["_actor"]
            self.assertIs(
                actor_param.default.dependency,
                api_v1._required_admin_actor,
                f"{endpoint.__name__} must depend on _required_admin_actor",
            )

        # Verify _required_admin_actor itself depends on _required_actor (so unauthenticated -> 401).
        admin_dep_param = inspect.signature(api_v1._required_admin_actor).parameters["actor"]
        self.assertIs(admin_dep_param.default.dependency, api_v1._required_actor)

    def test_local_config_mode_guard_and_health_flag(self) -> None:
        api_v1 = _import_api_v1()

        # Allowed in local mode (even if env=production) and in non-production server mode.
        for cfg in (
            _make_settings(mode="local", env="development"),
            _make_settings(mode="local", env="production"),
            _make_settings(mode="server", env="development"),
        ):
            with (
                patch.object(api_v1, "settings", cfg),
                patch.object(api_v1, "check_db_health", return_value=True),
                patch.object(api_v1.cache, "ping", return_value=True),
            ):
                api_v1._require_local_mode()
                health_payload = api_v1.health()
                self.assertEqual(health_payload["mode"], cfg.mode)
                self.assertTrue(health_payload["local_admin_config_enabled"])

        # Blocked with 404 in production server mode.
        prod_server_cfg = _make_settings(mode="server", env="production")
        with (
            patch.object(api_v1, "settings", prod_server_cfg),
            patch.object(api_v1, "check_db_health", return_value=True),
            patch.object(api_v1.cache, "ping", return_value=True),
        ):
            with self.assertRaises(AppError) as ctx:
                api_v1._require_local_mode()
            self.assertEqual(ctx.exception.status, 404)
            health_payload = api_v1.health()
            self.assertEqual(health_payload["mode"], "server")
            self.assertFalse(health_payload["local_admin_config_enabled"])


if __name__ == "__main__":
    unittest.main()
