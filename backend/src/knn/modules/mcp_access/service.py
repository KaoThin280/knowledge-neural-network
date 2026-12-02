"""MCP access control module: scoped authorizations, JWT issuance, revocation, and token resolution."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json

import jwt

from knn.core.config import settings
from knn.core.errors import AppError
from knn.core.normalization import parse_uuid, validate_text
from knn.modules.repositories.service import get_repo_for_read, get_repo_for_write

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


VALID_SCOPES = frozenset(
    {"repository:read", "node:read", "graph:read", "proposal:create", "graph:write", "repository:write"}
)
WRITE_SCOPES = frozenset({"proposal:create", "graph:write", "repository:write"})
VALID_APPROVAL_MODES = frozenset({"review", "auto"})


def _validate_approval_mode(raw: object, *, default: str = "review") -> str:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return default
    if not isinstance(raw, str):
        raise AppError(400, "validation_error", "approval_mode phải là 'review' hoặc 'auto'.")
    mode = raw.strip().lower()
    if mode not in VALID_APPROVAL_MODES:
        raise AppError(400, "validation_error", "approval_mode phải là 'review' hoặc 'auto'.")
    return mode


def _validate_scopes(raw: object) -> list[str]:
    if not isinstance(raw, list) or not raw:
        raise AppError(400, "validation_error", "Danh sách scopes phải là mảng không rỗng.")
    scopes: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, str) or item not in VALID_SCOPES:
            raise AppError(
                400,
                "validation_error",
                f"Scope không hợp lệ: {item!r}. Hỗ trợ: {', '.join(sorted(VALID_SCOPES))}.",
            )
        if item not in seen:
            seen.add(item)
            scopes.append(item)
    return scopes


def _validate_expires_days(raw: object) -> int:
    if raw is None:
        return 30
    if type(raw) is not int or raw < 1 or raw > 365:
        raise AppError(400, "validation_error", "expires_days phải là số nguyên từ 1 đến 365.")
    return raw


def _auth_dto(row: dict) -> dict:
    item = dict(row)
    item["scopes"] = list(item.get("scopes") or [])
    item["approval_mode"] = item.get("approval_mode") or "review"
    now = datetime.now(timezone.utc)
    item["active"] = item.get("revoked_at") is None and item["expires_at"] > now
    return item


def create_authorization(conn, actor: dict, data: dict, *, request_id: str = "") -> dict:
    if not isinstance(data, dict):
        raise AppError(400, "validation_error", "Dữ liệu ủy quyền MCP không hợp lệ.")
    raw_rid = data.get("repository_id")
    is_account_level = raw_rid is None or (
        isinstance(raw_rid, str) and raw_rid.strip().lower() in {"", "auto"}
    )
    client_id = validate_text(data.get("client_id"), field_name="Client ID", required=True, max_len=120)
    scopes = _validate_scopes(data.get("scopes"))
    expires_days = _validate_expires_days(data.get("expires_days"))
    approval_mode = _validate_approval_mode(data.get("approval_mode"), default="review")

    if is_account_level:
        if approval_mode == "auto" and "graph:write" not in scopes:
            scopes.append("graph:write")
        if "repository:write" not in scopes:
            scopes.append("repository:write")
        repo_id_val: str | None = None
    else:
        rid = parse_uuid(raw_rid, "Repository ID")
        if approval_mode == "auto":
            if "graph:write" not in scopes:
                scopes.append("graph:write")
            repo = get_repo_for_write(conn, rid, actor)
        elif any(scope in WRITE_SCOPES for scope in scopes):
            repo = get_repo_for_write(conn, rid, actor)
        else:
            repo = get_repo_for_read(conn, rid, actor)
        repo_id_val = repo["id"]

    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(days=expires_days)

    row = conn.execute(
        """
        INSERT INTO mcp_authorizations (user_id, repository_id, client_id, scopes, approval_mode, expires_at)
        VALUES (%s, %s, %s, %s, %s, %s)
        RETURNING id::text, user_id::text, repository_id::text, client_id, scopes, approval_mode,
                  created_at, expires_at, revoked_at
        """,
        (actor["id"], repo_id_val, client_id, scopes, approval_mode, expires_at),
    ).fetchone()
    authorization = _auth_dto(row)

    token_payload = {
        "typ": "mcp",
        "aid": authorization["id"],
        "sub": actor["id"],
        "rid": repo_id_val,
        "scopes": scopes,
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    mcp_token = jwt.encode(token_payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)

    write_audit(
        conn,
        actor_id=actor["id"],
        action="mcp.authorize",
        resource_type="mcp_authorization",
        resource_id=authorization["id"],
        source="mcp",
        result="success",
        request_id=request_id,
        metadata={
            "repository_id": repo_id_val,
            "client_id": client_id,
            "scopes": scopes,
            "approval_mode": approval_mode,
            "expires_days": expires_days,
        },
    )

    return {
        "authorization": authorization,
        "mcp_token": mcp_token,
    }


def list_authorizations(conn, actor: dict) -> list[dict]:
    rows = conn.execute(
        """
        SELECT a.id::text, a.user_id::text, a.repository_id::text, a.client_id, a.scopes,
               a.approval_mode, a.created_at, a.expires_at, a.revoked_at,
               COALESCE(r.name, 'Tự động (Cho phép Agent tạo/chọn kho)') AS repository_name
        FROM mcp_authorizations a
        LEFT JOIN repositories r ON r.id = a.repository_id
        WHERE a.user_id = %s
        ORDER BY a.created_at DESC, a.id DESC
        """,
        (actor["id"],),
    ).fetchall()
    return [_auth_dto(r) for r in rows]


def bind_authorization_repository(conn, authorization_id: str | None, repo_id: str) -> None:
    """Bind an account-level (NULL repository_id) authorization to a newly created repository."""
    if not authorization_id or not repo_id:
        return
    aid = parse_uuid(authorization_id, "Authorization ID")
    rid = parse_uuid(repo_id, "Repository ID")
    conn.execute(
        """
        UPDATE mcp_authorizations
        SET repository_id = %s
        WHERE id = %s AND repository_id IS NULL
        """,
        (rid, aid),
    )


def update_authorization(conn, actor: dict, auth_id: str, data: dict, *, request_id: str = "") -> dict:
    """Hot-toggle approval_mode ('review' <-> 'auto') on an active authorization without changing its JWT."""
    aid = parse_uuid(auth_id, "Authorization ID")
    if not isinstance(data, dict) or "approval_mode" not in data:
        raise AppError(400, "validation_error", "Cần cung cấp approval_mode ('review' hoặc 'auto').")
    next_mode = _validate_approval_mode(data.get("approval_mode"))

    row = conn.execute(
        """
        SELECT id::text, user_id::text, repository_id::text, client_id, scopes, approval_mode,
               created_at, expires_at, revoked_at
        FROM mcp_authorizations
        WHERE id = %s AND user_id = %s
        FOR UPDATE
        """,
        (aid, actor["id"]),
    ).fetchone()
    if row is None:
        raise AppError(404, "not_found", "Không tìm thấy ủy quyền MCP.")
    if row["revoked_at"] is not None or row["expires_at"] <= datetime.now(timezone.utc):
        raise AppError(409, "conflict", "Không thể cập nhật ủy quyền MCP đã hết hạn hoặc bị thu hồi.")

    scopes = list(row["scopes"] or [])
    if next_mode == "auto":
        if row["repository_id"] is not None:
            get_repo_for_write(conn, row["repository_id"], actor)
        if "graph:write" not in scopes:
            scopes.append("graph:write")
        if row["repository_id"] is None and "repository:write" not in scopes:
            scopes.append("repository:write")
    else:
        scopes = [s for s in scopes if s != "graph:write"]
        if not scopes:
            scopes = ["proposal:create"]

    updated = conn.execute(
        """
        UPDATE mcp_authorizations
        SET approval_mode = %s, scopes = %s
        WHERE id = %s
        RETURNING id::text, user_id::text, repository_id::text, client_id, scopes, approval_mode,
                  created_at, expires_at, revoked_at
        """,
        (next_mode, scopes, aid),
    ).fetchone()
    authorization = _auth_dto(updated)

    write_audit(
        conn,
        actor_id=actor["id"],
        action="mcp.update_authorization",
        resource_type="mcp_authorization",
        resource_id=aid,
        source="mcp",
        result="success",
        request_id=request_id,
        metadata={
            "repository_id": authorization["repository_id"],
            "client_id": authorization["client_id"],
            "previous_approval_mode": row["approval_mode"],
            "approval_mode": next_mode,
            "scopes": scopes,
        },
    )
    return authorization


def revoke_authorization(conn, actor: dict, auth_id: str, *, request_id: str = "") -> dict:
    aid = parse_uuid(auth_id, "Authorization ID")
    row = conn.execute(
        """
        SELECT id::text, user_id::text, repository_id::text, client_id, scopes, approval_mode,
               created_at, expires_at, revoked_at
        FROM mcp_authorizations
        WHERE id = %s AND user_id = %s
        FOR UPDATE
        """,
        (aid, actor["id"]),
    ).fetchone()
    if row is None:
        raise AppError(404, "not_found", "Không tìm thấy ủy quyền MCP.")

    updated = conn.execute(
        """
        UPDATE mcp_authorizations
        SET revoked_at = coalesce(revoked_at, now())
        WHERE id = %s
        RETURNING id::text, user_id::text, repository_id::text, client_id, scopes, approval_mode,
                  created_at, expires_at, revoked_at
        """,
        (aid,),
    ).fetchone()
    authorization = _auth_dto(updated)

    write_audit(
        conn,
        actor_id=actor["id"],
        action="mcp.revoke",
        resource_type="mcp_authorization",
        resource_id=aid,
        source="mcp",
        result="success",
        request_id=request_id,
        metadata={"repository_id": authorization["repository_id"], "client_id": authorization["client_id"]},
    )
    return authorization


def resolve_mcp_context(conn, bearer_token: str) -> dict:
    raw = (bearer_token or "").strip()
    if raw.lower().startswith("bearer "):
        raw = raw[7:].strip()
    if not raw:
        raise AppError(401, "unauthorized", "Thiếu MCP token xác thực.")

    try:
        payload = jwt.decode(raw, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    except jwt.ExpiredSignatureError:
        raise AppError(401, "unauthorized", "MCP token đã hết hạn.") from None
    except jwt.InvalidTokenError:
        raise AppError(401, "unauthorized", "MCP token không hợp lệ.") from None

    if (
        payload.get("typ") != "mcp"
        or not payload.get("aid")
        or not payload.get("sub")
    ):
        raise AppError(401, "unauthorized", "MCP token không hợp lệ.")

    try:
        aid = parse_uuid(payload["aid"], "Authorization ID")
    except AppError:
        raise AppError(401, "unauthorized", "MCP token không hợp lệ.") from None

    auth_row = conn.execute(
        """
        SELECT id::text, user_id::text, repository_id::text, client_id, scopes, approval_mode,
               expires_at, revoked_at
        FROM mcp_authorizations
        WHERE id = %s
        """,
        (aid,),
    ).fetchone()
    if auth_row is None:
        raise AppError(401, "unauthorized", "Ủy quyền MCP không tồn tại.")
    if auth_row["revoked_at"] is not None:
        raise AppError(401, "unauthorized", "Ủy quyền MCP đã bị thu hồi.")
    if auth_row["expires_at"] <= datetime.now(timezone.utc):
        raise AppError(401, "unauthorized", "Ủy quyền MCP đã hết hạn.")
    if auth_row["user_id"] != str(payload["sub"]):
        raise AppError(401, "unauthorized", "MCP token không khớp với ủy quyền.")
    token_rid = payload.get("rid")
    if token_rid is not None and auth_row["repository_id"] is not None and auth_row["repository_id"] != str(token_rid):
        raise AppError(401, "unauthorized", "MCP token không khớp với ủy quyền.")

    user_row = conn.execute(
        """
        SELECT u.id::text, u.email, u.role, u.status,
               p.username, p.gender, p.bio, p.gender_public
        FROM users u
        LEFT JOIN user_profiles p ON p.user_id = u.id
        WHERE u.id = %s
        """,
        (auth_row["user_id"],),
    ).fetchone()
    if user_row is None or user_row["status"] != "active":
        raise AppError(401, "unauthorized", "Tài khoản liên kết với MCP token không hoạt động.")

    actor = {
        "id": str(user_row["id"]),
        "email": user_row["email"],
        "role": user_row["role"],
        "status": user_row["status"],
        "username": user_row.get("username") or user_row["email"].split("@")[0],
        "gender": user_row.get("gender"),
        "bio": user_row.get("bio") or "",
        "gender_public": bool(user_row.get("gender_public", False)),
    }

    bound_repository_id = auth_row["repository_id"]
    effective_repository_id = bound_repository_id
    if effective_repository_id is None:
        latest_repo = conn.execute(
            """
            SELECT id::text
            FROM repositories
            WHERE owner_id = %s
            ORDER BY updated_at DESC, created_at DESC, id DESC
            LIMIT 1
            """,
            (auth_row["user_id"],),
        ).fetchone()
        effective_repository_id = latest_repo["id"] if latest_repo else None

    return {
        "actor": actor,
        "authorization_id": auth_row["id"],
        "repository_id": effective_repository_id,
        "bound_repository_id": bound_repository_id,
        "scopes": set(auth_row["scopes"] or []),
        "approval_mode": auth_row.get("approval_mode") or "review",
        "client_id": auth_row["client_id"],
    }
