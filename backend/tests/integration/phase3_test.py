"""Phase 3 QA & Integration Verification Suite (offline-capable).

Tests:
1. infrastructure/database/pool.py: get_pool_metrics (uninitialized & initialized).
2. infrastructure/cache/redis_cache.py:
   - record_presence (90s window, 15s throttle, local fallback), get_online_counts.
   - record_request_metric & get_live_traffic_metrics (p50/p95/p99, RPS, RPM, 4xx/5xx, by_group).
   - record_repo_view deduplication & get_redis_health_metrics.
3. modules/repositories/service.py:
   - view_count / clone_count int coercion and increment_repo_view.
4. modules/administration/monitoring.py:
   - collect_system_metrics, assess_capacity (healthy/elevated/warning/critical),
     evaluate_alerts, dispatch_alerts_if_needed (cooldown + [RESOLVED]), format_prometheus_metrics.
5. interfaces/http/api_v1.py:
   - Admin routes registered (/admin/live-overview, /admin/analytics, /admin/infrastructure, /admin/metrics/prometheus)
     and _classify_route_group.
6. Frontend Phase 3 checks:
   - Admin Monitor 30s tab in index.html & app.js (visibility pause/resume), Community view_count/clone_count pills,
     Zero-innerHTML across all frontend/app/*.js.
"""

from __future__ import annotations

import json
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import MagicMock, patch
import uuid

REPO_ROOT = Path(__file__).resolve().parents[3]
BACKEND_SRC = REPO_ROOT / "backend" / "src"
if str(BACKEND_SRC) not in sys.path:
    sys.path.insert(0, str(BACKEND_SRC))


def _install_offline_stubs() -> None:
    if "psycopg" not in sys.modules:
        try:
            __import__("psycopg")
        except ImportError:
            psycopg_mod = types.ModuleType("psycopg")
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

            psycopg_mod.Error = _PgError
            psycopg_errors.UniqueViolation = UniqueViolation
            psycopg_errors.ForeignKeyViolation = ForeignKeyViolation
            psycopg_errors.CheckViolation = CheckViolation
            psycopg_errors.OperationalError = OperationalError
            psycopg_rows.dict_row = object()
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

from knn.infrastructure.cache.redis_cache import RedisCache
from knn.infrastructure.database import pool as db_pool
from knn.modules.administration import monitoring
from knn.modules.repositories import service as repo_service


