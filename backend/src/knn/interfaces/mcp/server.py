"""MCP JSON-RPC 2.0 server interface for scoped repository reads and BR-17 change proposals."""

from __future__ import annotations

from datetime import date, datetime
import json
from typing import Any

from knn.core.errors import AppError
from knn.core.normalization import normalize_text, parse_uuid
from knn.modules.ai import service as ai_service
from knn.modules.knowledge_graph import service as graph_service
from knn.modules.repositories import service as repo_service

try:
    from knn.core.audit import write_audit
except ImportError:  # pragma: no cover - fallback when audit module is not yet present

    def write_audit(
        conn,
        *,
        actor_id: str | None,
        action: str,
        resource_type: str,
        resource_id: str | None,
        source: str,
        result: str,
        request_id: str = "",
        metadata: dict | None = None,
    ) -> None:
        conn.execute(
            """
            INSERT INTO audit_logs (actor_id, action, resource_type, resource_id, source, result, request_id, metadata)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb)
            """,
            (
                actor_id,
                action,
                resource_type,
                resource_id,
                source,
                result,
                request_id or "",
                json.dumps(metadata or {}, ensure_ascii=False, default=str),
            ),
        )


PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "knn-mcp", "version": "1.1.0"}

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "get_repository",
        "description": "Read metadata for the authorized knowledge repository.",
        "requiredScope": "repository:read",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repository_id": {"type": "string", "description": "Optional repository UUID (must match authorized repo)."},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "search_nodes",
        "description": "Search nodes by name, alias, brief, description, or category in the authorized repository.",
        "requiredScope": "node:read",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repository_id": {"type": "string"},
                "query": {"type": "string", "description": "Search text."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_node",
        "description": "Read a single node's full details (brief, description, aliases, sections, categories, neighbors).",
        "requiredScope": "node:read",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repository_id": {"type": "string"},
                "node_id": {"type": "string", "description": "UUID of the target node."},
                "name": {"type": "string", "description": "Exact node name (used if node_id is omitted)."},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_neighbors",
        "description": "Read a node and its adjacent neighbor nodes and connecting edges.",
        "requiredScope": "graph:read",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repository_id": {"type": "string"},
                "node_id": {"type": "string", "description": "UUID of the center node."},
            },
            "required": ["node_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_graph_context",
        "description": "Read a grounded graph context (repository overview, relevant nodes, categories, and edges).",
        "requiredScope": "graph:read",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repository_id": {"type": "string"},
                "query": {"type": "string", "description": "Optional topic or question to focus context."},
                "max_nodes": {"type": "integer", "minimum": 1, "maximum": 50, "default": 12},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "propose_node",
        "description": "Create a draft change proposal to add a new node (requires owner approval per BR-17).",
        "requiredScope": "proposal:create",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repository_id": {"type": "string"},
                "name": {"type": "string"},
                "brief": {"type": "string"},
                "description": {"type": "string"},
                "aliases": {"type": "array", "items": {"type": "string"}},
                "categories": {"type": "array", "items": {"type": "string"}},
                "neighbors": {"type": "array", "items": {"type": "string"}},
                "sections": {"type": "array", "items": {"type": "object"}},
                "auto_link": {"type": "boolean"},
            },
            "required": ["name"],
            "additionalProperties": False,
        },
    },
    {
        "name": "propose_node_update",
        "description": "Create a draft change proposal to update an existing node (requires owner approval per BR-17).",
        "requiredScope": "proposal:create",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repository_id": {"type": "string"},
                "node_id": {"type": "string"},
                "name": {"type": "string"},
                "brief": {"type": "string"},
                "description": {"type": "string"},
                "aliases": {"type": "array", "items": {"type": "string"}},
                "categories": {"type": "array", "items": {"type": "string"}},
                "neighbors": {"type": "array", "items": {"type": "string"}},
                "sections": {"type": "array", "items": {"type": "object"}},
                "auto_link": {"type": "boolean"},
            },
            "required": ["node_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "propose_edge",
        "description": "Create a draft change proposal to create or remove an edge between two nodes (requires owner approval per BR-17).",
        "requiredScope": "proposal:create",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repository_id": {"type": "string"},
                "source_node_id": {"type": "string"},
                "target_node_id": {"type": "string"},
                "action": {"type": "string", "enum": ["create", "remove"], "default": "create"},
            },
            "required": ["source_node_id", "target_node_id"],
            "additionalProperties": False,
        },
    },
]

_TOOL_SCOPES: dict[str, str] = {tool["name"]: tool["requiredScope"] for tool in TOOL_DEFINITIONS}


