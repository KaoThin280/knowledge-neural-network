"""Community module: repository votes, app reviews, moderation reports, and view preferences."""

from __future__ import annotations

import json

from knn.core.audit import write_audit
from knn.core.errors import AppError
from knn.core.normalization import parse_uuid, validate_text
from knn.infrastructure.cache.redis_cache import cache
from knn.modules.repositories.service import get_repo_for_read


def _get_public_repo(conn, repo_id: str) -> dict:
    rid = parse_uuid(repo_id, "Repository ID")
    row = conn.execute(
        "SELECT id::text, owner_id::text, visibility FROM repositories WHERE id = %s",
        (rid,),
    ).fetchone()
    if row is None or row["visibility"] != "public":
        raise AppError(404, "not_found", "Không tìm thấy kho tri thức công khai.")
    return dict(row)


def get_repo_votes(conn, actor: dict | None, repo_id: str) -> dict:
    repo = get_repo_for_read(conn, repo_id, actor)
    rid = repo["id"]
    counts = conn.execute(
        """
        SELECT count(*) AS upvotes
        FROM repository_votes
        WHERE repository_id = %s AND value = 1
        """,
        (rid,),
    ).fetchone()
    upvotes = int(counts["upvotes"])

    my_vote: int | None = None
    if actor is not None:
        mine = conn.execute(
            "SELECT value FROM repository_votes WHERE user_id = %s AND repository_id = %s",
            (actor["id"], rid),
        ).fetchone()
        if mine is not None:
            my_vote = int(mine["value"])

    return {
        "repository_id": rid,
        "upvotes": upvotes,
        "upvoted": my_vote == 1,
        "my_vote": my_vote,
    }


def vote_repository(conn, actor: dict, repo_id: str, value: object = 1) -> dict:
    if value is None:
        value = 1
    if type(value) is not int or value != 1:
        raise AppError(400, "validation_error", "Hệ thống chỉ hỗ trợ bình chọn ủng hộ (upvote = 1).")
    repo = _get_public_repo(conn, repo_id)
    if repo["owner_id"] == actor["id"]:
        raise AppError(403, "forbidden", "Không thể tự bình chọn kho tri thức của chính mình.")

    conn.execute(
        """
        INSERT INTO repository_votes (user_id, repository_id, value)
        VALUES (%s, %s, 1)
        ON CONFLICT (user_id, repository_id)
        DO UPDATE SET value = 1, updated_at = now()
        """,
        (actor["id"], repo["id"]),
    )
    cache.delete_prefix("knn:community:")
    return get_repo_votes(conn, actor, repo["id"])


def remove_vote(conn, actor: dict, repo_id: str) -> dict:
    repo = get_repo_for_read(conn, repo_id, actor)
    conn.execute(
        "DELETE FROM repository_votes WHERE user_id = %s AND repository_id = %s",
        (actor["id"], repo["id"]),
    )
    cache.delete_prefix("knn:community:")
    return get_repo_votes(conn, actor, repo["id"])


def upsert_app_review(conn, actor: dict, data: dict) -> dict:
    if not isinstance(data, dict):
        raise AppError(400, "validation_error", "Dữ liệu đánh giá không hợp lệ.")
    rating = data.get("rating")
    if type(rating) is not int or rating < 1 or rating > 5:
        raise AppError(400, "validation_error", "Điểm đánh giá phải là số nguyên từ 1 đến 5.")

    raw_comment = data.get("comment")
    comment: str | None = None
    if raw_comment is not None:
        cleaned = validate_text(raw_comment, field_name="Nhận xét", required=False, max_len=1000).strip()
        comment = cleaned or None

    row = conn.execute(
        """
        INSERT INTO app_reviews (user_id, rating, comment)
        VALUES (%s, %s, %s)
        ON CONFLICT (user_id)
        DO UPDATE SET rating = EXCLUDED.rating, comment = EXCLUDED.comment, updated_at = now()
        RETURNING user_id::text, rating, comment, created_at, updated_at
        """,
        (actor["id"], rating, comment),
    ).fetchone()
    profile = conn.execute(
        "SELECT username FROM user_profiles WHERE user_id = %s",
        (actor["id"],),
    ).fetchone()
    result = dict(row)
    result["username"] = profile["username"] if profile else "anonymous"
    return result


def delete_app_review(conn, actor: dict) -> dict:
    row = conn.execute(
        "DELETE FROM app_reviews WHERE user_id = %s RETURNING user_id::text",
        (actor["id"],),
    ).fetchone()
    return {"deleted": row is not None}


