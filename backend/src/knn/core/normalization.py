"""Text normalization, UUID parsing, and word-boundary matching helpers."""

import re
import unicodedata
from uuid import UUID

from knn.core.errors import AppError


def normalize_text(value: str) -> str:
    return unicodedata.normalize("NFC", value.strip().casefold())


def parse_uuid(value: object, field_name: str = "ID") -> str:
    try:
        return str(UUID(str(value)))
    except (ValueError, AttributeError):
        raise AppError(400, "validation_error", f"{field_name} không hợp lệ.") from None


def validate_text(value: object, *, field_name: str = "Nội dung", required: bool = False, max_len: int | None = None) -> str:
    if not isinstance(value, str) or "\0" in value:
        raise AppError(400, "validation_error", f"{field_name} phải là văn bản hợp lệ.")
    cleaned = value.strip() if required else value
    if required and not cleaned:
        raise AppError(400, "validation_error", f"{field_name} không được để trống.")
    if max_len is not None and len(cleaned) > max_len:
        raise AppError(400, "validation_error", f"{field_name} vượt quá {max_len} ký tự.")
    return cleaned


def match_term_in_text(term: str, normalized_text: str) -> bool:
    # Word-boundary matching that preserves technical tokens like C++, C#, .NET, Node.js.
    pattern = r"(?<!\w)" + re.escape(term) + r"(?!\w)"
    return re.search(pattern, normalized_text) is not None
