"""Command-line entry point for `knn` (knn-orbit)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .bridge import DEFAULT_MCP_URL, run_mcp_stdio, scan_directory
from .docker_ctl import (
    dumps_toml,
    init_workspace,
    load_local_config,
    local_config_path,
    logs_stack,
    resolve_workspace,
    set_config_key,
    start_stack,
    status_stack,
    stop_stack,
)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="knn",
        description="Knowledge Neural Network (KNN Orbit) — Local Docker CLI & MCP Bridge",
    )
    parser.add_argument("--version", action="version", version=f"knn-orbit {__version__}")

    subparsers = parser.add_subparsers(dest="command", required=True)

    # knn init
    p_init = subparsers.add_parser("init", help="Initialize local config, DB passwords, and .env")
    p_init.add_argument("--dir", type=Path, default=None, help="Workspace directory (default: current directory)")

    # knn start
    p_start = subparsers.add_parser("start", help="Start the local KNN Docker stack")
    p_start.add_argument("--dir", type=Path, default=None, help="Workspace directory")
    p_start.add_argument("--port", type=int, default=3000, help="Frontend port on 127.0.0.1 (default: 3000)")
    p_start.add_argument("--api-port", type=int, default=8000, help="API/MCP port on 127.0.0.1 (default: 8000)")
    p_start.add_argument("--no-browser", action="store_true", help="Do not open the Web UI in your browser")
    p_start.add_argument("--build", action="store_true", help="Rebuild Docker images before starting")

    # knn stop
    p_stop = subparsers.add_parser("stop", help="Stop the local KNN Docker stack")
    p_stop.add_argument("--dir", type=Path, default=None, help="Workspace directory")

    # knn status
    p_status = subparsers.add_parser("status", help="Show container health, URLs, and active config path")
    p_status.add_argument("--dir", type=Path, default=None, help="Workspace directory")
    p_status.add_argument("--port", type=int, default=3000, help="Frontend port (default: 3000)")
    p_status.add_argument("--api-port", type=int, default=8000, help="API port (default: 8000)")

    # knn logs
    p_logs = subparsers.add_parser("logs", help="Tail Docker Compose service logs")
    p_logs.add_argument("service", nargs="?", default=None, help="Optional service name (api, frontend, db, redis)")
    p_logs.add_argument("--dir", type=Path, default=None, help="Workspace directory")
    p_logs.add_argument("--no-follow", action="store_true", help="Print logs and exit without following")
    p_logs.add_argument("--tail", type=int, default=100, help="Number of lines to show (default: 100)")

    # knn config
    p_config = subparsers.add_parser("config", help="View or update .knn/knn.local.toml")
    cfg_sub = p_config.add_subparsers(dest="config_action", required=True)

    p_cfg_show = cfg_sub.add_parser("show", help="Print active local configuration")
    p_cfg_show.add_argument("--dir", type=Path, default=None, help="Workspace directory")
    p_cfg_show.add_argument("--json", action="store_true", dest="as_json", help="Output as JSON")

    p_cfg_path = cfg_sub.add_parser("path", help="Print the path to .knn/knn.local.toml")
    p_cfg_path.add_argument("--dir", type=Path, default=None, help="Workspace directory")

    p_cfg_set = cfg_sub.add_parser("set", help="Set a dotted key (e.g. limits.max_nodes_per_repo 500)")
    p_cfg_set.add_argument("key", help="Dotted key such as limits.max_nodes_per_repo or mcp.default_approval_mode")
    p_cfg_set.add_argument("value", help="Value to set")
    p_cfg_set.add_argument("--dir", type=Path, default=None, help="Workspace directory")

    # knn mcp
    p_mcp = subparsers.add_parser("mcp", help="Stdio-to-HTTP JSON-RPC 2.0 MCP bridge")
    p_mcp.add_argument("--url", default=None, help=f"MCP HTTP endpoint (default: $KNN_MCP_URL or {DEFAULT_MCP_URL})")
    p_mcp.add_argument("--token", default=None, help="Optional Bearer token (default: $KNN_MCP_TOKEN)")
    p_mcp.add_argument("--timeout", type=float, default=None, help="HTTP timeout in seconds (default: 60)")
    p_mcp.add_argument(
        "--profile",
        choices=("compact", "full"),
        default=None,
        help="MCP tool profile header X-KNN-MCP-Profile (default: $KNN_MCP_PROFILE or server default 'compact')",
    )
    p_mcp.add_argument(
        "--structured",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Toggle structuredContent via X-KNN-MCP-Structured (default: $KNN_MCP_STRUCTURED or profile default)",
    )

    # knn scan
    p_scan = subparsers.add_parser("scan", help="Scan a local project directory into a JSON blueprint")
    p_scan.add_argument("--dir", type=Path, default=Path("."), help="Directory to scan (default: .)")
    p_scan.add_argument("--compact", action="store_true", help="Emit minified single-line JSON")
    p_scan.add_argument("--no-edges", action="store_true", help="Skip structural dependency edge extraction")
    p_scan.add_argument("--no-hashes", action="store_true", help="Skip CRLF-normalized file_hashes computation")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "init":
            workspace = resolve_workspace(args.dir, require_compose=False)
            result = init_workspace(workspace, check_docker_cli=True)
            print(f"Workspace : {result['workspace']}")
            print(f"Config    : {result['config_path']}")
            if result["docker_ok"]:
                print(f"Docker    : OK ({result['docker_info']})")
            else:
                print(f"Docker    : WARNING - {result['docker_info']}", file=sys.stderr)
            for item in result["created"]:
                print(f"  created : {item}")
            for item in result["existing"]:
                print(f"  exists  : {item}")
            return 0 if result["docker_ok"] else 1

        if args.command == "start":
            workspace = resolve_workspace(args.dir, require_compose=True)
            return start_stack(
                workspace,
                frontend_port=args.port,
                api_port=args.api_port,
                build=args.build,
                open_browser=not args.no_browser,
            )

        if args.command == "stop":
            workspace = resolve_workspace(args.dir, require_compose=True)
            return stop_stack(workspace)

        if args.command == "status":
            workspace = resolve_workspace(args.dir, require_compose=True)
            return status_stack(workspace, frontend_port=args.port, api_port=args.api_port)

        if args.command == "logs":
            workspace = resolve_workspace(args.dir, require_compose=True)
            return logs_stack(
                workspace,
                service=args.service,
                follow=not args.no_follow,
                tail=args.tail,
            )

        if args.command == "config":
            workspace = resolve_workspace(args.dir, require_compose=False)
            if args.config_action == "path":
                print(local_config_path(workspace))
                return 0
            if args.config_action == "show":
                _, data = load_local_config(workspace)
                if args.as_json:
                    print(json.dumps(data, ensure_ascii=False, indent=2))
                else:
                    sys.stdout.write(dumps_toml(data))
                return 0
            if args.config_action == "set":
                cfg_path, key, value = set_config_key(workspace, args.key, args.value)
                print(f"Updated {key} = {value!r} in {cfg_path}")
                return 0

        if args.command == "mcp":
            return run_mcp_stdio(
                url=args.url,
                token=args.token,
                timeout=args.timeout,
                profile=args.profile,
                include_structured=args.structured,
            )

        if args.command == "scan":
            blueprint = scan_directory(
                args.dir.resolve(strict=True),
                include_edges=not args.no_edges,
                include_hashes=not args.no_hashes,
            )
            if args.compact:
                encoded = json.dumps(blueprint, ensure_ascii=False, separators=(",", ":"))
            else:
                encoded = json.dumps(blueprint, ensure_ascii=False, indent=2)
            sys.stdout.buffer.write((encoded + "\n").encode("utf-8"))
            return 0

    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"[knn] {exc}", file=sys.stderr)
        return 2

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
