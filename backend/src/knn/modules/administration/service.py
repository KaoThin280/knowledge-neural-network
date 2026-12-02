"""Administration module: daily statistics snapshots, live monitoring, analytics, user & report management."""

from knn.core.errors import AppError
from knn.core.normalization import parse_uuid
from knn.infrastructure.cache.redis_cache import cache
from knn.modules.administration import monitoring
from knn.modules.repositories.service import create_repo

_VALID_REPORT_STATUSES = ("open", "reviewing", "resolved", "dismissed")
_ANALYTICS_RANGE_HOURS = {"24h": 24, "7d": 168, "30d": 720}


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


def get_live_overview(conn, actor: dict) -> dict:
    """Return real-time presence, traffic, infrastructure health, capacity, alerts, and totals for Admin 30s refresh."""
    _require_admin(actor)
    metrics = monitoring.collect_system_metrics(conn)
    alerts = monitoring.evaluate_alerts(metrics)
    totals_row = conn.execute(
        """
        SELECT (SELECT count(*) FROM users) AS total_users,
               (SELECT count(*) FROM repositories) AS total_repositories,
               (SELECT count(*) FROM repositories WHERE visibility = 'public') AS public_repositories,
               (SELECT count(*) FROM nodes) AS total_nodes,
               (SELECT count(*) FROM edges) AS total_edges,
               (SELECT count(*) FROM reports WHERE status = 'open') AS open_reports
        """
    ).fetchone()
    totals = {k: int(v or 0) for k, v in dict(totals_row).items()} if totals_row else {}
    return {
        "sampled_at": metrics["sampled_at"],
        "online": metrics["online"],
        "traffic": metrics["traffic"],
        "infrastructure": {
            "host": metrics["host"],
            "postgres": metrics["postgres"],
            "redis": metrics["redis"],
            "docker": metrics.get("docker") or {"available": False, "containers": [], "summary": {}},
        },
        "capacity": metrics["capacity"],
        "active_alerts": alerts,
        "totals": totals,
    }


def get_analytics(conn, actor: dict, *, range_key: str = "7d") -> dict:
    """Return product & AI/MCP usage analytics for 24h, 7d, or 30d range."""
    _require_admin(actor)
    key = (range_key or "7d").strip().lower()
    if key not in _ANALYTICS_RANGE_HOURS:
        raise AppError(400, "validation_error", "Khoảng thời gian thống kê phải là 24h, 7d hoặc 30d.")
    hours = _ANALYTICS_RANGE_HOURS[key]
    days = max(1, hours // 24)

    eng_row = conn.execute(
        """
        SELECT count(DISTINCT actor_id) FILTER (WHERE created_at >= now() - interval '1 day') AS dau,
               count(DISTINCT actor_id) FILTER (WHERE created_at >= now() - interval '7 days') AS wau,
               count(DISTINCT actor_id) FILTER (WHERE created_at >= now() - interval '30 days') AS mau
        FROM audit_logs
        WHERE actor_id IS NOT NULL AND created_at >= now() - interval '30 days'
        """
    ).fetchone()
    engagement = {
        "dau": int(eng_row["dau"] or 0) if eng_row else 0,
        "wau": int(eng_row["wau"] or 0) if eng_row else 0,
        "mau": int(eng_row["mau"] or 0) if eng_row else 0,
    }

    funnel_row = conn.execute(
        """
        SELECT count(*) AS signups,
               count(*) FILTER (WHERE email_verified_at IS NOT NULL) AS verified
        FROM users
        WHERE created_at >= now() - make_interval(hours => %s)
        """,
        (hours,),
    ).fetchone()
    signups = int(funnel_row["signups"] or 0) if funnel_row else 0
    verified = int(funnel_row["verified"] or 0) if funnel_row else 0
    funnel = {
        "signups": signups,
        "verified": verified,
        "verify_rate_pct": round((verified / signups) * 100.0, 1) if signups > 0 else 0.0,
    }

    top_repos = [
        {
            "id": r["id"],
            "name": r["name"],
            "view_count": int(r["view_count"] or 0),
            "clone_count": int(r["clone_count"] or 0),
            "upvotes": int(r["upvotes"] or 0),
            "node_count": int(r["node_count"] or 0),
        }
        for r in conn.execute(
            """
            SELECT r.id::text, r.name,
                   COALESCE(r.view_count, 0) AS view_count,
                   COALESCE(r.clone_count, 0) AS clone_count,
                   (SELECT count(*) FROM repository_votes v WHERE v.repository_id = r.id AND v.value = 1) AS upvotes,
                   (SELECT count(*) FROM nodes n WHERE n.repository_id = r.id) AS node_count
            FROM repositories r
            WHERE r.visibility = 'public'
            ORDER BY r.view_count DESC, r.clone_count DESC, upvotes DESC, r.created_at DESC
            LIMIT 10
            """
        ).fetchall()
    ]

    ai_by_model = [
        {
            "model_key": r["model_key"],
            "questions": int(r["questions"] or 0),
            "total_tokens": int(r["total_tokens"] or 0),
            "total_cost_credits": float(r["total_cost_credits"] or 0.0),
        }
        for r in conn.execute(
            """
            SELECT model_key,
                   COALESCE(sum(question_count), 0) AS questions,
                   COALESCE(sum(total_tokens), 0) AS total_tokens,
                   COALESCE(sum(total_cost_credits), 0) AS total_cost_credits
            FROM ai_daily_usage
            WHERE usage_date >= (now() AT TIME ZONE 'UTC')::date - (%s::int - 1)
            GROUP BY model_key
            ORDER BY questions DESC, model_key ASC
            """,
            (days,),
        ).fetchall()
    ]

    mcp_by_tool = [
        {"tool": r["tool"], "calls": int(r["calls"] or 0)}
        for r in conn.execute(
            """
            SELECT replace(action, 'mcp.tool.', '') AS tool,
                   count(*) AS calls
            FROM audit_logs
            WHERE action LIKE 'mcp.tool.%%'
              AND created_at >= now() - make_interval(hours => %s)
            GROUP BY 1
            ORDER BY calls DESC, tool ASC
            LIMIT 20
            """,
            (hours,),
        ).fetchall()
    ]

    prop_row = conn.execute(
        """
        SELECT count(*) FILTER (WHERE status = 'draft') AS draft,
               count(*) FILTER (WHERE status = 'applied') AS applied,
               count(*) FILTER (WHERE status = 'rejected') AS rejected
        FROM change_proposals
        WHERE created_at >= now() - make_interval(hours => %s)
        """,
        (hours,),
    ).fetchone()
    draft_c = int(prop_row["draft"] or 0) if prop_row else 0
    applied_c = int(prop_row["applied"] or 0) if prop_row else 0
    rejected_c = int(prop_row["rejected"] or 0) if prop_row else 0
    decided = applied_c + rejected_c
    proposal_stats = {
        "draft": draft_c,
        "applied": applied_c,
        "rejected": rejected_c,
        "approve_rate_pct": round((applied_c / decided) * 100.0, 1) if decided > 0 else 0.0,
    }

    hourly_rollups = [
        dict(r)
        for r in conn.execute(
            """
            SELECT bucket_hour, active_users, active_guests, new_users, verified_users,
                   total_requests, error_4xx, error_5xx, ai_questions, ai_tokens,
                   mcp_calls, repo_views
            FROM analytics_hourly_rollups
            WHERE bucket_hour >= now() - make_interval(hours => %s)
            ORDER BY bucket_hour ASC
            """,
            (hours,),
        ).fetchall()
    ]

    return {
        "range": key,
        "engagement": engagement,
        "funnel": funnel,
        "top_public_repos": top_repos,
        "ai_usage_by_model": ai_by_model,
        "mcp_usage_by_tool": mcp_by_tool,
        "proposal_stats": proposal_stats,
        "hourly_rollups": hourly_rollups,
    }


def get_infrastructure_history(conn, actor: dict, *, hours: int = 24) -> dict:
    """Return live infrastructure snapshot plus sampled history from infra_metrics_samples."""
    _require_admin(actor)
    clamped_hours = max(1, min(int(hours), 168))
    live = monitoring.collect_system_metrics(conn)
    samples = [
        dict(r)
        for r in conn.execute(
            """
            SELECT sampled_at, cpu_pct, api_cpu_pct, ram_pct, api_ram_mb, disk_pct,
                   net_in_kbps, net_out_kbps, db_pool_size, db_pool_available,
                   db_pool_waiting, db_active_conns, db_cache_hit_pct, db_size_mb,
                   redis_used_mb, redis_evicted_keys, redis_hit_pct,
                   rps, p95_latency_ms, error_5xx_pct
            FROM infra_metrics_samples
            WHERE sampled_at >= now() - make_interval(hours => %s)
            ORDER BY sampled_at ASC
            """,
            (clamped_hours,),
        ).fetchall()
    ]
    return {
        "hours": clamped_hours,
        "live": live,
        "capacity": live["capacity"],
        "samples": samples,
    }


def get_prometheus_metrics(conn, actor: dict) -> str:
    """Return Prometheus/OpenMetrics text exposition for system administrators."""
    _require_admin(actor)
    metrics = monitoring.collect_system_metrics(conn)
    return monitoring.format_prometheus_metrics(metrics)
