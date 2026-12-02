"""Centralized runtime settings loaded from environment variables."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path


def _bool_env(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _read_db_password() -> str:
    secret_path = Path(os.environ.get("KNN_DB_PASSWORD_FILE", "/run/secrets/app_db_password"))
    if secret_path.exists():
        return secret_path.read_text(encoding="utf-8").strip()
    return os.environ.get("PGPASSWORD", "")


@dataclass(frozen=True)
class Settings:
    # Runtime environment & API documentation exposure.
    env: str
    enable_docs: bool

    # Configurable JWT & OAuth2 parameters.
    jwt_secret: str
    jwt_algorithm: str
    access_token_minutes: int
    refresh_token_days: int

    # Configurable product quotas and OTP policies (BR-01, BR-02, FR-AUTH-07).
    user_repo_quota: int
    node_quota: int
    otp_ttl_minutes: int
    otp_max_attempts: int
    dev_otp: bool

    # Redis rate limiting & payload size protection.
    rate_limit_enabled: bool
    rl_auth_per_min: int
    rl_ai_per_min: int
    rl_import_per_min: int
    rl_general_per_min: int
    max_json_body_bytes: int
    max_import_body_bytes: int
    max_mcp_body_bytes: int
    mcp_default_profile: str

    # Optional local admin bootstrap credentials.
    admin_email: str
    admin_username: str
    admin_password: str

    # PostgreSQL and Redis settings.
    pg_host: str
    pg_port: int
    pg_database: str
    pg_user: str
    pg_password: str
    redis_url: str
    cache_ttl_seconds: int

    # Optional Google OAuth 2.0 credentials.
    google_client_id: str
    google_client_secret: str
    google_redirect_uri: str

    # Optional SMTP settings (supports Gmail App Password STARTTLS on port 587).
    smtp_host: str
    smtp_port: int
    smtp_user: str
    smtp_password: str
    smtp_from: str
    smtp_use_tls: bool

    # Configurable OpenRouter / external LLM settings for AI Agent.
    openrouter_api_key: str
    openrouter_api_base: str
    openrouter_deepseek: str
    openrouter_gpt6_luna: str
    openrouter_anthropic_haiku_5_5: str
    llm_timeout: float

    # Configurable telemetry, alerting, VPS capacity budget, and public presence settings.
    alert_webhook_url: str
    alert_email_to: str
    alert_cooldown_seconds: int
    alert_cpu_pct: float
    alert_ram_pct: float
    alert_disk_pct: float
    vps_cpu_cores: int
    vps_ram_gb: float
    db_max_disk_gb: float
    show_public_online: bool

    allowed_origins: tuple[str, ...]
    mode: str = "server"
    local_config_path: str = "/app/config/knn.local.toml"

    @property
    def is_production(self) -> bool:
        return self.env == "production"

    @property
    def is_local_mode(self) -> bool:
        return self.mode == "local"

    @property
    def google_oauth_enabled(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret and self.google_redirect_uri)

    @property
    def smtp_enabled(self) -> bool:
        return bool(self.smtp_host and self.smtp_user and self.smtp_password)

    @property
    def llm_configured(self) -> bool:
        return bool(self.openrouter_api_key)


def load_llm_runtime_config() -> dict[str, str | float | bool]:
    """Resolve OpenRouter / legacy LLM settings from current environment."""
    raw_or_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    raw_legacy_key = os.environ.get("KNN_LLM_API_KEY", "").strip()
    if raw_or_key:
        api_key = raw_or_key
        api_base = os.environ.get("OPENROUTER_API_BASE", "").strip() or "https://openrouter.ai/api/v1"
    elif raw_legacy_key:
        api_key = raw_legacy_key
        api_base = (
            os.environ.get("OPENROUTER_API_BASE", "").strip()
            or os.environ.get("KNN_LLM_API_BASE", "").strip()
            or "https://api.openai.com/v1"
        )
    else:
        api_key = ""
        api_base = os.environ.get("OPENROUTER_API_BASE", "").strip() or "https://openrouter.ai/api/v1"

    deepseek = os.environ.get("OPENROUTER_DEEPSEEK", "").strip() or "deepseek/deepseek-v4-flash"
    gpt6_luna = os.environ.get("OPENROUTER_GPT6_LUNA", "").strip() or "openai/gpt-6-luna"
    haiku_5_5 = (
        os.environ.get("OPENROUTER_ANTHROPIC_HAIKY_5-5", "").strip()
        or os.environ.get("OPENROUTER_ANTHROPIC_HAIKU_5_5", "").strip()
        or "anthropic/claude-haiku-5.5"
    )
    raw_timeout = os.environ.get("LLM_TIMEOUT", "60").strip() or "60"
    try:
        llm_timeout = max(1.0, float(raw_timeout))
    except ValueError:
        llm_timeout = 60.0

    return {
        "api_key": api_key,
        "api_base": api_base,
        "deepseek": deepseek,
        "gpt6_luna": gpt6_luna,
        "haiku_5_5": haiku_5_5,
        "llm_timeout": llm_timeout,
        "llm_configured": bool(api_key),
    }


def validate_production_settings(cfg: Settings) -> None:
    """Fail fast in production when insecure default secrets or weak JWT secrets are configured."""
    if not cfg.is_production:
        return
    issues: list[str] = []
    if cfg.jwt_secret == "dev-insecure-change-me" or len(cfg.jwt_secret) < 32:
        issues.append("KNN_JWT_SECRET must be changed from the default and be at least 32 characters long.")
    if cfg.admin_password == "Admin12345!":
        issues.append("KNN_ADMIN_PASSWORD must not use the default password 'Admin12345!' in production.")
    if issues:
        raise RuntimeError("Insecure production configuration detected: " + " ".join(issues))


def load_settings() -> Settings:
    env = os.environ.get("KNN_ENV", "development").strip().lower() or "development"
    raw_mode = os.environ.get("KNN_MODE", "server").strip().lower() or "server"
    mode = "local" if raw_mode == "local" else "server"
    local_config_path = os.environ.get("KNN_LOCAL_CONFIG_PATH", "/app/config/knn.local.toml").strip() or "/app/config/knn.local.toml"
    is_prod = env == "production"
    # Fail-safe: never allow dev_otp in production regardless of KNN_DEV_OTP.
    dev_otp = False if is_prod else _bool_env("KNN_DEV_OTP", default=True)
    enable_docs = _bool_env("KNN_ENABLE_DOCS", default=not is_prod)
    llm_cfg = load_llm_runtime_config()

    origins = tuple(
        item.strip()
        for item in os.environ.get(
            "KNN_ALLOWED_ORIGINS",
            "http://127.0.0.1:3000,http://localhost:3000,http://127.0.0.1:8000,http://localhost:8000",
        ).split(",")
        if item.strip()
    )
    return Settings(
        env=env,
        enable_docs=enable_docs,
        jwt_secret=os.environ.get("KNN_JWT_SECRET", "dev-insecure-change-me"),
        jwt_algorithm=os.environ.get("KNN_JWT_ALGORITHM", "HS256"),
        access_token_minutes=int(os.environ.get("KNN_ACCESS_TOKEN_MINUTES", "30")),
        refresh_token_days=int(os.environ.get("KNN_REFRESH_TOKEN_DAYS", "14")),
        user_repo_quota=int(os.environ.get("KNN_USER_REPO_QUOTA", "2")),
        node_quota=int(os.environ.get("KNN_NODE_QUOTA", "500")),
        otp_ttl_minutes=int(os.environ.get("KNN_OTP_TTL_MINUTES", "10")),
        otp_max_attempts=int(os.environ.get("KNN_OTP_MAX_ATTEMPTS", "5")),
        dev_otp=dev_otp,
        rate_limit_enabled=_bool_env("KNN_RATE_LIMIT_ENABLED", default=True),
        rl_auth_per_min=int(os.environ.get("KNN_RL_AUTH_PER_MIN", "45")),
        rl_ai_per_min=int(os.environ.get("KNN_RL_AI_PER_MIN", "30")),
        rl_import_per_min=int(os.environ.get("KNN_RL_IMPORT_PER_MIN", "15")),
        rl_general_per_min=int(os.environ.get("KNN_RL_GENERAL_PER_MIN", "300")),
        max_json_body_bytes=int(os.environ.get("KNN_MAX_JSON_BODY_BYTES", "524288")),
        max_import_body_bytes=int(os.environ.get("KNN_MAX_IMPORT_BODY_BYTES", "10485760")),
        max_mcp_body_bytes=int(os.environ.get("KNN_MAX_MCP_BODY_BYTES", "2097152")),
        mcp_default_profile=(
            "full"
            if os.environ.get("KNN_MCP_DEFAULT_PROFILE", "compact").strip().lower() == "full"
            else "compact"
        ),
        admin_email=os.environ.get("KNN_ADMIN_EMAIL", "").strip(),
        admin_username=os.environ.get("KNN_ADMIN_USERNAME", "admin").strip(),
        admin_password=os.environ.get("KNN_ADMIN_PASSWORD", ""),
        pg_host=os.environ.get("PGHOST", "db"),
        pg_port=int(os.environ.get("PGPORT", "5432")),
        pg_database=os.environ.get("PGDATABASE", "knn"),
        pg_user=os.environ.get("PGUSER", "knn_app"),
        pg_password=_read_db_password(),
        redis_url=os.environ.get("REDIS_URL", "redis://redis:6379/0"),
        cache_ttl_seconds=int(os.environ.get("KNN_CACHE_TTL_SECONDS", "60")),
        google_client_id=os.environ.get("GOOGLE_OAUTH_CLIENT_ID", "").strip(),
        google_client_secret=os.environ.get("GOOGLE_OAUTH_CLIENT_SECRET", "").strip(),
        google_redirect_uri=os.environ.get(
            "GOOGLE_OAUTH_REDIRECT_URI",
            "http://127.0.0.1:3000/api/v1/auth/oauth/google/callback",
        ).strip(),
        smtp_host=os.environ.get("KNN_SMTP_HOST", "").strip(),
        smtp_port=int(os.environ.get("KNN_SMTP_PORT", "587")),
        smtp_user=os.environ.get("KNN_SMTP_USER", "").strip(),
        smtp_password="".join(os.environ.get("KNN_SMTP_PASSWORD", "").split()),
        smtp_from=os.environ.get("KNN_SMTP_FROM", "").strip(),
        smtp_use_tls=_bool_env("KNN_SMTP_USE_TLS", default=True),
        openrouter_api_key=str(llm_cfg["api_key"]),
        openrouter_api_base=str(llm_cfg["api_base"]),
        openrouter_deepseek=str(llm_cfg["deepseek"]),
        openrouter_gpt6_luna=str(llm_cfg["gpt6_luna"]),
        openrouter_anthropic_haiku_5_5=str(llm_cfg["haiku_5_5"]),
        llm_timeout=float(llm_cfg["llm_timeout"]),
        alert_webhook_url=os.environ.get("KNN_ALERT_WEBHOOK_URL", "").strip(),
        alert_email_to=os.environ.get("KNN_ALERT_EMAIL_TO", "").strip(),
        alert_cooldown_seconds=int(os.environ.get("KNN_ALERT_COOLDOWN_SECONDS", "900")),
        alert_cpu_pct=float(os.environ.get("KNN_ALERT_CPU_PCT", "85.0")),
        alert_ram_pct=float(os.environ.get("KNN_ALERT_RAM_PCT", "90.0")),
        alert_disk_pct=float(os.environ.get("KNN_ALERT_DISK_PCT", "85.0")),
        vps_cpu_cores=max(1, int(os.environ.get("KNN_VPS_CPU_CORES", "2"))),
        vps_ram_gb=max(0.5, float(os.environ.get("KNN_VPS_RAM_GB", "4.0"))),
        db_max_disk_gb=max(0.5, float(os.environ.get("KNN_DB_MAX_DISK_GB", "15.0"))),
        show_public_online=_bool_env("KNN_SHOW_PUBLIC_ONLINE", default=False),
        allowed_origins=origins,
        mode=mode,
        local_config_path=local_config_path,
    )


settings = load_settings()
