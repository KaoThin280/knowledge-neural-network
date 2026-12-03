"""FastAPI HTTP adapter for /api/v1 and /mcp."""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timezone
import hashlib
import hmac
import logging
import time
from urllib.parse import urlencode
from uuid import uuid4

from fastapi import Depends, FastAPI, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
import psycopg

from knn.core import local_config
from knn.core.config import settings, validate_production_settings
from knn.core.errors import AppError
from knn.infrastructure.cache.redis_cache import cache
from knn.infrastructure.database.pool import check_db_health, close_pool, db_transaction, init_pool
from knn.interfaces.mcp import server as mcp_server
from knn.modules.administration import monitoring as admin_monitoring
from knn.modules.administration import service as admin_service
from knn.modules.ai import service as ai_service
from knn.modules.community import service as community_service
from knn.modules.identity import service as identity_service
from knn.modules.import_export import service as io_service
from knn.modules.knowledge_graph import service as graph_service
from knn.modules.mcp_access import service as mcp_access_service
from knn.modules.repositories import service as repo_service

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("knn.api")

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/token", auto_error=False)

_LOCAL_USER_EMAIL = "local@knn.local"
_LOCAL_USER_USERNAME = "local"
_LOCAL_MCP_FULL_SCOPES = frozenset(
    {
        "repository:read",
        "repository:write",
        "node:read",
        "graph:read",
        "graph:write",
        "proposal:create",
    }
)
_LOCAL_USER_CACHE: dict | None = None


def _bootstrap_local_user(conn) -> dict:
    """Ensure deterministic local solo user (`local@knn.local`) exists and is active/verified."""
    global _LOCAL_USER_CACHE
    row = conn.execute(
        """
        SELECT u.id::text, u.email, u.role, u.status,
               p.username, p.gender, p.bio, p.gender_public
        FROM users u
        LEFT JOIN user_profiles p ON p.user_id = u.id
        WHERE lower(btrim(u.email)) = %s
        """,
        (_LOCAL_USER_EMAIL,),
    ).fetchone()
    if row is None:
        created = conn.execute(
            """
            INSERT INTO users (email, password_hash, role, status, email_verified_at)
            VALUES (%s, '!', 'user', 'active', now())
            RETURNING id::text
            """,
            (_LOCAL_USER_EMAIL,),
        ).fetchone()
        uid = created["id"]
        username = _LOCAL_USER_USERNAME
        if conn.execute(
            "SELECT 1 FROM user_profiles WHERE lower(btrim(username)) = %s",
            (username,),
        ).fetchone():
            username = f"{_LOCAL_USER_USERNAME}_{uid[:6]}"
        conn.execute(
            "INSERT INTO user_profiles (user_id, username) VALUES (%s, %s)",
            (uid, username),
        )
        row = conn.execute(
            """
            SELECT u.id::text, u.email, u.role, u.status,
                   p.username, p.gender, p.bio, p.gender_public
            FROM users u
            LEFT JOIN user_profiles p ON p.user_id = u.id
            WHERE u.id = %s
            """,
            (uid,),
        ).fetchone()
    elif row["status"] != "active":
        conn.execute(
            "UPDATE users SET status = 'active', email_verified_at = COALESCE(email_verified_at, now()) WHERE id = %s",
            (row["id"],),
        )
        row = {**dict(row), "status": "active"}

    actor = {
        "id": str(row["id"]),
        "email": row["email"],
        "role": row["role"],
        "status": row["status"],
        "username": row.get("username") or _LOCAL_USER_USERNAME,
        "gender": row.get("gender"),
        "bio": row.get("bio") or "",
        "gender_public": bool(row.get("gender_public", False)),
    }
    _LOCAL_USER_CACHE = actor
    return dict(actor)


def _get_local_user(conn=None) -> dict:
    if _LOCAL_USER_CACHE is not None:
        return dict(_LOCAL_USER_CACHE)
    if conn is not None:
        return _bootstrap_local_user(conn)
    with db_transaction() as tx_conn:
        return _bootstrap_local_user(tx_conn)


def _build_local_mcp_context(conn, approval_mode: str) -> dict:
    actor = _get_local_user(conn)
    latest_repo = conn.execute(
        """
        SELECT id::text
        FROM repositories
        WHERE owner_id = %s
        ORDER BY updated_at DESC, created_at DESC, id DESC
        LIMIT 1
        """,
        (actor["id"],),
    ).fetchone()
    return {
        "actor": actor,
        "authorization_id": None,
        "repository_id": latest_repo["id"] if latest_repo else None,
        "bound_repository_id": None,
        "scopes": set(_LOCAL_MCP_FULL_SCOPES),
        "approval_mode": approval_mode,
        "client_id": "local-solo",
    }


@asynccontextmanager
async def lifespan(_app: FastAPI):
    validate_production_settings(settings)
    init_pool()
    with db_transaction() as conn:
        identity_service.bootstrap_admin(conn)
        if settings.is_local_mode:
            _bootstrap_local_user(conn)
    await admin_monitoring.start_monitoring_loop()
    try:
        yield
    finally:
        await admin_monitoring.stop_monitoring_loop()
        close_pool()


app = FastAPI(
    title="Knowledge Neural Network API",
    version="1.1.0",
    lifespan=lifespan,
    docs_url="/docs" if settings.enable_docs else None,
    redoc_url="/redoc" if settings.enable_docs else None,
    openapi_url="/openapi.json" if settings.enable_docs else None,
)


def _is_import_path(path: str) -> bool:
    return "/import/" in path or path.endswith("/import") or path.endswith("/merge") or path.endswith("/ingest-blueprint")


def _extract_client_ip(request: Request) -> str:
    xff = request.headers.get("x-forwarded-for") or ""
    if xff:
        first_ip = xff.split(",")[0].strip()
        if first_ip:
            return first_ip
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _classify_rate_limit(path: str) -> tuple[str, int]:
    if path.startswith("/api/v1/auth/") or path == "/api/v1/auth":
        return "auth", settings.rl_auth_per_min
    if "/ai/" in path:
        return "ai", settings.rl_ai_per_min
    if _is_import_path(path):
        return "import", settings.rl_import_per_min
    return "general", settings.rl_general_per_min


def _classify_route_group(path: str, method: str) -> str:
    if path == "/mcp" or path.startswith("/api/v1/mcp/"):
        return "mcp_rpc"
    if path.startswith("/api/v1/admin/"):
        return "admin"
    if path.startswith("/api/v1/auth/"):
        return "auth"
    if "/ai/" in path:
        return "ai_chat"
    if _is_import_path(path) or path.endswith("/export"):
        return "import_export"
    if path.startswith("/api/v1/repositories/"):
        return "read_graph" if method.upper() == "GET" else "write_graph"
    return "general"


