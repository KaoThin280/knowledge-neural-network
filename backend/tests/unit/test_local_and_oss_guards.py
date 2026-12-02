"""Unit tests for production security guards, local_config TOML persistence, and quota/mode compatibility."""

from __future__ import annotations

from dataclasses import replace
import os
from pathlib import Path
import sys
import tempfile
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


if __name__ == "__main__":
    unittest.main()
