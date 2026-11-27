"""FastAPI HTTP adapter for /api/v1 and /mcp."""

from __future__ import annotations

from contextlib import asynccontextmanager
import logging
from urllib.parse import urlencode
from uuid import uuid4

from fastapi import Depends, FastAPI, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
import psycopg

from knn.core.config import settings
from knn.core.errors import AppError
from knn.infrastructure.cache.redis_cache import cache
from knn.infrastructure.database.pool import check_db_health, close_pool, db_transaction, init_pool
from knn.interfaces.mcp import server as mcp_server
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


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_pool()
    with db_transaction() as conn:
        identity_service.bootstrap_admin(conn)
    yield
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
    return "/import/" in path or path.endswith("/import")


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
        max_bytes = settings.max_import_body_bytes if _is_import_path(path) else settings.max_json_body_bytes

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
            return response

    response = await call_next(request)
    _apply_security_headers(response, path, request_id)
    if rl_limit is not None and rl_remaining is not None:
        response.headers["X-RateLimit-Limit"] = str(rl_limit)
        response.headers["X-RateLimit-Remaining"] = str(rl_remaining)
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
        return identity_service.resolve_actor(conn, token)


def _required_actor(token: str | None = Depends(oauth2_scheme)) -> dict:
    if not token:
        raise AppError(401, "unauthorized", "Vui lòng đăng nhập để thực hiện thao tác này.")
    with db_transaction() as conn:
        return identity_service.resolve_actor(conn, token)


# --- Health ---
@app.get("/api/v1/health")
def health():
    db_ok = check_db_health()
    redis_ok = cache.ping()
    payload = {
        "status": "ok" if db_ok else "degraded",
        "postgres": db_ok,
        "redis": redis_ok,
        "google_oauth_enabled": settings.google_oauth_enabled,
        "smtp_enabled": settings.smtp_enabled,
    }
    if not settings.is_production:
        payload["dev_otp"] = settings.dev_otp
    return payload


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


@app.get("/api/v1/auth/oauth/google/callback")
def google_oauth_callback(code: str = "", state: str = ""):
    with db_transaction() as conn:
        tokens = identity_service.google_oauth_callback(conn, code, state)
    # Pass tokens via URL fragment so they are never logged by proxy/server access logs.
    fragment = urlencode({"access_token": tokens["access_token"], "refresh_token": tokens["refresh_token"]})
    return RedirectResponse(url=f"/#oauth={fragment}", status_code=302)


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
def repo_snapshot(repo_id: str, actor: dict | None = Depends(_optional_actor)):
    with db_transaction() as conn:
        return graph_service.get_snapshot(conn, actor, repo_id)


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
    limit: int = Query(50, ge=1, le=200),
    actor: dict | None = Depends(_optional_actor),
):
    with db_transaction() as conn:
        return graph_service.search_nodes(conn, actor, repo_id, q, limit=limit)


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
    actor: dict | None = Depends(_optional_actor),
):
    with db_transaction() as conn:
        return graph_service.get_neighbors(conn, actor, repo_id, node_id, depth=depth)


@app.put("/api/v1/repositories/{repo_id}/nodes/{node_id}")
async def update_node(repo_id: str, node_id: str, request: Request, actor: dict = Depends(_required_actor)):
    data = await _json_body(request)
    with db_transaction() as conn:
        return graph_service.update_node(conn, actor, repo_id, node_id, data)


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
@app.get("/api/v1/repositories/{repo_id}/export")
def export_repo(repo_id: str, actor: dict | None = Depends(_optional_actor)):
    with db_transaction() as conn:
        return io_service.export_repository_json(conn, actor, repo_id)


@app.post("/api/v1/repositories/{repo_id}/import")
async def import_repo_json(
    repo_id: str,
    request: Request,
    dry_run: bool = False,
    actor: dict = Depends(_required_actor),
):
    data = await _json_body(request)
    is_dry_run = dry_run or bool(data.get("dry_run", False))
    payload = data["payload"] if isinstance(data.get("payload"), dict) and "schema_version" not in data else data
    req_id = getattr(request.state, "request_id", "")
    with db_transaction() as conn:
        return io_service.import_repository_json(conn, actor, repo_id, payload, dry_run=is_dry_run, request_id=req_id)


@app.post("/api/v1/repositories/{repo_id}/import/csv")
async def import_repo_csv(
    repo_id: str,
    request: Request,
    dry_run: bool = False,
    actor: dict = Depends(_required_actor),
):
    content_type = (request.headers.get("content-type") or "").lower()
    if content_type.startswith("application/json"):
        data = await _json_body(request)
        csv_text = data.get("csv") if "csv" in data else data.get("csv_text", data.get("content"))
        is_dry_run = dry_run or bool(data.get("dry_run", False))
    else:
        raw = await request.body()
        try:
            csv_text = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise AppError(400, "validation_error", "Nội dung CSV phải được mã hóa UTF-8.") from None
        is_dry_run = dry_run
    req_id = getattr(request.state, "request_id", "")
    with db_transaction() as conn:
        return io_service.import_repository_csv(conn, actor, repo_id, csv_text, dry_run=is_dry_run, request_id=req_id)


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


@app.delete("/api/v1/mcp/authorizations/{auth_id}")
def revoke_mcp_authorization(auth_id: str, request: Request, actor: dict = Depends(_required_actor)):
    req_id = getattr(request.state, "request_id", "")
    with db_transaction() as conn:
        return mcp_access_service.revoke_authorization(conn, actor, auth_id, request_id=req_id)


@app.post("/mcp")
async def mcp_jsonrpc(request: Request):
    auth_header = request.headers.get("authorization") or ""
    rpc_body = await _json_body(request)
    req_id = getattr(request.state, "request_id", "")
    with db_transaction() as conn:
        mcp_ctx = mcp_access_service.resolve_mcp_context(conn, auth_header)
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
