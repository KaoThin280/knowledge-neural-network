"""Identity module: registration, email OTP, Argon2id login, JWT/refresh sessions, and Google OAuth2."""

from datetime import datetime, timedelta, timezone
import logging
import re
from urllib.parse import urlencode

import httpx
from psycopg.errors import UniqueViolation

from knn.core.config import settings
from knn.core.errors import AppError
from knn.core.normalization import normalize_text, parse_uuid, validate_text
from knn.core.security import (
    create_access_token,
    decode_access_token,
    generate_opaque_token,
    generate_otp_code,
    hash_password,
    hash_secret,
    verify_password,
)
from knn.infrastructure.cache.redis_cache import cache
from knn.infrastructure.email.smtp_mailer import send_otp_email

logger = logging.getLogger(__name__)
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _validate_email(raw: object) -> str:
    email = validate_text(raw, field_name="Email", required=True, max_len=254).lower()
    if not _EMAIL_RE.match(email):
        raise AppError(400, "validation_error", "Email không đúng định dạng.")
    return email


def _validate_password(raw: object) -> str:
    password = validate_text(raw, field_name="Mật khẩu", required=True, max_len=128)
    if len(password) < 8:
        raise AppError(400, "validation_error", "Mật khẩu phải có ít nhất 8 ký tự.")
    return password


def _user_dto(row: dict) -> dict:
    return {
        "id": str(row["id"]),
        "email": row["email"],
        "role": row["role"],
        "status": row["status"],
        "username": row.get("username") or row["email"].split("@")[0],
        "gender": row.get("gender"),
        "bio": row.get("bio") or "",
        "gender_public": bool(row.get("gender_public", False)),
    }


def _fetch_user_by_id(conn, user_id: str) -> dict | None:
    return conn.execute(
        """
        SELECT u.id::text, u.email, u.role, u.status, u.password_hash,
               p.username, p.gender, p.bio, p.gender_public
        FROM users u
        LEFT JOIN user_profiles p ON p.user_id = u.id
        WHERE u.id = %s
        """,
        (user_id,),
    ).fetchone()


def _fetch_user_by_email(conn, email: str) -> dict | None:
    return conn.execute(
        """
        SELECT u.id::text, u.email, u.role, u.status, u.password_hash,
               p.username, p.gender, p.bio, p.gender_public
        FROM users u
        LEFT JOIN user_profiles p ON p.user_id = u.id
        WHERE lower(btrim(u.email)) = %s
        """,
        (email.strip().lower(),),
    ).fetchone()


def _issue_otp(conn, user_id: str, purpose: str, *, to_email: str | None = None) -> str:
    code = generate_otp_code()
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=settings.otp_ttl_minutes)
    conn.execute(
        """
        INSERT INTO email_otps (user_id, purpose, code_hash, expires_at)
        VALUES (%s, %s, %s, %s)
        """,
        (user_id, purpose, hash_secret(code), expires_at),
    )
    if to_email:
        send_otp_email(to_email, code, purpose)
    if settings.dev_otp:
        logger.info("DEV_OTP user_id=%s purpose=%s code=%s", user_id, purpose, code)
    return code


def _verify_otp(conn, user_id: str, purpose: str, otp_code: str) -> None:
    row = conn.execute(
        """
        SELECT id::text, code_hash, attempts, expires_at, consumed_at
        FROM email_otps
        WHERE user_id = %s AND purpose = %s AND consumed_at IS NULL
        ORDER BY created_at DESC LIMIT 1
        FOR UPDATE
        """,
        (user_id, purpose),
    ).fetchone()
    if row is None:
        raise AppError(400, "validation_error", "Mã OTP không tồn tại hoặc đã được sử dụng.")
    if row["expires_at"] < datetime.now(timezone.utc):
        raise AppError(400, "validation_error", "Mã OTP đã hết hạn. Vui lòng yêu cầu mã mới.")
    if row["attempts"] >= settings.otp_max_attempts:
        raise AppError(429, "rate_limited", "Nhập sai OTP quá số lần cho phép. Vui lòng yêu cầu mã mới.")
    if hash_secret(otp_code.strip()) != row["code_hash"]:
        conn.execute("UPDATE email_otps SET attempts = attempts + 1 WHERE id = %s", (row["id"],))
        raise AppError(400, "validation_error", "Mã OTP không chính xác.")
    conn.execute("UPDATE email_otps SET consumed_at = now() WHERE id = %s", (row["id"],))