def _json_safe(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    return value


def _enforce_repo_scope(mcp_ctx: dict, arguments: dict) -> str:
    authorized_rid = mcp_ctx["repository_id"]
    requested_rid = arguments.get("repository_id")
    if requested_rid is not None and str(requested_rid).strip():
        parsed = parse_uuid(requested_rid, "Repository ID")
        if parsed != authorized_rid:
            raise AppError(403, "forbidden", "MCP token không có quyền truy cập kho tri thức khác.")
    return authorized_rid


def _tool_get_repository(conn, mcp_ctx: dict, rid: str, _args: dict, _request_id: str) -> dict:
    return repo_service.get_repo_for_read(conn, rid, mcp_ctx["actor"])


def _tool_search_nodes(conn, mcp_ctx: dict, rid: str, args: dict, _request_id: str) -> dict:
    snapshot = graph_service.get_snapshot(conn, mcp_ctx["actor"], rid)
    raw_query = args.get("query") or args.get("q") or ""
    if not isinstance(raw_query, str):
        raise AppError(400, "validation_error", "Tham số query phải là chuỗi.")
    limit = args.get("limit", 20)
    if type(limit) is not int or limit < 1:
        limit = 20
    limit = min(limit, 100)

    norm_q = normalize_text(raw_query)
    nodes = snapshot["nodes"]
    if not norm_q:
        matched = nodes[:limit]
    else:
        matched = []
        for node in nodes:
            haystack = " ".join(
                [
                    node.get("name") or "",
                    node.get("brief") or "",
                    node.get("description") or "",
                    *(node.get("aliases") or []),
                    *(node.get("categories") or []),
                ]
            )
            if norm_q in normalize_text(haystack):
                matched.append(node)
                if len(matched) >= limit:
                    break

    return {
        "repository_id": rid,
        "query": raw_query,
        "total": len(matched),
        "nodes": matched,
    }


def _tool_get_node(conn, mcp_ctx: dict, rid: str, args: dict, _request_id: str) -> dict:
    snapshot = graph_service.get_snapshot(conn, mcp_ctx["actor"], rid)
    node_id = args.get("node_id")
    name = args.get("name")
    if node_id:
        nid = parse_uuid(node_id, "Node ID")
        for node in snapshot["nodes"]:
            if node["id"] == nid:
                return node
        raise AppError(404, "not_found", "Không tìm thấy Node trong kho.")
    if isinstance(name, str) and name.strip():
        target = normalize_text(name)
        for node in snapshot["nodes"]:
            if normalize_text(node["name"]) == target:
                return node
        raise AppError(404, "not_found", "Không tìm thấy Node trong kho.")
    raise AppError(400, "validation_error", "Cần cung cấp node_id hoặc name.")


def _tool_get_neighbors(conn, mcp_ctx: dict, rid: str, args: dict, _request_id: str) -> dict:
    nid = parse_uuid(args.get("node_id"), "Node ID")
    snapshot = graph_service.get_snapshot(conn, mcp_ctx["actor"], rid)
    node_map = {n["id"]: n for n in snapshot["nodes"]}
    center = node_map.get(nid)
    if center is None:
        raise AppError(404, "not_found", "Không tìm thấy Node trong kho.")

    neighbor_ids = set(center.get("neighbors") or [])
    neighbors = [node_map[nb_id] for nb_id in center.get("neighbors") or [] if nb_id in node_map]
    edges = [
        e
        for e in snapshot["edges"]
        if (e["node_a_id"] == nid and e["node_b_id"] in neighbor_ids)
        or (e["node_b_id"] == nid and e["node_a_id"] in neighbor_ids)
    ]
    return {
        "repository_id": rid,
        "node": center,
        "neighbors": neighbors,
        "edges": edges,
    }


def _tool_get_graph_context(conn, mcp_ctx: dict, rid: str, args: dict, _request_id: str) -> dict:
    snapshot = graph_service.get_snapshot(conn, mcp_ctx["actor"], rid)
    query = args.get("query") or ""
    if not isinstance(query, str):
        raise AppError(400, "validation_error", "Tham số query phải là chuỗi.")
    max_nodes = args.get("max_nodes", 12)
    if type(max_nodes) is not int or max_nodes < 1:
        max_nodes = 12
    max_nodes = min(max_nodes, 50)

    all_nodes = snapshot["nodes"]
    norm_q = normalize_text(query)
    if norm_q:
        selected = [
            n
            for n in all_nodes
            if norm_q
            in normalize_text(
                " ".join(
                    [
                        n.get("name") or "",
                        n.get("brief") or "",
                        n.get("description") or "",
                        *(n.get("aliases") or []),
                        *(n.get("categories") or []),
                    ]
                )
            )
        ][:max_nodes]
        if not selected:
            selected = all_nodes[:max_nodes]
    else:
        selected = all_nodes[:max_nodes]

    selected_ids = {n["id"] for n in selected}
    edges = [
        e
        for e in snapshot["edges"]
        if e["node_a_id"] in selected_ids and e["node_b_id"] in selected_ids
    ]
    return {
        "repository": snapshot["repository"],
        "categories": snapshot["categories"],
        "home_node_id": snapshot["home_node_id"],
        "total_nodes": len(all_nodes),
        "nodes": selected,
        "edges": edges,
    }


def _tool_propose_node(conn, mcp_ctx: dict, rid: str, args: dict, request_id: str) -> dict:
    payload = {k: v for k, v in args.items() if k != "repository_id"}
    payload["op"] = "create_node"
    return ai_service.create_proposal(
        conn,
        mcp_ctx["actor"],
        rid,
        payload,
        authorization_id=mcp_ctx["authorization_id"],
        source="mcp",
        request_id=request_id,
    )


def _tool_propose_node_update(conn, mcp_ctx: dict, rid: str, args: dict, request_id: str) -> dict:
    payload = {k: v for k, v in args.items() if k != "repository_id"}
    payload["op"] = "update_node"
    return ai_service.create_proposal(
        conn,
        mcp_ctx["actor"],
        rid,
        payload,
        authorization_id=mcp_ctx["authorization_id"],
        source="mcp",
        request_id=request_id,
    )


def _tool_propose_edge(conn, mcp_ctx: dict, rid: str, args: dict, request_id: str) -> dict:
    action = args.get("action", "create")
    if action not in ("create", "remove"):
        raise AppError(400, "validation_error", "Tham số action phải là 'create' hoặc 'remove'.")
    payload = {
        "op": "create_edge" if action == "create" else "remove_edge",
        "source_node_id": args.get("source_node_id") or args.get("node_a_id"),
        "target_node_id": args.get("target_node_id") or args.get("node_b_id"),
    }
    return ai_service.create_proposal(
        conn,
        mcp_ctx["actor"],
        rid,
        payload,
        authorization_id=mcp_ctx["authorization_id"],
        source="mcp",
        request_id=request_id,
    )


_TOOL_HANDLERS = {
    "get_repository": _tool_get_repository,
    "search_nodes": _tool_search_nodes,
    "get_node": _tool_get_node,
    "get_neighbors": _tool_get_neighbors,
    "get_graph_context": _tool_get_graph_context,
    "propose_node": _tool_propose_node,
    "propose_node_update": _tool_propose_node_update,
    "propose_edge": _tool_propose_edge,
}


def handle_mcp_rpc(conn, mcp_ctx: dict, rpc_body: dict, *, request_id: str = "") -> dict:
    if not isinstance(rpc_body, dict):
        raise AppError(400, "validation_error", "JSON-RPC payload phải là đối tượng.")

    rpc_id = rpc_body.get("id")
    method = rpc_body.get("method")
    params = rpc_body.get("params")
    if params is None:
        params = {}
    if not isinstance(method, str) or not method:
        return {
            "jsonrpc": "2.0",
            "id": rpc_id,
            "error": {"code": -32600, "message": "Invalid Request: missing method"},
        }
    if not isinstance(params, dict):
        return {
            "jsonrpc": "2.0",
            "id": rpc_id,
            "error": {"code": -32602, "message": "Invalid params: expected object"},
        }

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": rpc_id,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "serverInfo": SERVER_INFO,
                "capabilities": {"tools": {}},
            },
        }

    if method in ("ping", "notifications/initialized"):
        return {"jsonrpc": "2.0", "id": rpc_id, "result": {}}

    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": rpc_id,
            "result": {"tools": TOOL_DEFINITIONS},
        }

    if method == "tools/call":
        tool_name = params.get("name")
        arguments = params.get("arguments")
        if arguments is None:
            arguments = {}
        if not isinstance(tool_name, str) or tool_name not in _TOOL_HANDLERS:
            raise AppError(404, "not_found", f"Không tìm thấy MCP tool: {tool_name}")
        if not isinstance(arguments, dict):
            raise AppError(400, "validation_error", "Tham số tool phải là đối tượng JSON.")

        required_scope = _TOOL_SCOPES[tool_name]
        granted_scopes = set(mcp_ctx.get("scopes") or ())
        if required_scope not in granted_scopes:
            raise AppError(403, "forbidden", f"Thiếu quyền MCP: {required_scope}.")

        rid = _enforce_repo_scope(mcp_ctx, arguments)
        raw_result = _TOOL_HANDLERS[tool_name](conn, mcp_ctx, rid, arguments, request_id)
        structured = _json_safe(raw_result)

        write_audit(
            conn,
            actor_id=mcp_ctx["actor"]["id"],
            action=f"mcp.tool.{tool_name}",
            resource_type="repository",
            resource_id=rid,
            source="mcp",
            result="success",
            request_id=request_id,
            metadata={
                "authorization_id": mcp_ctx["authorization_id"],
                "client_id": mcp_ctx["client_id"],
                "tool": tool_name,
            },
        )

        return {
            "jsonrpc": "2.0",
            "id": rpc_id,
            "result": {
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(structured, ensure_ascii=False, default=str),
                    }
                ],
                "structuredContent": structured,
            },
        }

    return {
        "jsonrpc": "2.0",
        "id": rpc_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }
