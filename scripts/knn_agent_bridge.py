#!/usr/bin/env python3
"""Compatibility CLI shim delegating to `knn_cli.bridge` (stdio MCP bridge & project scanner)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_CLI_DIR = Path(__file__).resolve().parents[1] / "cli"
if str(_CLI_DIR) not in sys.path:
    sys.path.insert(0, str(_CLI_DIR))

from knn_cli.bridge import (  # noqa: E402
    DEFAULT_MCP_URL,
    build_mcp_headers,
    compute_file_hash,
    detect_git_commit,
    file_symbols,
    python_symbols,
    run_mcp_stdio,
    scan_directory,
)


def stdio(
    *,
    url: str | None = None,
    token: str | None = None,
    timeout: float | None = None,
    profile: str | None = None,
    include_structured: bool | None = None,
) -> int:
    """Forward newline-delimited UTF-8 JSON-RPC to the configured HTTP MCP server."""
    return run_mcp_stdio(
        url=url,
        token=token,
        timeout=timeout,
        profile=profile,
        include_structured=include_structured,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    p_stdio = commands.add_parser("stdio", help="Forward MCP frames to KNN over HTTP")
    p_stdio.add_argument("--url", default=None, help=f"MCP URL (default: $KNN_MCP_URL or {DEFAULT_MCP_URL})")
    p_stdio.add_argument("--token", default=None, help="Bearer token (default: $KNN_MCP_TOKEN)")
    p_stdio.add_argument("--timeout", type=float, default=None, help="HTTP timeout in seconds (default: 60)")
    p_stdio.add_argument("--profile", choices=("compact", "full"), default=None, help="MCP tool profile header")
    p_stdio.add_argument(
        "--structured",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Toggle structuredContent header",
    )

    p_scan = commands.add_parser("scan", help="Write a local project blueprint as JSON")
    p_scan.add_argument("--dir", required=True, type=Path, metavar="PATH")
    p_scan.add_argument("--compact", action="store_true", help="Emit minified single-line JSON")
    p_scan.add_argument("--no-edges", action="store_true", help="Skip structural dependency edges")
    p_scan.add_argument("--no-hashes", action="store_true", help="Skip file_hashes computation")

    args = parser.parse_args(argv)
    if args.command == "stdio":
        try:
            return stdio(
                url=args.url,
                token=args.token,
                timeout=args.timeout,
                profile=args.profile,
                include_structured=args.structured,
            )
        except ValueError as exc:
            parser.exit(2, f"[stdio] {exc}\n")
        except KeyboardInterrupt:
            return 130

    try:
        blueprint = scan_directory(
            args.dir.resolve(strict=True),
            include_edges=not args.no_edges,
            include_hashes=not args.no_hashes,
        )
    except (OSError, ValueError) as exc:
        parser.exit(2, f"[scan] {exc}\n")

    if args.compact:
        encoded = json.dumps(blueprint, ensure_ascii=False, separators=(",", ":"))
    else:
        encoded = json.dumps(blueprint, ensure_ascii=False, indent=2)
    sys.stdout.buffer.write((encoded + "\n").encode("utf-8"))
    return 0


__all__ = [
    "DEFAULT_MCP_URL",
    "build_mcp_headers",
    "compute_file_hash",
    "detect_git_commit",
    "file_symbols",
    "main",
    "python_symbols",
    "run_mcp_stdio",
    "scan_directory",
    "stdio",
]


if __name__ == "__main__":
    raise SystemExit(main())
