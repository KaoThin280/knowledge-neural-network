"""Seed public sample community repositories from schema v1.0 JSON files.

Usage:
    py -3 scripts/seed_community_repos.py
    py -3 scripts/seed_community_repos.py --api-base http://127.0.0.1:8000 --dir backend/data/community_repos
    py -3 scripts/seed_community_repos.py --email admin@knn.local --password <password> --replace

Credentials resolution order (never hardcode production secrets):
    1. CLI arguments: --email / --password
    2. Environment variables: KNN_ADMIN_EMAIL / KNN_ADMIN_PASSWORD
    3. Local repo .env file (if present): KNN_ADMIN_EMAIL / KNN_ADMIN_PASSWORD
    4. Local development bootstrap defaults from .env.example (admin@knn.local / Admin12345!)
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import unicodedata
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_API_BASE = "http://127.0.0.1:8000"
DEFAULT_JSON_DIR = "backend/data/community_repos"
DEFAULT_DEV_ADMIN_EMAIL = "admin@knn.local"
DEFAULT_DEV_ADMIN_PASSWORD = "Admin12345!"


def normalize_name(value: str) -> str:
    text = unicodedata.normalize("NFC", value or "")
    return " ".join(text.strip().split()).casefold()


def load_local_dotenv(env_path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not env_path.is_file():
        return values
    for raw_line in env_path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key:
            values[key] = val
    return values


def resolve_credentials(args_email: str | None, args_password: str | None) -> tuple[str, str]:
    dotenv = load_local_dotenv(REPO_ROOT / ".env")
    email = (
        args_email
        or os.environ.get("KNN_ADMIN_EMAIL")
        or dotenv.get("KNN_ADMIN_EMAIL")
        or DEFAULT_DEV_ADMIN_EMAIL
    ).strip()
    password = (
        args_password
        or os.environ.get("KNN_ADMIN_PASSWORD")
        or dotenv.get("KNN_ADMIN_PASSWORD")
        or DEFAULT_DEV_ADMIN_PASSWORD
    )
    return email, password


class ApiClient:
    def __init__(self, base_url: str, timeout: int = 30) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.token: str | None = None

    def request(self, method: str, path: str, body: dict | None = None) -> tuple[int, dict | list | None]:
        headers = {"Accept": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        data: bytes | None = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"

        req = Request(f"{self.base_url}{path}", method=method, data=data, headers=headers)
        try:
            resp = urlopen(req, timeout=self.timeout)
        except HTTPError as err:
            resp = err
        except URLError as err:
            raise RuntimeError(f"Cannot reach API at {self.base_url}{path}: {err.reason}") from err

        with resp:
            raw = resp.read().decode("utf-8")
            parsed = json.loads(raw) if raw.strip() else None
            return resp.status, parsed

    def login(self, email: str, password: str) -> dict:
        status, payload = self.request("POST", "/api/v1/auth/login", {"email": email, "password": password})
        if status != 200 or not isinstance(payload, dict) or not payload.get("access_token"):
            raise RuntimeError(f"Admin login failed (HTTP {status}): {payload}")
        self.token = payload["access_token"]
        return payload

    def list_admin_repos(self) -> list[dict]:
        status, payload = self.request("GET", "/api/v1/repositories")
        if status != 200 or not isinstance(payload, list):
            raise RuntimeError(f"Failed to list admin repositories (HTTP {status}): {payload}")
        return payload

    def list_public_repos(self) -> list[dict]:
        items: list[dict] = []
        offset = 0
        limit = 100
        while True:
            status, payload = self.request("GET", f"/api/v1/community/repositories?limit={limit}&offset={offset}")
            if status != 200 or not isinstance(payload, dict):
                raise RuntimeError(f"Failed to list community repositories (HTTP {status}): {payload}")
            batch = payload.get("items") or []
            items.extend(batch)
            total = int(payload.get("total") or len(items))
            if not batch or len(items) >= total:
                break
            offset += len(batch)
        return items

    def create_sample_repo(self, name: str, description: str) -> dict:
        status, payload = self.request(
            "POST",
            "/api/v1/admin/sample-repositories",
            {"name": name, "description": description, "visibility": "public"},
        )
        if status != 201 or not isinstance(payload, dict) or not payload.get("id"):
            raise RuntimeError(f"Failed to create sample repository '{name}' (HTTP {status}): {payload}")
        return payload

    def delete_repo(self, repo_id: str, version: int) -> None:
        status, payload = self.request("DELETE", f"/api/v1/repositories/{repo_id}", {"version": version})
        if status != 200:
            raise RuntimeError(f"Failed to delete repository {repo_id} (HTTP {status}): {payload}")

    def import_json(self, repo_id: str, payload: dict, *, dry_run: bool = False) -> tuple[int, dict]:
        suffix = "?dry_run=true" if dry_run else ""
        status, data = self.request("POST", f"/api/v1/repositories/{repo_id}/import{suffix}", payload)
        if not isinstance(data, dict):
            raise RuntimeError(f"Unexpected import response (HTTP {status}): {data}")
        return status, data


def resolve_json_dir(raw_dir: str) -> Path:
    candidate = Path(raw_dir)
    if candidate.is_dir():
        return candidate.resolve()
    from_root = REPO_ROOT / raw_dir
    if from_root.is_dir():
        return from_root.resolve()
    raise FileNotFoundError(f"Community repo JSON directory not found: {raw_dir}")


def print_summary_table(rows: list[dict]) -> None:
    headers = ["Status", "Repository", "Repo ID", "Nodes", "Categories", "Edges"]
    table_rows = [
        [
            row["status"],
            row["name"],
            row["repo_id"],
            str(row["nodes"]),
            str(row["categories"]),
            str(row["edges"]),
        ]
        for row in rows
    ]
    widths = [max(len(h), *(len(r[i]) for r in table_rows)) for i, h in enumerate(headers)]
    sep = "+-" + "-+-".join("-" * w for w in widths) + "-+"
    fmt = "| " + " | ".join(f"{{:<{w}}}" for w in widths) + " |"
    print("\n" + sep)
    print(fmt.format(*headers))
    print(sep)
    for r in table_rows:
        print(fmt.format(*r))
    print(sep)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Seed public sample community repositories from schema v1.0 JSON files."
    )
    parser.add_argument("--api-base", default=DEFAULT_API_BASE, help=f"API base URL (default: {DEFAULT_API_BASE})")
    parser.add_argument(
        "--dir",
        dest="json_dir",
        default=DEFAULT_JSON_DIR,
        help=f"Directory containing *.json community repo files (default: {DEFAULT_JSON_DIR})",
    )
    parser.add_argument(
        "--email",
        default=None,
        help="Admin email (falls back to KNN_ADMIN_EMAIL env, local .env, or local dev default).",
    )
    parser.add_argument(
        "--password",
        default=None,
        help="Admin password (falls back to KNN_ADMIN_PASSWORD env, local .env, or local dev default).",
    )
    parser.add_argument(
        "--replace",
        action="store_true",
        help="Delete and re-import existing public/sample repositories with the same normalized name.",
    )
    args = parser.parse_args()

    json_dir = resolve_json_dir(args.json_dir)
    json_files = sorted(json_dir.glob("*.json"))
    if not json_files:
        print(f"No *.json files found in {json_dir}", file=sys.stderr)
        return 1

    email, password = resolve_credentials(args.email, args.password)
    client = ApiClient(args.api_base)
    print(f"Logging in to {args.api_base} as {email} ...")
    login_data = client.login(email, password)
    role = (login_data.get("user") or {}).get("role", "unknown")
    if role not in ("admin", "system_admin"):
        print(f"Error: account '{email}' has role '{role}', expected 'admin' or 'system_admin'.", file=sys.stderr)
        return 1

    admin_repos = client.list_admin_repos()
    public_repos = client.list_public_repos()

    # Index existing public repos by normalized name; prefer admin_repos entry when available (has editable/version).
    existing_by_norm: dict[str, dict] = {}
    for repo in public_repos:
        existing_by_norm[normalize_name(repo["name"])] = repo
    for repo in admin_repos:
        if repo.get("visibility") == "public":
            existing_by_norm[normalize_name(repo["name"])] = repo

    summary_rows: list[dict] = []

    for json_path in json_files:
        print(f"\nProcessing {json_path.name} ...")
        try:
            payload = json.loads(json_path.read_text(encoding="utf-8-sig"))
        except Exception as exc:
            print(f"ERROR: Invalid JSON in {json_path.name}: {exc}", file=sys.stderr)
            return 1

        repo_meta = payload.get("repository") if isinstance(payload, dict) else None
        if not isinstance(repo_meta, dict) or not str(repo_meta.get("name") or "").strip():
            print(f"ERROR: {json_path.name} is missing repository.name", file=sys.stderr)
            return 1

        repo_name = str(repo_meta["name"]).strip()
        repo_desc = str(repo_meta.get("description") or "").strip()
        norm = normalize_name(repo_name)

        existing = existing_by_norm.get(norm)
        if existing is not None:
            if not args.replace:
                print(
                    f"  SKIP: Public repo '{existing['name']}' already exists "
                    f"(id={existing['id']}, nodes={existing.get('node_count', '?')}). Use --replace to re-import."
                )
                summary_rows.append(
                    {
                        "status": "SKIPPED",
                        "name": existing["name"],
                        "repo_id": existing["id"],
                        "nodes": existing.get("node_count", "-"),
                        "categories": "-",
                        "edges": "-",
                    }
                )
                continue

            if not existing.get("editable") and existing.get("version") is None:
                print(
                    f"ERROR: Existing public repo '{existing['name']}' (id={existing['id']}) "
                    "is not owned/editable by this admin account; cannot --replace.",
                    file=sys.stderr,
                )
                return 1
            print(f"  REPLACE: Deleting existing repo '{existing['name']}' (id={existing['id']}) ...")
            client.delete_repo(existing["id"], int(existing["version"]))

        created = client.create_sample_repo(repo_name, repo_desc)
        repo_id = created["id"]
        repo_version = int(created["version"])
        print(f"  Created sample public repo id={repo_id}")

        try:
            dry_status, dry_res = client.import_json(repo_id, payload, dry_run=True)
            if dry_status != 200 or not dry_res.get("valid"):
                errors = dry_res.get("errors") or [dry_res]
                print(f"ERROR: dry_run validation failed for {json_path.name}:", file=sys.stderr)
                for err in errors:
                    print(f"  - {err}", file=sys.stderr)
                client.delete_repo(repo_id, repo_version)
                return 1

            for warn in dry_res.get("warnings") or []:
                print(f"  WARNING: {warn}")

            imp_status, imp_res = client.import_json(repo_id, payload, dry_run=False)
            if imp_status != 200:
                print(f"ERROR: Import failed for {json_path.name} (HTTP {imp_status}): {imp_res}", file=sys.stderr)
                client.delete_repo(repo_id, repo_version)
                return 1
        except Exception as exc:
            print(f"ERROR: Exception during import of {json_path.name}: {exc}", file=sys.stderr)
            try:
                client.delete_repo(repo_id, repo_version)
            except Exception:
                pass
            return 1

        print(
            f"  IMPORTED: nodes={imp_res['imported_nodes']}, "
            f"categories={imp_res['imported_categories']}, edges={imp_res['imported_edges']}"
        )
        summary_rows.append(
            {
                "status": "IMPORTED",
                "name": repo_name,
                "repo_id": repo_id,
                "nodes": imp_res["imported_nodes"],
                "categories": imp_res["imported_categories"],
                "edges": imp_res["imported_edges"],
            }
        )

    print_summary_table(summary_rows)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