def _create_session_tokens(conn, user: dict) -> dict:
    refresh_raw = generate_opaque_token()
    expires_at = datetime.now(timezone.utc) + timedelta(days=settings.refresh_token_days)
    session = conn.execute(
        """
        INSERT INTO auth_sessions (user_id, token_hash, expires_at)
        VALUES (%s, %s, %s) RETURNING id::text
        """,
        (user["id"], hash_secret(refresh_raw), expires_at),
    ).fetchone()
    access_token, _jti, expires_in = create_access_token(
        user_id=user["id"],
        role=user["role"],
        session_id=session["id"],
    )
    return {
        "access_token": access_token,
        "refresh_token": refresh_raw,
        "token_type": "bearer",
        "expires_in": expires_in,
        "user": _user_dto(user),
    }


def bootstrap_admin(conn) -> None:
    """Create the configured local system_admin account idempotently on startup."""
    if not settings.admin_email or not settings.admin_password:
        return
    existing = _fetch_user_by_email(conn, settings.admin_email)
    if existing:
        return
    user = conn.execute(
        """
        INSERT INTO users (email, password_hash, role, status, email_verified_at)
        VALUES (%s, %s, 'system_admin', 'active', now()) RETURNING id::text
        """,
        (settings.admin_email.lower(), hash_password(settings.admin_password)),
    ).fetchone()
    conn.execute(
        """
        INSERT INTO user_profiles (user_id, username, bio)
        VALUES (%s, %s, 'Tài khoản quản trị hệ thống')
        ON CONFLICT DO NOTHING
        """,
        (user["id"], settings.admin_username or "admin"),
    )
    logger.info("Bootstrapped default system_admin account email=%s", settings.admin_email)


def register_user(conn, data: dict) -> dict:
    email = _validate_email(data.get("email"))
    password = _validate_password(data.get("password"))
    username = validate_text(
        data.get("username") or email.split("@")[0],
        field_name="Tên người dùng",
        required=True,
        max_len=40,
    )
    if not cache.check_rate_limit(f"register:{email}", max_hits=10, window_seconds=300):
        raise AppError(429, "rate_limited", "Bạn thao tác quá nhanh, vui lòng thử lại sau.")

    try:
        user = conn.execute(
            """
            INSERT INTO users (email, password_hash, role, status)
            VALUES (%s, %s, 'user', 'pending') RETURNING id::text
            """,
            (email, hash_password(password)),
        ).fetchone()
        conn.execute(
            "INSERT INTO user_profiles (user_id, username) VALUES (%s, %s)",
            (user["id"], username),
        )
    except UniqueViolation:
        raise AppError(409, "conflict", "Email hoặc tên người dùng đã tồn tại.") from None

    otp_code = _issue_otp(conn, user["id"], "verify_email", to_email=email)
    result = {
        "message": "Đăng ký thành công. Vui lòng nhập mã OTP để xác minh email.",
        "email": email,
        "requires_verification": True,
    }
    if settings.dev_otp:
        result["dev_otp"] = otp_code
    return result


def verify_email(conn, data: dict) -> dict:
    email = _validate_email(data.get("email"))
    otp_code = validate_text(data.get("otp"), field_name="Mã OTP", required=True, max_len=12)
    user = _fetch_user_by_email(conn, email)
    if user is None:
        raise AppError(400, "validation_error", "Thông tin xác minh không hợp lệ.")
    _verify_otp(conn, user["id"], "verify_email", otp_code)
    conn.execute(
        "UPDATE users SET status = 'active', email_verified_at = now(), updated_at = now() WHERE id = %s",
        (user["id"],),
    )
    refreshed = _fetch_user_by_id(conn, user["id"])
    return _create_session_tokens(conn, refreshed)


def login_user(conn, email_raw: object, password_raw: object) -> dict:
    email = _validate_email(email_raw)
    password = validate_text(password_raw, field_name="Mật khẩu", required=True, max_len=128)
    if not cache.check_rate_limit(f"login:{email}", max_hits=20, window_seconds=300):
        raise AppError(429, "rate_limited", "Thử đăng nhập quá nhiều lần. Vui lòng chờ vài phút.")

    user = _fetch_user_by_email(conn, email)
    if user is None or not verify_password(user["password_hash"], password):
        raise AppError(401, "unauthorized", "Email hoặc mật khẩu không chính xác.")
    if user["status"] == "pending":
        raise AppError(403, "forbidden", "Tài khoản chưa xác minh email bằng OTP.")
    if user["status"] != "active":
        raise AppError(403, "forbidden", "Tài khoản đang bị khóa hoặc vô hiệu hóa.")
    return _create_session_tokens(conn, user)


def refresh_session(conn, refresh_token_raw: object) -> dict:
    token = validate_text(refresh_token_raw, field_name="Refresh token", required=True, max_len=256)
    session = conn.execute(
        """
        SELECT id::text, user_id::text, expires_at, revoked_at
        FROM auth_sessions WHERE token_hash = %s FOR UPDATE
        """,
        (hash_secret(token),),
    ).fetchone()
    if session is None or session["revoked_at"] is not None or session["expires_at"] < datetime.now(timezone.utc):
        raise AppError(401, "unauthorized", "Refresh token không hợp lệ hoặc đã hết hạn.")
    user = _fetch_user_by_id(conn, session["user_id"])
    if user is None or user["status"] != "active":
        raise AppError(401, "unauthorized", "Tài khoản không còn hoạt động.")
    conn.execute("UPDATE auth_sessions SET revoked_at = now() WHERE id = %s", (session["id"],))
    return _create_session_tokens(conn, user)