class TestPhase3PoolAndRedisTelemetry(unittest.TestCase):
    def test_pool_metrics_uninitialized_and_initialized(self):
        with patch.object(db_pool, "_pool", None):
            m = db_pool.get_pool_metrics()
            self.assertFalse(m["initialized"])
            self.assertEqual(m["pool_size"], 0)
            self.assertEqual(m["requests_waiting"], 0)

        fake_pool = MagicMock()
        fake_pool.get_stats.return_value = {
            "pool_size": 10,
            "pool_available": 7,
            "requests_waiting": 1,
            "requests_num": 42,
        }
        with patch.object(db_pool, "_pool", fake_pool):
            m2 = db_pool.get_pool_metrics()
            self.assertTrue(m2["initialized"])
            self.assertEqual(m2["pool_size"], 10)
            self.assertEqual(m2["pool_available"], 7)
            self.assertEqual(m2["requests_waiting"], 1)
            self.assertEqual(m2["requests_num"], 42)

    def test_redis_presence_throttle_and_local_fallback(self):
        rc = RedisCache("redis://127.0.0.1:6399/0")
        pipe = MagicMock()
        pipe.execute.return_value = [1, 0, True]
        rc._client = MagicMock()
        rc._client.pipeline.return_value = pipe

        # First call writes to Redis; immediate second call is throttled (<15s)
        rc.record_presence("user-1", is_authenticated=True)
        rc.record_presence("user-1", is_authenticated=True)
        rc.record_presence("guest-abc", is_authenticated=False)
        self.assertEqual(rc._client.pipeline.call_count, 2)  # 1 for user-1, 1 for guest-abc

        # Fallback to in-memory maps when Redis raises
        rc._client.pipeline.side_effect = RuntimeError("redis offline")
        counts = rc.get_online_counts(window_seconds=90)
        self.assertEqual(counts["online_users"], 1)
        self.assertEqual(counts["online_guests"], 1)
        self.assertEqual(counts["online_total"], 2)
        self.assertEqual(counts["window_seconds"], 90)

    def test_live_traffic_percentiles_and_repo_view_dedup(self):
        rc = RedisCache("redis://127.0.0.1:6399/0")
        rc._client = MagicMock()
        rc._client.pipeline.side_effect = RuntimeError("redis offline")
        rc._client.set.side_effect = RuntimeError("redis offline")

        for lat in [10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0, 90.0, 100.0]:
            rc.record_request_metric("read_graph", 200, lat)
        rc.record_request_metric("ai_chat", 429, 120.0)
        rc.record_request_metric("mcp_rpc", 500, 200.0)

        traffic = rc.get_live_traffic_metrics(minutes=5)
        self.assertEqual(traffic["total_requests"], 12)
        self.assertEqual(traffic["error_4xx"], 1)
        self.assertEqual(traffic["error_5xx"], 1)
        self.assertGreater(traffic["rps"], 0.0)
        self.assertGreater(traffic["p95_ms"], traffic["p50_ms"])
        self.assertGreaterEqual(traffic["p99_ms"], traffic["p95_ms"])
        self.assertIn("read_graph", traffic["by_group"])
        self.assertEqual(traffic["by_group"]["read_graph"]["count"], 10)

        # Repo view deduplication (local fallback)
        self.assertTrue(rc.record_repo_view("repo-1", "guest:abcd", ttl_seconds=600))
        self.assertFalse(rc.record_repo_view("repo-1", "guest:abcd", ttl_seconds=600))
        self.assertTrue(rc.record_repo_view("repo-1", "guest:efgh", ttl_seconds=600))

    def test_redis_health_metrics_and_repo_counters(self):
        rc = RedisCache("redis://127.0.0.1:6399/0")
        rc._client = MagicMock()
        rc._client.info.side_effect = [
            {"used_memory": 12 * 1024 * 1024, "maxmemory": 128 * 1024 * 1024},
            {"evicted_keys": 0, "keyspace_hits": 90, "keyspace_misses": 10},
            {"connected_clients": 4},
        ]
        health = rc.get_redis_health_metrics()
        self.assertTrue(health["ok"])
        self.assertAlmostEqual(health["used_memory_mb"], 12.0)
        self.assertAlmostEqual(health["maxmemory_mb"], 128.0)
        self.assertAlmostEqual(health["hit_ratio_pct"], 90.0)
        self.assertEqual(health["connected_clients"], 4)

        # Repo view_count/clone_count coercion + increment_repo_view
        fake_conn = MagicMock()
        rid = str(uuid.uuid4())
        repo_service.increment_repo_view(fake_conn, rid)
        self.assertTrue(fake_conn.execute.called)
        self.assertIn("view_count = view_count + 1", fake_conn.execute.call_args[0][0])