def _guest_fingerprint(request: Request) -> str:
    day_salt = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    ip = _extract_client_ip(request)
    ua = (request.headers.get("user-agent") or "")[:160]
    return hashlib.sha256(f"{day_salt}:{ip}:{ua}".encode("utf-8")).hexdigest()[:16]


def _apply_security_headers(response, path: str, request_id: str) -> None:
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if path.startswith("/api/v1/auth/") or path.startswith("/api/v1/mcp/") or path == "/mcp":
        response.headers["Cache-Control"] = "no-store"


class PayloadSizeLimitMiddleware:
    """Pure ASGI middleware enforcing request body size limits on both Content-Length and streamed body."""

    def __init__(self, asgi_app):
        self.app = asgi_app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        method = scope.get("method", "GET").upper()
        if method in {"GET", "HEAD", "OPTIONS"}:
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        if settings.is_local_mode:
            limits_cfg = local_config.get_local_config()["limits"]
            if _is_import_path(path):
                max_bytes = max(1, int(limits_cfg["max_import_body_mb"])) * 1024 * 1024
            else:
                max_bytes = max(1, int(limits_cfg["max_json_body_mb"])) * 1024 * 1024
        else:
            if _is_import_path(path):
                max_bytes = settings.max_import_body_bytes
            elif path == "/mcp":
                max_bytes = settings.max_mcp_body_bytes
            else:
                max_bytes = settings.max_json_body_bytes

        headers = {k.lower(): v for k, v in scope.get("headers", [])}
        cl_raw = headers.get(b"content-length")
        if cl_raw is not None:
            try:
                if int(cl_raw.decode("ascii")) > max_bytes:
                    await self._send_413(scope, receive, send, max_bytes)
                    return
            except ValueError:
                pass

        chunks: list[bytes] = []
        total = 0
        more_body = True
        while more_body:
            message = await receive()
            msg_type = message.get("type")
            if msg_type == "http.disconnect":
                return
            if msg_type != "http.request":
                continue
            body_part = message.get("body", b"")
            total += len(body_part)
            if total > max_bytes:
                await self._send_413(scope, receive, send, max_bytes)
                return
            chunks.append(body_part)
            more_body = bool(message.get("more_body", False))

        full_body = b"".join(chunks)
        body_sent = False

        async def replay_receive():
            nonlocal body_sent
            if not body_sent:
                body_sent = True
                return {"type": "http.request", "body": full_body, "more_body": False}
            return await receive()

        await self.app(scope, replay_receive, send)

    async def _send_413(self, scope, receive, send, max_bytes: int) -> None:
        state = scope.get("state")
        request_id = state.get("request_id", "") if isinstance(state, dict) else ""
        response = JSONResponse(
            status_code=413,
            content={
                "code": "payload_too_large",
                "error": f"Kích thước dữ liệu vượt quá giới hạn cho phép ({max_bytes} bytes).",
                "request_id": request_id,
            },
        )
        await response(scope, receive, send)


# Middleware registration order (LIFO): PayloadSizeLimit (inner) -> security/rate-limit -> CORS (outer).
app.add_middleware(PayloadSizeLimitMiddleware)


@app.middleware("http")
async def security_and_rate_limit_middleware(request: Request, call_next):
    t0 = time.perf_counter()
    request_id = str(uuid4())
    request.state.request_id = request_id
    path = request.url.path

    rl_limit: int | None = None
    rl_remaining: int | None = None

    if settings.rate_limit_enabled and request.method != "OPTIONS" and path != "/api/v1/health":
        bucket_name, max_hits = _classify_rate_limit(path)
        client_ip = _extract_client_ip(request)
        allowed, remaining, retry_after = cache.check_rate_limit_info(
            f"{bucket_name}:{client_ip}",
            max_hits=max_hits,
            window_seconds=60,
        )
        rl_limit = max_hits
        rl_remaining = remaining
        if not allowed:
            response = JSONResponse(
                status_code=429,
                content={
                    "code": "rate_limited",
                    "error": "Quá nhiều yêu cầu. Vui lòng thử lại sau.",
                    "request_id": request_id,
                },
                headers={
                    "Retry-After": str(retry_after),
                    "X-RateLimit-Limit": str(max_hits),
                    "X-RateLimit-Remaining": "0",
                },
            )
            _apply_security_headers(response, path, request_id)
            latency_ms = (time.perf_counter() - t0) * 1000.0
            cache.record_request_metric(_classify_route_group(path, request.method), 429, latency_ms)
            return response

    response = await call_next(request)
    _apply_security_headers(response, path, request_id)
    if rl_limit is not None and rl_remaining is not None:
        response.headers["X-RateLimit-Limit"] = str(rl_limit)
        response.headers["X-RateLimit-Remaining"] = str(rl_remaining)

    if request.method != "OPTIONS" and path != "/api/v1/health":
        latency_ms = (time.perf_counter() - t0) * 1000.0
        cache.record_request_metric(_classify_route_group(path, request.method), response.status_code, latency_ms)
        if not request.headers.get("authorization"):
            cache.record_presence(_guest_fingerprint(request), is_authenticated=False)
    return response


app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.allowed_origins),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(AppError)
async def handle_app_error(request: Request, exc: AppError):
    return JSONResponse(
        status_code=exc.status,
        content={"code": exc.code, "error": exc.message, "request_id": getattr(request.state, "request_id", "")},
    )


@app.exception_handler(psycopg.Error)
async def handle_db_error(request: Request, exc: psycopg.Error):
    req_id = getattr(request.state, "request_id", "")
    logger.error("PostgreSQL error request_id=%s sqlstate=%s", req_id, exc.sqlstate)
    if isinstance(exc, psycopg.IntegrityError):
        return JSONResponse(
            status_code=409,
            content={"code": "conflict", "error": "Dữ liệu trùng hoặc vi phạm ràng buộc.", "request_id": req_id},
        )
    return JSONResponse(
        status_code=503,
        content={"code": "service_unavailable", "error": "Không thể xử lý yêu cầu PostgreSQL.", "request_id": req_id},
    )


async def _json_body(request: Request) -> dict:
    try:
        data = await request.json()
    except Exception:
        raise AppError(400, "validation_error", "Nội dung yêu cầu phải là JSON hợp lệ.") from None
    if not isinstance(data, dict):
        raise AppError(400, "validation_error", "Payload JSON phải là đối tượng.")
    return data


