"""Integration & config security hardening tests for KNN API and Caddy Frontend."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

BACKEND_SRC = Path(__file__).resolve().parents[2] / "src"
if str(BACKEND_SRC) not in sys.path:
    sys.path.insert(0, str(BACKEND_SRC))


def _request(url: str, *, method: str = "GET", body: bytes | None = None, headers: dict[str, str] | None = None):
    req = Request(url, method=method, data=body, headers=headers or {})
    try:
        resp = urlopen(req, timeout=15)
    except HTTPError as err:
        resp = err
    with resp:
        raw = resp.read().decode("utf-8", errors="replace")
        return resp.status, dict(resp.headers.items()), raw


def _header(headers: dict[str, str], name: str) -> str | None:
    target = name.lower()
    for k, v in headers.items():
        if k.lower() == target:
            return v
    return None


class SecurityHardeningTest(unittest.TestCase):
    api_url: str
    frontend_url: str

    def test_01_api_security_and_rate_limit_headers(self):
        status, headers, _ = _request(f"{self.api_url}/api/v1/community/repositories")
        self.assertEqual(status, 200)
        self.assertEqual(_header(headers, "X-Content-Type-Options"), "nosniff")
        self.assertEqual(_header(headers, "X-Frame-Options"), "DENY")
        self.assertEqual(_header(headers, "Referrer-Policy"), "strict-origin-when-cross-origin")
        self.assertTrue(_header(headers, "Permissions-Policy"))
        self.assertTrue(_header(headers, "X-RateLimit-Limit"))
        self.assertIsNotNone(_header(headers, "X-RateLimit-Remaining"))
        self.assertTrue(_header(headers, "X-Request-ID"))

        # Auth routes must include Cache-Control: no-store.
        auth_status, auth_headers, _ = _request(
            f"{self.api_url}/api/v1/auth/oauth/google/login",
            headers={"X-Forwarded-For": "198.51.100.87"},
        )
        self.assertIn(auth_status, (200, 503))
        cache_control = (_header(auth_headers, "Cache-Control") or "").lower()
        self.assertIn("no-store", cache_control)

    def test_02_frontend_caddy_security_headers(self):
        status, headers, _ = _request(f"{self.frontend_url}/")
        self.assertEqual(status, 200)
        csp = _header(headers, "Content-Security-Policy") or ""
        self.assertIn("default-src 'self'", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertEqual(_header(headers, "X-Frame-Options"), "DENY")
        self.assertEqual(_header(headers, "X-Content-Type-Options"), "nosniff")
        self.assertTrue(_header(headers, "Referrer-Policy"))
        self.assertTrue(_header(headers, "Permissions-Policy"))

    def test_03_payload_too_large_413(self):
        # > 512 KB JSON sent to a normal endpoint must be rejected with 413.
        oversized_payload = json.dumps({"email": "a@b.c", "padding": "x" * (520 * 1024)}).encode("utf-8")
        self.assertGreater(len(oversized_payload), 524288)
        status, _, raw = _request(
            f"{self.api_url}/api/v1/auth/login",
            method="POST",
            body=oversized_payload,
            headers={
                "Content-Type": "application/json",
                "X-Forwarded-For": "198.51.100.88",
            },
        )
        self.assertEqual(status, 413, f"Expected 413, got {status}: {raw[:300]}")
        parsed = json.loads(raw)
        self.assertEqual(parsed.get("code"), "payload_too_large")
        self.assertTrue(parsed.get("error"))

    def test_04_auth_rate_limit_429_with_retry_after(self):
        # Dedicated synthetic IP so we never pollute 127.0.0.1 rate-limit quota.
        synthetic_headers = {"X-Forwarded-For": "198.51.100.99"}
        first_status, first_headers, _ = _request(
            f"{self.api_url}/api/v1/auth/oauth/google/login",
            headers=synthetic_headers,
        )
        limit_raw = _header(first_headers, "X-RateLimit-Limit")
        self.assertTrue(limit_raw and limit_raw.isdigit(), f"Missing numeric X-RateLimit-Limit: {limit_raw!r}")
        limit = int(limit_raw)

        got_429 = first_status == 429
        last_headers = first_headers
        last_raw = ""
        if not got_429:
            for _ in range(limit + 3):
                st, hdrs, raw = _request(
                    f"{self.api_url}/api/v1/auth/oauth/google/login",
                    headers=synthetic_headers,
                )
                last_headers = hdrs
                last_raw = raw
                if st == 429:
                    got_429 = True
                    break

        self.assertTrue(got_429, f"Expected 429 after exceeding auth limit ({limit})")
        retry_after = _header(last_headers, "Retry-After")
        self.assertTrue(retry_after and retry_after.isdigit() and int(retry_after) >= 1, f"Bad Retry-After: {retry_after!r}")
        self.assertEqual(_header(last_headers, "X-RateLimit-Remaining"), "0")
        if last_raw:
            parsed = json.loads(last_raw)
            self.assertEqual(parsed.get("code"), "rate_limited")

    def test_05_production_config_disables_docs_and_dev_otp(self):
        from knn.core.config import load_settings

        saved = {
            key: os.environ.get(key)
            for key in ("KNN_ENV", "KNN_DEV_OTP", "KNN_ENABLE_DOCS")
        }
        try:
            os.environ["KNN_ENV"] = "production"
            os.environ["KNN_DEV_OTP"] = "true"
            os.environ.pop("KNN_ENABLE_DOCS", None)
            prod = load_settings()
            self.assertTrue(prod.is_production)
            self.assertFalse(prod.enable_docs)
            self.assertFalse(prod.dev_otp)
        finally:
            for key, val in saved.items():
                if val is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = val


def main() -> int:
    parser = argparse.ArgumentParser(description="Run KNN security hardening integration tests.")
    parser.add_argument("api_url", nargs="?", default="http://127.0.0.1:8000", help="Base URL of KNN API")
    parser.add_argument("frontend_url", nargs="?", default="http://127.0.0.1:3000", help="Base URL of Caddy Frontend")
    args = parser.parse_args()

    SecurityHardeningTest.api_url = args.api_url.rstrip("/")
    SecurityHardeningTest.frontend_url = args.frontend_url.rstrip("/")

    suite = unittest.defaultTestLoader.loadTestsFromTestCase(SecurityHardeningTest)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