def logout_session(conn, actor: dict) -> dict:
    conn.execute("UPDATE auth_sessions SET revoked_at = now() WHERE id = %s", (actor["session_id"],))
    remaining = max(60, int(actor["exp"] - datetime.now(timezone.utc).timestamp()))
    cache.revoke_jti(actor["jti"], remaining)
    return {"message": "Đã đăng xuất thành công."}


def request_password_otp(conn, data: dict, *, purpose: str = "reset_password") -> dict:
    email = _validate_email(data.get("email"))
    if not cache.check_rate_limit(f"otp:{purpose}:{email}", max_hits=5, window_seconds=300):
        raise AppError(429, "rate_limited", "Yêu cầu OTP quá nhiều lần. Vui lòng thử lại sau.")
    user = _fetch_user_by_email(conn, email)
    result = {"message": "Nếu email tồn tại trong hệ thống, mã OTP đã được gửi."}
    if user is not None and user["status"] != "disabled":
        code = _issue_otp(conn, user["id"], purpose, to_email=user["email"])
        if settings.dev_otp:
            result["dev_otp"] = code
    return result


def reset_password_with_otp(conn, data: dict, *, purpose: str = "reset_password") -> dict:
    email = _validate_email(data.get("email"))
    otp_code = validate_text(data.get("otp"), field_name="Mã OTP", required=True, max_len=12)
    new_password = _validate_password(data.get("new_password"))
    user = _fetch_user_by_email(conn, email)
    if user is None:
        raise AppError(400, "validation_error", "Mã OTP hoặc email không hợp lệ.")
    _verify_otp(conn, user["id"], purpose, otp_code)
    conn.execute(
        "UPDATE users SET password_hash = %s, updated_at = now() WHERE id = %s",
        (hash_password(new_password), user["id"]),
    )
    conn.execute("UPDATE auth_sessions SET revoked_at = now() WHERE user_id = %s AND revoked_at IS NULL", (user["id"],))
    return {"message": "Đổi mật khẩu thành công. Vui lòng đăng nhập lại."}


def request_change_password_otp(conn, actor: dict) -> dict:
    if not cache.check_rate_limit(f"otp:change_password:{actor['id']}", max_hits=5, window_seconds=300):
        raise AppError(429, "rate_limited", "Yêu cầu OTP quá nhiều lần. Vui lòng thử lại sau.")
    code = _issue_otp(conn, actor["id"], "change_password", to_email=actor["email"])
    result = {"message": "Mã OTP đổi mật khẩu đã được gửi."}
    if settings.dev_otp:
        result["dev_otp"] = code
    return result


def change_password_with_otp(conn, actor: dict, data: dict) -> dict:
    current_password = validate_text(data.get("current_password"), field_name="Mật khẩu hiện tại", required=True, max_len=128)
    otp_code = validate_text(data.get("otp"), field_name="Mã OTP", required=True, max_len=12)
    new_password = _validate_password(data.get("new_password"))

    user = _fetch_user_by_id(conn, actor["id"])
    if user is None or not verify_password(user["password_hash"], current_password):
        raise AppError(400, "validation_error", "Mật khẩu hiện tại không chính xác.")
    _verify_otp(conn, actor["id"], "change_password", otp_code)

    conn.execute(
        "UPDATE users SET password_hash = %s, updated_at = now() WHERE id = %s",
        (hash_password(new_password), actor["id"]),
    )
    session_id = actor.get("session_id")
    if session_id:
        conn.execute(
            "UPDATE auth_sessions SET revoked_at = now() WHERE user_id = %s AND id <> %s AND revoked_at IS NULL",
            (actor["id"], session_id),
        )
    else:
        conn.execute(
            "UPDATE auth_sessions SET revoked_at = now() WHERE user_id = %s AND revoked_at IS NULL",
            (actor["id"],),
        )
    return {"message": "Đổi mật khẩu thành công."}