async def _optional_json_body(request: Request) -> dict:
    raw = await request.body()
    if not raw or not raw.strip():
        return {}
    return await _json_body(request)


def _optional_actor(token: str | None = Depends(oauth2_scheme)) -> dict | None:
    if not token:
        return None
    with db_transaction() as conn:
        actor = identity_service.resolve_actor(conn, token)
    if actor and actor.get("id"):
        cache.record_presence(actor["id"], is_authenticated=True)
    return actor


def _required_actor(token: str | None = Depends(oauth2_scheme)) -> dict:
    if not token:
        raise AppError(401, "unauthorized", "Vui lòng đăng nhập để thực hiện thao tác này.")
    with db_transaction() as conn:
        actor = identity_service.resolve_actor(conn, token)
    if actor and actor.get("id"):
        cache.record_presence(actor["id"], is_authenticated=True)
    return actor


def _required_admin_actor(actor: dict = Depends(_required_actor)) -> dict:
    if actor.get("role") not in {"admin", "system_admin"}:
        raise AppError(403, "forbidden", "Chỉ tài khoản quản trị mới có quyền truy cập.")
    return actor


# --- Health ---
@app.get("/api/v1/health")
def health():
    db_ok = check_db_health()
    redis_ok = cache.ping()
    payload = {
        "status": "ok" if db_ok else "degraded",
        "mode": settings.mode,
        "local_admin_config_enabled": bool(settings.is_local_mode or not settings.is_production),
        "postgres": db_ok,
        "redis": redis_ok,
        "google_oauth_enabled": settings.google_oauth_enabled,
        "smtp_enabled": settings.smtp_enabled,
    }
    if not settings.is_production:
        payload["dev_otp"] = settings.dev_otp
    return payload


# --- Local Docker / Self-Hosted Admin Configuration ---
def _require_local_mode() -> None:
    if not (settings.is_local_mode or not settings.is_production):
        raise AppError(404, "not_found", "Không tìm thấy tài nguyên.")


def _local_config_response(request: Request) -> dict:
    return {
        **local_config.get_public_local_config(),
        "config_path": str(local_config.get_local_config_path()),
        "mcp_endpoint": f"{str(request.base_url).rstrip('/')}/mcp",
    }


@app.get("/api/v1/local/config", dependencies=[Depends(_require_local_mode)])
def get_local_mode_config(request: Request, _actor: dict = Depends(_required_admin_actor)):
    return _local_config_response(request)


@app.patch("/api/v1/local/config", dependencies=[Depends(_require_local_mode)])
async def patch_local_mode_config(request: Request, _actor: dict = Depends(_required_admin_actor)):
    data = await _json_body(request)
    local_config.update_local_config(data)
    return _local_config_response(request)


@app.post("/api/v1/local/llm/test", dependencies=[Depends(_require_local_mode)])
async def test_local_llm(request: Request, _actor: dict = Depends(_required_admin_actor)):
    data = await _optional_json_body(request)
    return ai_service.test_llm_connection(data)


# --- Auth (JWT + OAuth2 + OTP) ---
@app.post("/api/v1/auth/register", status_code=201)
async def register(request: Request):
    data = await _json_body(request)
    with db_transaction() as conn:
        return identity_service.register_user(conn, data)


@app.post("/api/v1/auth/verify-email")
async def verify_email(request: Request):
    data = await _json_body(request)
    with db_transaction() as conn:
        return identity_service.verify_email(conn, data)


@app.post("/api/v1/auth/login")
async def login_json(request: Request):
    data = await _json_body(request)
    with db_transaction() as conn:
        return identity_service.login_user(conn, data.get("email"), data.get("password"))


@app.post("/api/v1/auth/token")
def login_oauth2_password(form_data: OAuth2PasswordRequestForm = Depends()):
    # OAuth2 Password Bearer token endpoint (compatible with Swagger UI Authorize).
    with db_transaction() as conn:
        return identity_service.login_user(conn, form_data.username, form_data.password)


@app.post("/api/v1/auth/refresh")
async def refresh_token(request: Request):
    data = await _json_body(request)
    with db_transaction() as conn:
        return identity_service.refresh_session(conn, data.get("refresh_token"))


@app.post("/api/v1/auth/logout")
def logout(actor: dict = Depends(_required_actor)):
    with db_transaction() as conn:
        return identity_service.logout_session(conn, actor)


@app.post("/api/v1/auth/forgot-password")
async def forgot_password(request: Request):
    data = await _json_body(request)
    with db_transaction() as conn:
        return identity_service.request_password_otp(conn, data, purpose="reset_password")


@app.post("/api/v1/auth/reset-password")
async def reset_password(request: Request):
    data = await _json_body(request)
    with db_transaction() as conn:
        return identity_service.reset_password_with_otp(conn, data, purpose="reset_password")


@app.post("/api/v1/auth/change-password/request-otp")
def change_password_request_otp(actor: dict = Depends(_required_actor)):
    with db_transaction() as conn:
        return identity_service.request_change_password_otp(conn, actor)


@app.post("/api/v1/auth/change-password")
async def change_password(request: Request, actor: dict = Depends(_required_actor)):
    data = await _json_body(request)
    with db_transaction() as conn:
        return identity_service.change_password_with_otp(conn, actor, data)


@app.get("/api/v1/auth/oauth/google/login")
def google_oauth_login():
    return identity_service.google_oauth_start()


def _resolve_oauth_frontend_origin() -> str:
    for origin in settings.allowed_origins:
        candidate = origin.strip().rstrip("/")
        if candidate and candidate != "*" and candidate.startswith(("http://", "https://")):
            return candidate
    return ""


@app.get("/api/v1/auth/oauth/google/callback")
def google_oauth_callback(code: str = "", state: str = ""):
    with db_transaction() as conn:
        tokens = identity_service.google_oauth_callback(conn, code, state)
    # Pass tokens via URL fragment so they are never logged by proxy/server access logs.
    fragment = urlencode({"access_token": tokens["access_token"], "refresh_token": tokens["refresh_token"]})
    frontend_base = _resolve_oauth_frontend_origin()
    return RedirectResponse(url=f"{frontend_base}/#oauth={fragment}", status_code=302)


# --- User Profile ---
@app.get("/api/v1/users/me")
def get_me(actor: dict = Depends(_required_actor)):
    return {k: v for k, v in actor.items() if k not in {"session_id", "jti", "exp"}}


