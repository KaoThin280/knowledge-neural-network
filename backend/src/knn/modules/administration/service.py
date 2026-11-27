"""Administration module: daily statistics snapshots, user status management, and sample repos."""

from knn.core.errors import AppError
from knn.core.normalization import parse_uuid
from knn.infrastructure.cache.redis_cache import cache
from knn.modules.repositories.service import create_repo

_VALID_REPORT_STATUSES = ("open", "reviewing", "resolved", "dismissed")


def _require_admin(actor: dict) -> None:
    if actor.get("role") not in ("admin", "system_admin"):
        raise AppError(403, "forbidden", "Chỉ tài khoản quản trị mới có quyền truy cập.")


def get_statistics(conn, actor: dict) -> dict:
    _require_admin(actor)
    snapshots = [
        dict(row)
        for row in conn.execute(
            "SELECT * FROM admin_statistics ORDER BY bucket_date DESC LIMIT 30"
        ).fetchall()
    ]
    return {"latest": snapshots[0] if snapshots else None, "history": snapshots}


def refresh_statistics(conn, actor: dict) -> dict:
    _require_admin(actor)
    conn.execute("SELECT refresh_admin_statistics()")
    return get_statistics(conn, actor)


def list_users(conn, actor: dict) -> list[dict]:
    _require_admin(actor)
    # Never expose password_hash or private repository contents (spec §16.1).
    rows = conn.execute(
        """
        SELECT u.id::text, u.email, u.role, u.status, u.email_verified_at, u.created_at,
               coalesce(p.username, '') AS username,
               (SELECT count(*) FROM repositories r WHERE r.owner_id = u.id) AS repo_count
        FROM users u
        LEFT JOIN user_profiles p ON p.user_id = u.id
        ORDER BY u.created_at DESC
        """
    ).fetchall()
    return [dict(r) for r in rows]


def update_user(conn, actor: dict, target_user_id: str, data: dict) -> dict:
    _require_admin(actor)
    uid = parse_uuid(target_user_id, "User ID")
    if uid == actor["id"] and data.get("status") == "disabled":
        raise AppError(400, "validation_error", "Không thể tự khóa tài khoản quản trị đang đăng nhập.")
    current = conn.execute("SELECT id::text, role, status FROM users WHERE id = %s FOR UPDATE", (uid,)).fetchone()
    if current is None:
        raise AppError(404, "not_found", "Không tìm thấy tài khoản.")

    status = data.get("status", current["status"])
    role = data.get("role", current["role"])
    if status not in ("active", "disabled", "pending"):
        raise AppError(400, "validation_error", "Trạng thái phải là active, disabled hoặc pending.")
    if role not in ("user", "admin", "system_admin"):
        raise AppError(400, "validation_error", "Vai trò không hợp lệ.")

    conn.execute(
        "UPDATE users SET status = %s, role = %s, updated_at = now() WHERE id = %s",
        (status, role, uid),
    )
    if status == "disabled":
        conn.execute("UPDATE auth_sessions SET revoked_at = now() WHERE user_id = %s AND revoked_at IS NULL", (uid,))
    return {"id": uid, "status": status, "role": role}


def create_sample_repo(conn, actor: dict, data: dict) -> dict:
    _require_admin(actor)
    return create_repo(conn, actor, data, is_sample=True)


def list_reports(conn, actor: dict, *, status: str | None = None) -> list[dict]:
    _require_admin(actor)
    if status is not None:
        if status not in _VALID_REPORT_STATUSES:
            raise AppError(400, "validation_error", "Trạng thái báo cáo phải là open, reviewing, resolved hoặc dismissed.")
        rows = conn.execute(
            """
            SELECT rep.id::text, rep.reporter_id::text, rep.repository_id::text,
                   rep.reason, rep.status, rep.created_at, rep.updated_at,
                   r.name AS repository_name, r.visibility AS repository_visibility,
                   coalesce(p.username, '') AS reporter_username
            FROM reports rep
            JOIN repositories r ON r.id = rep.repository_id
            LEFT JOIN user_profiles p ON p.user_id = rep.reporter_id
            WHERE rep.status = %s
            ORDER BY rep.created_at DESC, rep.id
            """,
            (status,),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT rep.id::text, rep.reporter_id::text, rep.repository_id::text,
                   rep.reason, rep.status, rep.created_at, rep.updated_at,
                   r.name AS repository_name, r.visibility AS repository_visibility,
                   coalesce(p.username, '') AS reporter_username
            FROM reports rep
            JOIN repositories r ON r.id = rep.repository_id
            LEFT JOIN user_profiles p ON p.user_id = rep.reporter_id
            ORDER BY rep.created_at DESC, rep.id
            """
        ).fetchall()
    return [dict(r) for r in rows]


def update_report(conn, actor: dict, report_id: str, data: dict) -> dict:
    _require_admin(actor)
    rid = parse_uuid(report_id, "Report ID")
    current = conn.execute(
        "SELECT id::text, repository_id::text, status FROM reports WHERE id = %s FOR UPDATE",
        (rid,),
    ).fetchone()
    if current is None:
        raise AppError(404, "not_found", "Không tìm thấy báo cáo.")

    status = data.get("status", current["status"])
    if status not in _VALID_REPORT_STATUSES:
        raise AppError(400, "validation_error", "Trạng thái báo cáo phải là open, reviewing, resolved hoặc dismissed.")

    conn.execute(
        "UPDATE reports SET status = %s, updated_at = now() WHERE id = %s",
        (status, rid),
    )
    hide_repository = bool(data.get("hide_repository", False))
    if hide_repository:
        conn.execute(
            "UPDATE repositories SET visibility = 'private', version = version + 1, updated_at = now() WHERE id = %s",
            (current["repository_id"],),
        )
        cache.invalidate_repo(current["repository_id"])

    return {
        "id": rid,
        "repository_id": current["repository_id"],
        "status": status,
        "repository_hidden": hide_repository,
    }


def list_audit_logs(conn, actor: dict, *, limit: int = 100) -> list[dict]:
    _require_admin(actor)
    limit = max(1, min(int(limit), 500))
    rows = conn.execute(
        """
        SELECT al.id::text, al.actor_id::text, al.action, al.resource_type,
               al.resource_id::text, al.source, al.result, al.request_id,
               al.metadata, al.created_at,
               coalesce(p.username, '') AS actor_username
        FROM audit_logs al
        LEFT JOIN user_profiles p ON p.user_id = al.actor_id
        ORDER BY al.created_at DESC, al.id
        LIMIT %s
        """,
        (limit,),
    ).fetchall()
    return [dict(r) for r in rows]


def list_import_jobs(conn, actor: dict, *, limit: int = 100) -> list[dict]:
    _require_admin(actor)
    limit = max(1, min(int(limit), 500))
    rows = conn.execute(
        """
        SELECT ij.id::text, ij.user_id::text, ij.repository_id::text,
               ij.status, ij.error_summary, ij.created_at, ij.updated_at,
               r.name AS repository_name,
               coalesce(p.username, '') AS username
        FROM import_jobs ij
        LEFT JOIN repositories r ON r.id = ij.repository_id
        LEFT JOIN user_profiles p ON p.user_id = ij.user_id
        ORDER BY ij.created_at DESC, ij.id
        LIMIT %s
        """,
        (limit,),
    ).fetchall()
    return [dict(r) for r in rows]