def list_app_reviews(conn, limit: int = 50, offset: int = 0) -> dict:
    limit = max(1, min(int(limit), 100))
    offset = max(0, int(offset))
    stats = conn.execute(
        "SELECT count(*) AS total, round(avg(rating)::numeric, 2) AS avg_rating FROM app_reviews"
    ).fetchone()
    total = int(stats["total"])
    avg_rating = float(stats["avg_rating"]) if stats["avg_rating"] is not None else None

    rows = conn.execute(
        """
        SELECT ar.user_id::text, coalesce(p.username, 'anonymous') AS username,
               ar.rating, ar.comment, ar.created_at, ar.updated_at
        FROM app_reviews ar
        LEFT JOIN user_profiles p ON p.user_id = ar.user_id
        ORDER BY ar.updated_at DESC, ar.user_id
        LIMIT %s OFFSET %s
        """,
        (limit, offset),
    ).fetchall()
    return {
        "avg_rating": avg_rating,
        "total": total,
        "items": [dict(row) for row in rows],
    }


def create_report(conn, actor: dict, repo_id: str, data: dict) -> dict:
    if not isinstance(data, dict):
        raise AppError(400, "validation_error", "Dữ liệu báo cáo không hợp lệ.")
    repo = _get_public_repo(conn, repo_id)
    reason = validate_text(data.get("reason"), field_name="Lý do báo cáo", required=True, max_len=1000)

    row = conn.execute(
        """
        INSERT INTO reports (reporter_id, repository_id, reason, status)
        VALUES (%s, %s, %s, 'open')
        RETURNING id::text, reporter_id::text, repository_id::text, reason, status, created_at, updated_at
        """,
        (actor["id"], repo["id"], reason),
    ).fetchone()
    report = dict(row)
    write_audit(
        conn,
        actor_id=actor["id"],
        action="report.create",
        resource_type="repository",
        resource_id=repo["id"],
        source="web",
        result="success",
        request_id=str(data.get("request_id", "")),
        metadata={"report_id": report["id"]},
    )
    return report


def get_view_preferences(conn, actor: dict, repo_id: str) -> dict:
    repo = get_repo_for_read(conn, repo_id, actor)
    row = conn.execute(
        """
        SELECT user_id::text, repository_id::text, view_mode, float_settings, layout_json
        FROM user_view_preferences
        WHERE user_id = %s AND repository_id = %s
        """,
        (actor["id"], repo["id"]),
    ).fetchone()
    if row is None:
        return {
            "user_id": actor["id"],
            "repository_id": repo["id"],
            "view_mode": "3d",
            "float_settings": {},
            "layout_json": {},
        }
    return dict(row)


def update_view_preferences(conn, actor: dict, repo_id: str, data: dict) -> dict:
    if not isinstance(data, dict):
        raise AppError(400, "validation_error", "Dữ liệu tùy chọn hiển thị không hợp lệ.")
    current = get_view_preferences(conn, actor, repo_id)

    view_mode = data.get("view_mode", current["view_mode"])
    if view_mode not in ("2d", "3d"):
        raise AppError(400, "validation_error", "Chế độ hiển thị phải là 2d hoặc 3d.")

    float_settings = data.get("float_settings", current["float_settings"])
    if not isinstance(float_settings, dict):
        raise AppError(400, "validation_error", "float_settings phải là một đối tượng JSON.")

    layout_json = data.get("layout_json", current["layout_json"])
    if not isinstance(layout_json, dict):
        raise AppError(400, "validation_error", "layout_json phải là một đối tượng JSON.")

    row = conn.execute(
        """
        INSERT INTO user_view_preferences (
            user_id, repository_id, view_mode, float_settings, layout_json
        )
        VALUES (%s, %s, %s, %s::jsonb, %s::jsonb)
        ON CONFLICT (user_id, repository_id)
        DO UPDATE SET
            view_mode = EXCLUDED.view_mode,
            float_settings = EXCLUDED.float_settings,
            layout_json = EXCLUDED.layout_json
        RETURNING user_id::text, repository_id::text, view_mode, float_settings, layout_json
        """,
        (
            actor["id"],
            current["repository_id"],
            view_mode,
            json.dumps(float_settings, default=str),
            json.dumps(layout_json, default=str),
        ),
    ).fetchone()
    return dict(row)