@app.patch("/api/v1/users/me")
async def patch_me(request: Request, actor: dict = Depends(_required_actor)):
    data = await _json_body(request)
    with db_transaction() as conn:
        return identity_service.update_profile(conn, actor, data)


# --- Community (Guest + Authenticated) ---
@app.get("/api/v1/community/repositories")
def community_repos(q: str = "", limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0)):
    with db_transaction() as conn:
        return repo_service.list_public_repos(conn, q=q, limit=limit, offset=offset)


# --- Repositories & Knowledge Graph ---
@app.get("/api/v1/repositories")
def my_repos(actor: dict = Depends(_required_actor)):
    with db_transaction() as conn:
        return repo_service.list_my_repos(conn, actor)


@app.post("/api/v1/repositories", status_code=201)
async def create_repo(request: Request, actor: dict = Depends(_required_actor)):
    data = await _json_body(request)
    with db_transaction() as conn:
        return repo_service.create_repo(conn, actor, data)


@app.post("/api/v1/repositories/{repo_id}/clone", status_code=201)
async def clone_repo(repo_id: str, request: Request, actor: dict = Depends(_required_actor)):
    data = await _optional_json_body(request)
    with db_transaction() as conn:
        return repo_service.clone_repo(conn, actor, repo_id, data)


@app.get("/api/v1/repositories/{repo_id}/snapshot")
def repo_snapshot(repo_id: str, request: Request, actor: dict | None = Depends(_optional_actor)):
    with db_transaction() as conn:
        snapshot = graph_service.get_snapshot(conn, actor, repo_id)
        repo_meta = snapshot.get("repository") or {}
        if repo_meta.get("visibility") == "public" and not repo_meta.get("editable"):
            viewer_key = actor["id"] if actor and actor.get("id") else _guest_fingerprint(request)
            if cache.record_repo_view(repo_meta["id"], viewer_key):
                repo_service.increment_repo_view(conn, repo_meta["id"])
        return snapshot


@app.post("/api/v1/repositories/{repo_id}/annotate-mentions")
async def annotate_mentions(
    repo_id: str,
    request: Request,
    actor: dict | None = Depends(_optional_actor),
):
    data = await _json_body(request)
    with db_transaction() as conn:
        return graph_service.annotate_text_mentions(
            conn,
            actor,
            repo_id,
            data.get("text", ""),
            exclude_node_id=data.get("exclude_node_id"),
        )


@app.put("/api/v1/repositories/{repo_id}")
async def update_repo(repo_id: str, request: Request, actor: dict = Depends(_required_actor)):
    data = await _json_body(request)
    with db_transaction() as conn:
        return repo_service.update_repo(conn, actor, repo_id, data)


@app.delete("/api/v1/repositories/{repo_id}")
async def delete_repo(repo_id: str, request: Request, actor: dict = Depends(_required_actor)):
    data = await _json_body(request)
    with db_transaction() as conn:
        return repo_service.delete_repo(conn, actor, repo_id, data)


@app.post("/api/v1/repositories/{repo_id}/nodes", status_code=201)
async def create_node(repo_id: str, request: Request, actor: dict = Depends(_required_actor)):
    data = await _json_body(request)
    with db_transaction() as conn:
        return graph_service.create_node(conn, actor, repo_id, data)


@app.get("/api/v1/repositories/{repo_id}/nodes/search")
def search_nodes(
    repo_id: str,
    q: str = "",
    category: str | None = None,
    limit: int = Query(50, ge=1, le=200),
    actor: dict | None = Depends(_optional_actor),
):
    with db_transaction() as conn:
        return graph_service.search_nodes(conn, actor, repo_id, q, limit=limit, category=category)


@app.get("/api/v1/repositories/{repo_id}/path")
def shortest_path(
    repo_id: str,
    source: str = Query(..., min_length=1),
    target: str = Query(..., min_length=1),
    max_hops: int = Query(5, ge=1, le=5),
    direction: str = Query("both"),
    actor: dict | None = Depends(_optional_actor),
):
    with db_transaction() as conn:
        return graph_service.find_shortest_path(
            conn, actor, repo_id, source, target, max_hops=max_hops, direction=direction
        )


@app.get("/api/v1/repositories/{repo_id}/digest")
def repo_project_digest(
    repo_id: str,
    since_version: int | None = Query(None, ge=0),
    token_budget: int = Query(900, ge=200, le=4000),
    actor: dict | None = Depends(_optional_actor),
):
    with db_transaction() as conn:
        return graph_service.get_project_digest(
            conn,
            actor,
            repo_id,
            since_version=since_version,
            token_budget=token_budget,
        )


@app.post("/api/v1/repositories/ingest-blueprint")
async def ingest_blueprint_http(
    request: Request,
    actor: dict = Depends(_required_actor),
):
    data = await _json_body(request)
    raw_rid = data.get("repository_id")
    repo_id = raw_rid.strip() if isinstance(raw_rid, str) and raw_rid.strip().lower() not in {"", "auto"} else None
    req_id = getattr(request.state, "request_id", "")
    with db_transaction() as conn:
        return graph_service.ingest_project_blueprint(
            conn,
            actor,
            repo_id,
            data,
            request_id=req_id,
        )


@app.post("/api/v1/repositories/{repo_id}/impact")
async def repo_change_impact(
    repo_id: str,
    request: Request,
    actor: dict | None = Depends(_optional_actor),
):
    data = await _json_body(request)
    targets = data.get("targets")
    files = data.get("files")
    symbols = data.get("symbols")
    if targets is not None and not isinstance(targets, list):
        raise AppError(400, "validation_error", "Tham số targets phải là danh sách chuỗi.")
    if files is not None and not isinstance(files, list):
        raise AppError(400, "validation_error", "Tham số files phải là danh sách chuỗi.")
    if symbols is not None and not isinstance(symbols, list):
        raise AppError(400, "validation_error", "Tham số symbols phải là danh sách chuỗi.")
    raw_depth = data.get("depth", 2)
    if type(raw_depth) is not int or raw_depth < 1 or raw_depth > 2:
        raise AppError(400, "validation_error", "Tham số depth phải là 1 hoặc 2.")
    direction = data.get("direction", "both")
    with db_transaction() as conn:
        return graph_service.analyze_change_impact(
            conn,
            actor,
            repo_id,
            targets=targets,
            files=files,
            symbols=symbols,
            depth=raw_depth,
            direction=direction,
        )