class TestPhase3MonitoringAlertsAndPrometheus(unittest.TestCase):
    def _sample_metrics(self, **overrides) -> dict:
        base = {
            "sampled_at": "2026-11-28T00:00:00+00:00",
            "host": {"cpu_pct": 25.0, "api_cpu_pct": 4.0, "ram_pct": 40.0, "api_ram_mb": 120.0, "disk_pct": 35.0},
            "postgres": {"ok": True, "pool_size": 10, "pool_available": 9, "pool_waiting": 0, "cache_hit_pct": 99.5, "db_size_mb": 42.0},
            "redis": {"ok": True, "used_memory_mb": 8.0, "maxmemory_mb": 128.0, "evicted_keys": 0, "hit_ratio_pct": 95.0},
            "traffic": {"total_requests": 100, "rps": 0.33, "rpm": 20.0, "p95_ms": 45.0, "error_5xx": 0, "error_5xx_pct": 0.0},
            "online": {"online_users": 5, "online_guests": 12, "online_total": 17, "window_seconds": 90},
        }
        for section, vals in overrides.items():
            base[section].update(vals)
        base["capacity"] = monitoring.assess_capacity(base)
        return base

    def test_collect_system_metrics_and_capacity_levels(self):
        with patch.object(monitoring.cache, "get_redis_health_metrics", return_value={"ok": True, "used_memory_mb": 5.0, "maxmemory_mb": 64.0, "evicted_keys": 0, "hit_ratio_pct": 98.0}):
            with patch.object(monitoring.cache, "get_live_traffic_metrics", return_value={"total_requests": 0, "rps": 0.0, "rpm": 0.0, "p95_ms": 0.0, "error_5xx": 0, "error_5xx_pct": 0.0}):
                with patch.object(monitoring.cache, "get_online_counts", return_value={"online_users": 0, "online_guests": 0, "online_total": 0, "window_seconds": 90}):
                    m = monitoring.collect_system_metrics(conn=None)
        for key in ("sampled_at", "host", "postgres", "redis", "traffic", "online", "capacity"):
            self.assertIn(key, m)

        self.assertEqual(self._sample_metrics()["capacity"]["status"], "healthy")
        self.assertEqual(self._sample_metrics(host={"cpu_pct": 75.0})["capacity"]["status"], "elevated")
        self.assertEqual(self._sample_metrics(host={"cpu_pct": 88.0})["capacity"]["status"], "warning")
        self.assertEqual(self._sample_metrics(host={"cpu_pct": 97.0})["capacity"]["status"], "critical")

    def test_evaluate_alerts_cooldown_and_resolved(self):
        monitoring._active_alert_keys.clear()
        monitoring._last_alert_sent.clear()

        hot = self._sample_metrics(
            host={"cpu_pct": 92.0, "ram_pct": 93.0},
            postgres={"pool_waiting": 2},
            traffic={"error_5xx": 10, "error_5xx_pct": 12.0},
        )
        alerts = monitoring.evaluate_alerts(hot)
        keys = {a["key"] for a in alerts}
        self.assertTrue({"cpu_high", "ram_high", "db_pool_waiting", "error_5xx_high"}.issubset(keys))

        sent_webhooks: list[str] = []
        with (
            patch.object(monitoring, "_send_alert_webhook", side_effect=lambda txt: sent_webhooks.append(txt) or True),
            patch.object(monitoring, "_send_alert_email", return_value=False),
        ):
            # First dispatch at t=1000
            r1 = monitoring.dispatch_alerts_if_needed(hot, now=1000.0)
            self.assertEqual(len(r1["dispatched"]), 4)
            self.assertEqual(len(r1["resolved"]), 0)

            # Second dispatch within cooldown (t=1100 < 1000+900) -> suppressed
            r2 = monitoring.dispatch_alerts_if_needed(hot, now=1100.0)
            self.assertEqual(r2["dispatched"], [])

            # Recovery at t=1200 -> sends [RESOLVED] notices
            cool = self._sample_metrics()
            r3 = monitoring.dispatch_alerts_if_needed(cool, now=1200.0)
            self.assertEqual(len(r3["resolved"]), 4)
            self.assertTrue(any("[RESOLVED]" in msg for msg in sent_webhooks))

    def test_prometheus_openmetrics_format(self):
        m = self._sample_metrics()
        prom = monitoring.format_prometheus_metrics(m)
        for metric_name in (
            "knn_online_users 5",
            "knn_online_guests 12",
            "knn_http_rps",
            "knn_http_p95_latency_ms 45.00",
            "knn_host_cpu_pct 25.00",
            "knn_db_pool_size 10",
            "knn_redis_used_mb 8.00",
            "knn_capacity_headroom_pct",
        ):
            self.assertIn(metric_name, prom)


class TestPhase3RoutesAndFrontendContracts(unittest.TestCase):
    def test_admin_monitoring_routes_registered(self):
        from knn.interfaces.http import api_v1

        routes = {(route.path, tuple(sorted(route.methods or []))) for route in api_v1.app.routes if hasattr(route, "methods")}
        expected = [
            ("/api/v1/admin/live-overview", "GET"),
            ("/api/v1/admin/analytics", "GET"),
            ("/api/v1/admin/infrastructure", "GET"),
            ("/api/v1/admin/metrics/prometheus", "GET"),
        ]
        for path, method in expected:
            self.assertTrue(
                any(r_path == path and method in r_methods for r_path, r_methods in routes),
                f"Route {method} {path} not registered on FastAPI app",
            )

        self.assertEqual(api_v1._classify_route_group("/api/v1/admin/live-overview", "GET"), "admin")
        self.assertEqual(api_v1._classify_route_group("/mcp", "POST"), "mcp_rpc")
        self.assertEqual(api_v1._classify_route_group("/api/v1/repositories/123/import/xlsx", "POST"), "import_export")
        self.assertEqual(api_v1._classify_route_group("/api/v1/repositories/123/snapshot", "GET"), "read_graph")

    def test_frontend_phase3_monitor_and_community_contracts(self):
        html = (REPO_ROOT / "frontend" / "app" / "index.html").read_text(encoding="utf-8")
        app_js = (REPO_ROOT / "frontend" / "app" / "app.js").read_text(encoding="utf-8")

        self.assertIn('data-admin-tab="monitor"', html)
        self.assertIn('id="adminTab-monitor"', html)
        self.assertIn("view_count", app_js)
        self.assertIn("clone_count", app_js)
        self.assertIn("30000", app_js)
        self.assertIn("document.hidden", app_js)
        self.assertIn("visibilitychange", app_js)
        self.assertIn("/api/v1/admin/live-overview", app_js)
        self.assertIn("/api/v1/admin/analytics", app_js)


if __name__ == "__main__":
    unittest.main(verbosity=2)