def resolve_actor(conn, bearer_token: str) -> dict:
    payload = decode_access_token(bearer_token)
    if cache.is_jti_revoked(payload["jti"]):
        raise AppError(401, "unauthorized", "Phiên đăng nhập đã bị thu hồi.")
    session_id = parse_uuid(payload.get("sid"), "Session ID")
    session = conn.execute(
        "SELECT revoked_at, expires_at FROM auth_sessions WHERE id = %s",
        (session_id,),
    ).fetchone()
    if session is None or session["revoked_at"] is not None or session["expires_at"] < datetime.now(timezone.utc):
        raise AppError(401, "unauthorized", "Phiên đăng nhập không còn hiệu lực.")
    user = _fetch_user_by_id(conn, parse_uuid(payload["sub"], "User ID"))
    if user is None or user["status"] != "active":
        raise AppError(401, "unauthorized", "Tài khoản không còn hoạt động.")
    dto = _user_dto(user)
    dto["session_id"] = session_id
    dto["jti"] = payload["jti"]
    dto["exp"] = payload["exp"]
    return dto


def update_profile(conn, actor: dict, data: dict) -> dict:
    username = validate_text(
        data.get("username", actor["username"]),
        field_name="Tên người dùng",
        required=True,
        max_len=40,
    )
    bio = validate_text(data.get("bio", actor["bio"]), field_name="Giới thiệu", max_len=500)
    gender = data.get("gender", actor["gender"])
    if gender is not None:
        gender = validate_text(gender, field_name="Giới tính", max_len=30).strip() or None
    gender_public = bool(data.get("gender_public", actor["gender_public"]))
    try:
        conn.execute(
            """
            INSERT INTO user_profiles (user_id, username, gender, bio, gender_public)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (user_id) DO UPDATE
            SET username = excluded.username, gender = excluded.gender,
                bio = excluded.bio, gender_public = excluded.gender_public
            """,
            (actor["id"], username, gender, bio, gender_public),
        )
    except UniqueViolation:
        raise AppError(409, "conflict", "Tên người dùng đã được sử dụng.") from None
    return _user_dto(_fetch_user_by_id(conn, actor["id"]))


def google_oauth_start() -> dict:
    if not settings.google_oauth_enabled:
        raise AppError(
            503,
            "service_unavailable",
            "Chưa cấu hình GOOGLE_OAUTH_CLIENT_ID / GOOGLE_OAUTH_CLIENT_SECRET trong file .env.",
        )
    state = generate_opaque_token()
    cache.set_oauth_state(state, ttl_seconds=300)
    params = urlencode(
        {
            "client_id": settings.google_client_id,
            "redirect_uri": settings.google_redirect_uri,
            "response_type": "code",
            "scope": "openid email profile",
            "state": state,
            "access_type": "online",
            "prompt": "select_account",
        }
    )
    return {"authorize_url": f"https://accounts.google.com/o/oauth2/v2/auth?{params}", "state": state}


def google_oauth_callback(conn, code: str, state: str) -> dict:
    if not settings.google_oauth_enabled:
        raise AppError(503, "service_unavailable", "Google OAuth chưa được cấu hình trong .env.")
    if not code or not state or not cache.consume_oauth_state(state):
        raise AppError(400, "validation_error", "Tham số OAuth2 state không hợp lệ hoặc đã hết hạn.")

    with httpx.Client(timeout=10.0) as client:
        token_resp = client.post(
            "https://oauth2.googleapis.com/token",
            data={
                "code": code,
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "redirect_uri": settings.google_redirect_uri,
                "grant_type": "authorization_code",
            },
        )
        if token_resp.status_code != 200:
            raise AppError(401, "unauthorized", "Không thể đổi mã OAuth2 với Google.")
        google_access = token_resp.json().get("access_token")
        info_resp = client.get(
            "https://openidconnect.googleapis.com/v1/userinfo",
            headers={"Authorization": f"Bearer {google_access}"},
        )
        if info_resp.status_code != 200:
            raise AppError(401, "unauthorized", "Không thể lấy thông tin tài khoản từ Google.")
        info = info_resp.json()

    email = _validate_email(info.get("email"))
    user = _fetch_user_by_email(conn, email)
    if user is None:
        # Preserve Unicode display names (including Vietnamese diacritics) from Google profile.
        raw_name = re.sub(r"\s+", " ", str(info.get("name") or email.split("@")[0])).strip()
        base_name = raw_name[:32] or "user"
        created = conn.execute(
            """
            INSERT INTO users (email, password_hash, role, status, email_verified_at)
            VALUES (%s, '!', 'user', 'active', now()) RETURNING id::text
            """,
            (email,),
        ).fetchone()
        candidate = base_name
        if conn.execute(
            "SELECT 1 FROM user_profiles WHERE lower(btrim(username)) = %s",
            (normalize_text(candidate),),
        ).fetchone():
            candidate = f"{base_name}_{created['id'][:6]}"
        conn.execute(
            "INSERT INTO user_profiles (user_id, username) VALUES (%s, %s)",
            (created["id"], candidate),
        )
        user = _fetch_user_by_id(conn, created["id"])
    elif user["status"] != "active":
        raise AppError(403, "forbidden", "Tài khoản đang bị khóa hoặc chưa kích hoạt.")

    return _create_session_tokens(conn, user)