@app.post("/api/v1/repositories/{repo_id}/drift")
async def repo_check_drift(
    repo_id: str,
    request: Request,
    actor: dict | None = Depends(_optional_actor),
):
    data = await _json_body(request)
    commit_sha = data.get("commit_sha") or ""
    if not isinstance(commit_sha, str):
        raise AppError(400, "validation_error", "Tham số commit_sha phải là chuỗi.")
    file_hashes = data.get("file_hashes")
    if file_hashes is not None and not isinstance(file_hashes, dict):
        raise AppError(400, "validation_error", "Tham số file_hashes phải là đối tượng JSON {path: hash}.")
    with db_transaction() as conn:
        return graph_service.check_repository_drift(
            conn,
            actor,
            repo_id,
            commit_sha=commit_sha,
            file_hashes=file_hashes,
        )


@app.get("/api/v1/repositories/{repo_id}/revisions")
def list_repo_revisions(
    repo_id: str,
    limit: int = Query(30, ge=1, le=100),
    actor: dict = Depends(_required_actor),
):
    with db_transaction() as conn:
        return graph_service.list_revisions(conn, actor, repo_id, limit=limit)


@app.post("/api/v1/repositories/{repo_id}/revisions/{revision_id}/revert")
def revert_repo_revision(
    repo_id: str,
    revision_id: str,
    request: Request,
    actor: dict = Depends(_required_actor),
):
    req_id = getattr(request.state, "request_id", "")
    with db_transaction() as conn:
        return graph_service.revert_revision(conn, actor, repo_id, revision_id, request_id=req_id)


@app.post("/api/v1/repositories/{repo_id}/nodes/delete-by-category")
async def delete_nodes_by_category(
    repo_id: str,
    request: Request,
    dry_run: bool = False,
    actor: dict = Depends(_required_actor),
):
    data = await _json_body(request)
    category_name = data.get("category") if "category" in data else data.get("category_name")
    is_dry_run = bool(data.get("dry_run", dry_run))
    with db_transaction() as conn:
        return graph_service.delete_nodes_by_category(conn, actor, repo_id, category_name, dry_run=is_dry_run)


@app.get("/api/v1/repositories/{repo_id}/nodes/{node_id}")
def get_node(repo_id: str, node_id: str, actor: dict | None = Depends(_optional_actor)):
    with db_transaction() as conn:
        return graph_service.get_node(conn, actor, repo_id, node_id)


@app.get("/api/v1/repositories/{repo_id}/nodes/{node_id}/neighbors")
def get_node_neighbors(
    repo_id: str,
    node_id: str,
    depth: int = Query(1, ge=1, le=2),
    direction: str = Query("both"),
    actor: dict | None = Depends(_optional_actor),
):
    with db_transaction() as conn:
        return graph_service.get_neighbors(conn, actor, repo_id, node_id, depth=depth, direction=direction)


@app.put("/api/v1/repositories/{repo_id}/nodes/{node_id}")
async def update_node(repo_id: str, node_id: str, request: Request, actor: dict = Depends(_required_actor)):
    data = await _json_body(request)
    with db_transaction() as conn:
        return graph_service.update_node(conn, actor, repo_id, node_id, data)


@app.patch("/api/v1/repositories/{repo_id}/nodes/{node_id}/sections")
async def patch_node_sections(repo_id: str, node_id: str, request: Request, actor: dict = Depends(_required_actor)):
    data = await _json_body(request)
    with db_transaction() as conn:
        return graph_service.patch_node_section(conn, actor, repo_id, node_id, data)


@app.delete("/api/v1/repositories/{repo_id}/nodes/{node_id}")
async def delete_node(repo_id: str, node_id: str, request: Request, actor: dict = Depends(_required_actor)):
    data = await _json_body(request)
    with db_transaction() as conn:
        return graph_service.delete_node(conn, actor, repo_id, node_id, data)


@app.post("/api/v1/repositories/{repo_id}/nodes/{node_id}/auto-link")
def auto_link(repo_id: str, node_id: str, actor: dict = Depends(_required_actor)):
    with db_transaction() as conn:
        return graph_service.auto_link_node(conn, actor, repo_id, node_id)


@app.post("/api/v1/repositories/{repo_id}/unlink")
async def unlink(repo_id: str, request: Request, actor: dict = Depends(_required_actor)):
    data = await _json_body(request)
    with db_transaction() as conn:
        return graph_service.unlink_edges(conn, actor, repo_id, data)


# --- Edges CRUD ---
@app.post("/api/v1/repositories/{repo_id}/edges", status_code=201)
async def create_edge(repo_id: str, request: Request, actor: dict = Depends(_required_actor)):
    data = await _json_body(request)
    with db_transaction() as conn:
        return graph_service.create_edge(conn, actor, repo_id, data)


@app.patch("/api/v1/repositories/{repo_id}/edges/{edge_id}")
async def update_edge(repo_id: str, edge_id: str, request: Request, actor: dict = Depends(_required_actor)):
    data = await _json_body(request)
    with db_transaction() as conn:
        return graph_service.update_edge(conn, actor, repo_id, edge_id, data)


@app.delete("/api/v1/repositories/{repo_id}/edges/{edge_id}")
def delete_edge(repo_id: str, edge_id: str, actor: dict = Depends(_required_actor)):
    with db_transaction() as conn:
        return graph_service.delete_edge(conn, actor, repo_id, edge_id)


# --- Categories CRUD ---
@app.get("/api/v1/repositories/{repo_id}/categories")
def list_categories(repo_id: str, actor: dict | None = Depends(_optional_actor)):
    with db_transaction() as conn:
        return graph_service.list_categories(conn, actor, repo_id)


@app.post("/api/v1/repositories/{repo_id}/categories", status_code=201)
async def create_category(repo_id: str, request: Request, actor: dict = Depends(_required_actor)):
    data = await _json_body(request)
    with db_transaction() as conn:
        return graph_service.create_category(conn, actor, repo_id, data)


@app.patch("/api/v1/repositories/{repo_id}/categories/{category_id}")
async def update_category(repo_id: str, category_id: str, request: Request, actor: dict = Depends(_required_actor)):
    data = await _json_body(request)
    with db_transaction() as conn:
        return graph_service.update_category(conn, actor, repo_id, category_id, data)


@app.delete("/api/v1/repositories/{repo_id}/categories/{category_id}")
def delete_category(repo_id: str, category_id: str, actor: dict = Depends(_required_actor)):
    with db_transaction() as conn:
        return graph_service.delete_category(conn, actor, repo_id, category_id)


