"""Run against the local Caddy frontend with the app stack running."""

import json
import os
import unittest
from urllib.error import HTTPError
from urllib.request import urlopen


BASE = os.getenv("KNN_FRONTEND_URL", "http://127.0.0.1:3000").rstrip("/")


class FrontendHttpTest(unittest.TestCase):
    def test_static_files(self):
        for prefix in ("/", "/assets/"):
            for name in ("app.js", "api.js", "graph.js", "ai_panel.js", "markdown_renderer.js", "account_io.js", "styles.css"):
                with self.subTest(prefix=prefix, name=name), urlopen(BASE + prefix + name, timeout=5) as response:
                    mime = response.headers.get_content_type()
                    if name.endswith(".css"):
                        self.assertEqual(mime, "text/css")
                    else:
                        self.assertIn(mime, {"application/javascript", "text/javascript"})

    def test_missing_module(self):
        for path in ("/missing-module.js", "/assets/missing-module.js"):
            with self.subTest(path=path):
                with self.assertRaises(HTTPError) as error:
                    urlopen(BASE + path, timeout=5)
                self.assertEqual(error.exception.code, 404)

    def test_public_api(self):
        with urlopen(BASE + "/api/v1/community/repositories?limit=1", timeout=5) as response:
            self.assertEqual(response.headers.get_content_type(), "application/json")
            self.assertIn("items", json.load(response))


if __name__ == "__main__":
    unittest.main()
