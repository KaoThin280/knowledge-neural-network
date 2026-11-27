"""Audit logging helper with sensitive-key sanitization."""

from __future__ import annotations

import json
from typing import Any
from uuid import UUID

_SENSITIVE_KEYWORDS = (
    "password",
    "passwd",
    "token",
    "otp",
    "secret",
    "authorization",
    "cookie",
    "api_key",
    "apikey",
    "private_key",
    "code_hash",
)


def _is_sensitive_key(key: str) -> bool:
    lowered = key.lower()
    return any(word in lowered for word in _SENSITIVE_KEYWORDS)


def _sanitize_value(value: Any) -> Any:
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for k, v in value.items():
            key_str = str(k)
            if _is_sensitive_key(key_str):
                continue
            cleaned[key_str] = _sanitize_value(v)
        return cleaned
    if isinstance(value, (list, tuple)):
        return [_sanitize_value(item) for item in value]
    return value


def _optional_uuid(value: str | None) -> str | None:
    if value is None or value == "":
        return None
    try:
        return str(UUID(str(value)))
    except (ValueError, AttributeError):
        return None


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
    """Insert a sanitized audit entry into audit_logs."""
    safe_metadata = _sanitize_value(metadata) if isinstance(metadata, dict) else {}
    conn.execute(
        """
        INSERT INTO audit_logs (
            actor_id, action, resource_type, resource_id,
            source, result, request_id, metadata
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb)
        """,
        (
            _optional_uuid(actor_id),
            str(action),
            str(resource_type),
            _optional_uuid(resource_id),
            str(source),
            str(result),
            str(request_id or ""),
            json.dumps(safe_metadata, default=str),
        ),
    )