# --- Community Votes, Reports, Reviews & View Preferences ---
@app.get("/api/v1/repositories/{repo_id}/vote")
def get_repo_vote(repo_id: str, actor: dict | None = Depends(_optional_actor)):
    with db_transaction() as conn:
        return community_service.get_repo_votes(conn, actor, repo_id)


@app.put("/api/v1/repositories/{repo_id}/vote")
async def put_repo_vote(repo_id: str, request: Request, actor: dict = Depends(_required_actor)):
    data = await _optional_json_body(request)
    with db_transaction() as conn:
        return community_service.vote_repository(conn, actor, repo_id, data.get("value", 1))


@app.delete("/api/v1/repositories/{repo_id}/vote")
def delete_repo_vote(repo_id: str, actor: dict = Depends(_required_actor)):
    with db_transaction() as conn:
        return community_service.remove_vote(conn, actor, repo_id)


@app.post("/api/v1/repositories/{repo_id}/reports", status_code=201)
async def create_repo_report(repo_id: str, request: Request, actor: dict = Depends(_required_actor)):
    data = await _json_body(request)
    payload = {**data, "request_id": getattr(request.state, "request_id", "")}
    with db_transaction() as conn:
        return community_service.create_report(conn, actor, repo_id, payload)


@app.get("/api/v1/reviews")
def list_reviews(limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0)):
    with db_transaction() as conn:
        return community_service.list_app_reviews(conn, limit=limit, offset=offset)


@app.put("/api/v1/reviews/me")
async def upsert_my_review(request: Request, actor: dict = Depends(_required_actor)):
    data = await _json_body(request)
    with db_transaction() as conn:
        return community_service.upsert_app_review(conn, actor, data)


@app.delete("/api/v1/reviews/me")
def delete_my_review(actor: dict = Depends(_required_actor)):
    with db_transaction() as conn:
        return community_service.delete_app_review(conn, actor)


@app.get("/api/v1/repositories/{repo_id}/preferences")
def get_preferences(repo_id: str, actor: dict = Depends(_required_actor)):
    with db_transaction() as conn:
        return community_service.get_view_preferences(conn, actor, repo_id)


@app.put("/api/v1/repositories/{repo_id}/preferences")
async def update_preferences(repo_id: str, request: Request, actor: dict = Depends(_required_actor)):
    data = await _json_body(request)
    with db_transaction() as conn:
        return community_service.update_view_preferences(conn, actor, repo_id, data)


# --- Import / Export ---
@app.get("/api/v1/import/template")
def download_import_template(format: str = Query("csv")):
    content_bytes, media_type, filename = io_service.generate_import_template(format)
    return Response(
        content=content_bytes,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/v1/repositories/{repo_id}/export")
def export_repo(repo_id: str, actor: dict | None = Depends(_optional_actor)):
    with db_transaction() as conn:
        return io_service.export_repository_json(conn, actor, repo_id)


@app.post("/api/v1/repositories/{repo_id}/merge")
async def merge_repo_batch(
    repo_id: str,
    request: Request,
    dry_run: bool = False,
    conflict_strategy: str = "merge_append",
    auto_link: bool = False,
    actor: dict = Depends(_required_actor),
):
    data = await _json_body(request)
    is_dry_run = dry_run or bool(data.get("dry_run", False))
    strategy = data.get("conflict_strategy") if isinstance(data.get("conflict_strategy"), str) else conflict_strategy
    is_auto_link = auto_link or bool(data.get("auto_link", False))
    payload = data["payload"] if isinstance(data.get("payload"), dict) and "schema_version" not in data else data
    req_id = getattr(request.state, "request_id", "")
    with db_transaction() as conn:
        return io_service.merge_graph_batch(
            conn,
            actor,
            repo_id,
            payload,
            conflict_strategy=strategy,
            auto_link=is_auto_link,
            dry_run=is_dry_run,
            request_id=req_id,
        )


@app.post("/api/v1/repositories/{repo_id}/import")
async def import_repo_json(
    repo_id: str,
    request: Request,
    dry_run: bool = False,
    conflict_strategy: str | None = None,
    auto_link: bool = False,
    actor: dict = Depends(_required_actor),
):
    data = await _json_body(request)
    is_dry_run = dry_run or bool(data.get("dry_run", False))
    strategy = (
        conflict_strategy
        if conflict_strategy is not None
        else (data.get("conflict_strategy") if isinstance(data.get("conflict_strategy"), str) else "fail")
    )
    is_auto_link = auto_link or bool(data.get("auto_link", False))
    payload = data["payload"] if isinstance(data.get("payload"), dict) and "schema_version" not in data else data
    req_id = getattr(request.state, "request_id", "")
    with db_transaction() as conn:
        return io_service.import_repository_json(
            conn,
            actor,
            repo_id,
            payload,
            conflict_strategy=strategy,
            auto_link=is_auto_link,
            dry_run=is_dry_run,
            request_id=req_id,
        )


@app.post("/api/v1/repositories/{repo_id}/import/csv")
async def import_repo_csv(
    repo_id: str,
    request: Request,
    dry_run: bool = False,
    conflict_strategy: str | None = None,
    auto_link: bool = False,
    actor: dict = Depends(_required_actor),
):
    content_type = (request.headers.get("content-type") or "").lower()
    if content_type.startswith("application/json"):
        data = await _json_body(request)
        csv_text = data.get("csv") if "csv" in data else data.get("csv_text", data.get("content"))
        is_dry_run = dry_run or bool(data.get("dry_run", False))
        strategy = (
            conflict_strategy
            if conflict_strategy is not None
            else (data.get("conflict_strategy") if isinstance(data.get("conflict_strategy"), str) else "fail")
        )
        is_auto_link = auto_link or bool(data.get("auto_link", False))
    else:
        raw = await request.body()
        try:
            csv_text = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise AppError(400, "validation_error", "Nội dung CSV phải được mã hóa UTF-8.") from None
        is_dry_run = dry_run
        strategy = conflict_strategy if conflict_strategy is not None else "fail"
        is_auto_link = auto_link
    req_id = getattr(request.state, "request_id", "")
    with db_transaction() as conn:
        return io_service.import_repository_csv(
            conn,
            actor,
            repo_id,
            csv_text,
            conflict_strategy=strategy,
            auto_link=is_auto_link,
            dry_run=is_dry_run,
            request_id=req_id,
        )


@app.post("/api/v1/repositories/{repo_id}/import/xlsx")
async def import_repo_xlsx(
    repo_id: str,
    request: Request,
    dry_run: bool = False,
    conflict_strategy: str = "merge_append",
    auto_link: bool = False,
    actor: dict = Depends(_required_actor),
):
    content_type = (request.headers.get("content-type") or "").lower()
    file_bytes = b""
    if content_type.startswith("multipart/form-data"):
        form = await request.form()
        upload = form.get("file")
        if upload is None:
            for value in form.values():
                if hasattr(value, "read"):
                    upload = value
                    break
        if upload is None or not hasattr(upload, "read"):
            raise AppError(400, "validation_error", "Thiếu file Excel (.xlsx) trong yêu cầu multipart/form-data.")
        file_bytes = await upload.read()
    else:
        file_bytes = await request.body()

    req_id = getattr(request.state, "request_id", "")
    with db_transaction() as conn:
        return io_service.import_repository_xlsx(
            conn,
            actor,
            repo_id,
            file_bytes,
            conflict_strategy=conflict_strategy,
            auto_link=auto_link,
            dry_run=dry_run,
            request_id=req_id,
        )


# --- AI Assistant & Change Proposals ---
@app.get("/api/v1/ai/models")
def list_ai_models(actor: dict = Depends(_required_actor)):
    with db_transaction() as conn:
        return ai_service.list_models(conn, actor)


@app.get("/api/v1/repositories/{repo_id}/ai/conversations")
def list_ai_conversations(repo_id: str, actor: dict = Depends(_required_actor)):
    with db_transaction() as conn:
        return ai_service.list_conversations(conn, actor, repo_id)


@app.post("/api/v1/repositories/{repo_id}/ai/conversations", status_code=201)
async def create_ai_conversation(repo_id: str, request: Request, actor: dict = Depends(_required_actor)):
    data = await _optional_json_body(request)
    with db_transaction() as conn:
        return ai_service.create_conversation(conn, actor, repo_id, data)


@app.get("/api/v1/ai/conversations/{conversation_id}")
def get_ai_conversation(conversation_id: str, actor: dict = Depends(_required_actor)):
    with db_transaction() as conn:
        return ai_service.get_conversation(conn, actor, conversation_id)


@app.patch("/api/v1/ai/conversations/{conversation_id}")
async def update_ai_conversation(conversation_id: str, request: Request, actor: dict = Depends(_required_actor)):
    data = await _json_body(request)
    with db_transaction() as conn:
        return ai_service.update_conversation(conn, actor, conversation_id, data)


@app.delete("/api/v1/ai/conversations/{conversation_id}")
def delete_ai_conversation(conversation_id: str, actor: dict = Depends(_required_actor)):
    with db_transaction() as conn:
        return ai_service.delete_conversation(conn, actor, conversation_id)


@app.post("/api/v1/repositories/{repo_id}/ai/chat")
async def ai_chat(repo_id: str, request: Request, actor: dict = Depends(_required_actor)):
    data = await _json_body(request)
    req_id = getattr(request.state, "request_id", "")
    with db_transaction() as conn:
        return ai_service.chat(conn, actor, repo_id, data, request_id=req_id)


@app.get("/api/v1/repositories/{repo_id}/proposals")
def list_proposals(repo_id: str, actor: dict = Depends(_required_actor)):
    with db_transaction() as conn:
        return ai_service.list_proposals(conn, actor, repo_id)


@app.post("/api/v1/repositories/{repo_id}/proposals", status_code=201)
async def create_proposal(repo_id: str, request: Request, actor: dict = Depends(_required_actor)):
    data = await _json_body(request)
    req_id = getattr(request.state, "request_id", "")
    with db_transaction() as conn:
        return ai_service.create_proposal(conn, actor, repo_id, data, request_id=req_id)


@app.post("/api/v1/repositories/{repo_id}/proposals/{proposal_id}/approve")
def approve_proposal(repo_id: str, proposal_id: str, request: Request, actor: dict = Depends(_required_actor)):
    req_id = getattr(request.state, "request_id", "")
    with db_transaction() as conn:
        return ai_service.approve_proposal(conn, actor, repo_id, proposal_id, request_id=req_id)


@app.post("/api/v1/repositories/{repo_id}/proposals/{proposal_id}/reject")
def reject_proposal(repo_id: str, proposal_id: str, request: Request, actor: dict = Depends(_required_actor)):
    req_id = getattr(request.state, "request_id", "")
    with db_transaction() as conn:
        return ai_service.reject_proposal(conn, actor, repo_id, proposal_id, request_id=req_id)


# --- MCP Authorization & JSON-RPC 2.0 ---
@app.get("/api/v1/mcp/authorizations")
def list_mcp_authorizations(actor: dict = Depends(_required_actor)):
    with db_transaction() as conn:
        return mcp_access_service.list_authorizations(conn, actor)


@app.post("/api/v1/mcp/authorizations", status_code=201)
async def create_mcp_authorization(request: Request, actor: dict = Depends(_required_actor)):
    data = await _json_body(request)
    req_id = getattr(request.state, "request_id", "")
    with db_transaction() as conn:
        return mcp_access_service.create_authorization(conn, actor, data, request_id=req_id)


@app.patch("/api/v1/mcp/authorizations/{auth_id}")
async def update_mcp_authorization(auth_id: str, request: Request, actor: dict = Depends(_required_actor)):
    data = await _json_body(request)
    req_id = getattr(request.state, "request_id", "")
    with db_transaction() as conn:
        return mcp_access_service.update_authorization(conn, actor, auth_id, data, request_id=req_id)


@app.delete("/api/v1/mcp/authorizations/{auth_id}")
def revoke_mcp_authorization(auth_id: str, request: Request, actor: dict = Depends(_required_actor)):
    req_id = getattr(request.state, "request_id", "")
    with db_transaction() as conn:
        return mcp_access_service.revoke_authorization(conn, actor, auth_id, request_id=req_id)


def _parse_optional_bool_flag(raw: str | None, *, field_name: str) -> bool | None:
    if raw is None or not raw.strip():
        return None
    low = raw.strip().lower()
    if low in {"1", "true", "yes", "on"}:
        return True
    if low in {"0", "false", "no", "off"}:
        return False
    raise AppError(400, "validation_error", f"Tham số {field_name} phải là true hoặc false.")


def _resolve_mcp_wire_options(request: Request, local_mcp_cfg: dict | None) -> tuple[str, bool]:
    raw_profile = request.query_params.get("profile")
    if raw_profile is None or not raw_profile.strip():
        raw_profile = request.headers.get("x-knn-mcp-profile")
    if raw_profile is not None and raw_profile.strip():
        cleaned = raw_profile.strip().lower()
        if cleaned not in mcp_server.VALID_MCP_PROFILES:
            raise AppError(400, "validation_error", "Tham số profile phải là 'compact' hoặc 'full'.")
        profile = cleaned
    elif local_mcp_cfg is not None:
        profile = mcp_server.normalize_mcp_profile(local_mcp_cfg.get("default_profile"), default="compact")
    else:
        profile = mcp_server.normalize_mcp_profile(settings.mcp_default_profile, default="compact")

    raw_struct = request.query_params.get("structured")
    if raw_struct is None or not raw_struct.strip():
        raw_struct = request.query_params.get("include_structured")
    if raw_struct is None or not raw_struct.strip():
        raw_struct = request.headers.get("x-knn-mcp-structured")
    explicit_struct = _parse_optional_bool_flag(raw_struct, field_name="structured")

    if explicit_struct is not None:
        include_structured = explicit_struct
    elif profile == "full":
        include_structured = True
    elif local_mcp_cfg is not None:
        include_structured = bool(local_mcp_cfg.get("include_structured_content", False))
    else:
        include_structured = False

    return profile, include_structured


@app.post("/mcp")
async def mcp_jsonrpc(request: Request):
    auth_header = request.headers.get("authorization") or ""
    rpc_body = await _json_body(request)
    req_id = getattr(request.state, "request_id", "")
    local_mcp_cfg: dict | None = local_config.get_local_config()["mcp"] if settings.is_local_mode else None
    resolved_profile, include_structured = _resolve_mcp_wire_options(request, local_mcp_cfg)

    with db_transaction() as conn:
        mcp_ctx: dict | None = None
        if local_mcp_cfg is not None:
            raw_token = auth_header.strip()
            if raw_token.lower().startswith("bearer "):
                raw_token = raw_token[7:].strip()
            auth_mode = local_mcp_cfg["auth_mode"]
            configured_token = str(local_mcp_cfg.get("token") or "")
            approval_mode = local_mcp_cfg["default_approval_mode"]
            if auth_mode == "none" and not raw_token:
                mcp_ctx = _build_local_mcp_context(conn, approval_mode)
            elif auth_mode == "token" and configured_token and raw_token and hmac.compare_digest(
                raw_token, configured_token
            ):
                mcp_ctx = _build_local_mcp_context(conn, approval_mode)

        if mcp_ctx is None:
            mcp_ctx = mcp_access_service.resolve_mcp_context(conn, auth_header)

        mcp_ctx["profile"] = resolved_profile
        mcp_ctx["include_structured_content"] = include_structured

        if "id" not in rpc_body and rpc_body.get("jsonrpc") == "2.0" and isinstance(rpc_body.get("method"), str):
            # Streamable HTTP accepts notifications without emitting a JSON-RPC response.
            return Response(status_code=202)
        return mcp_server.handle_mcp_rpc(conn, mcp_ctx, rpc_body, request_id=req_id)


# --- Administration ---
@app.get("/api/v1/admin/statistics")
def admin_stats(actor: dict = Depends(_required_actor)):
    with db_transaction() as conn:
        return admin_service.get_statistics(conn, actor)


@app.post("/api/v1/admin/statistics/refresh")
def admin_stats_refresh(actor: dict = Depends(_required_actor)):
    with db_transaction() as conn:
        return admin_service.refresh_statistics(conn, actor)


@app.get("/api/v1/admin/users")
def admin_users(actor: dict = Depends(_required_actor)):
    with db_transaction() as conn:
        return admin_service.list_users(conn, actor)


@app.patch("/api/v1/admin/users/{user_id}")
async def admin_update_user(user_id: str, request: Request, actor: dict = Depends(_required_actor)):
    data = await _json_body(request)
    with db_transaction() as conn:
        return admin_service.update_user(conn, actor, user_id, data)


@app.post("/api/v1/admin/sample-repositories", status_code=201)
async def admin_create_sample_repo(request: Request, actor: dict = Depends(_required_actor)):
    data = await _json_body(request)
    with db_transaction() as conn:
        return admin_service.create_sample_repo(conn, actor, data)


@app.get("/api/v1/admin/reports")
def admin_list_reports(status: str | None = None, actor: dict = Depends(_required_actor)):
    with db_transaction() as conn:
        return admin_service.list_reports(conn, actor, status=status)


@app.patch("/api/v1/admin/reports/{report_id}")
async def admin_update_report(report_id: str, request: Request, actor: dict = Depends(_required_actor)):
    data = await _json_body(request)
    with db_transaction() as conn:
        return admin_service.update_report(conn, actor, report_id, data)


@app.get("/api/v1/admin/audit-logs")
def admin_list_audit_logs(limit: int = Query(100, ge=1, le=500), actor: dict = Depends(_required_actor)):
    with db_transaction() as conn:
        return admin_service.list_audit_logs(conn, actor, limit=limit)


@app.get("/api/v1/admin/import-jobs")
def admin_list_import_jobs(limit: int = Query(100, ge=1, le=500), actor: dict = Depends(_required_actor)):
    with db_transaction() as conn:
        return admin_service.list_import_jobs(conn, actor, limit=limit)


@app.get("/api/v1/admin/live-overview")
def admin_live_overview(actor: dict = Depends(_required_actor)):
    with db_transaction() as conn:
        return admin_service.get_live_overview(conn, actor)


@app.get("/api/v1/admin/analytics")
def admin_analytics(range: str = Query("7d"), actor: dict = Depends(_required_actor)):
    with db_transaction() as conn:
        return admin_service.get_analytics(conn, actor, range_key=range)


@app.get("/api/v1/admin/infrastructure")
def admin_infrastructure(hours: int = Query(24, ge=1, le=168), actor: dict = Depends(_required_actor)):
    with db_transaction() as conn:
        return admin_service.get_infrastructure_history(conn, actor, hours=hours)


@app.get("/api/v1/admin/metrics/prometheus")
def admin_prometheus_metrics(actor: dict = Depends(_required_actor)):
    with db_transaction() as conn:
        text = admin_service.get_prometheus_metrics(conn, actor)
    return PlainTextResponse(content=text, media_type="text/plain; version=0.0.4; charset=utf-8")


# --- Headless API Root ---
@app.get("/")
def service_root():
    payload = {
        "service": "knn-api",
        "health": "/api/v1/health",
        "mcp": "/mcp",
    }
    if settings.enable_docs:
        payload["docs"] = "/docs"
    return payload
