"""Redis cache, JWT revocation list, and lightweight rate-limit helper."""

import json
import logging
from typing import Any

import redis

from knn.core.config import settings

logger = logging.getLogger(__name__)


class RedisCache:
    def __init__(self, url: str):
        self._client = redis.Redis.from_url(url, decode_responses=True, socket_connect_timeout=2, socket_timeout=2)

    def ping(self) -> bool:
        try:
            return bool(self._client.ping())
        except Exception as exc:
            logger.warning("Redis ping failed: %s", exc)
            return False

    def get_json(self, key: str) -> Any | None:
        try:
            raw = self._client.get(key)
            return json.loads(raw) if raw is not None else None
        except Exception as exc:
            logger.warning("Redis get failed key=%s err=%s", key, exc)
            return None

    def set_json(self, key: str, value: Any, ttl_seconds: int | None = None) -> None:
        ttl = ttl_seconds if ttl_seconds is not None else settings.cache_ttl_seconds
        try:
            self._client.setex(key, ttl, json.dumps(value, default=str))
        except Exception as exc:
            logger.warning("Redis set failed key=%s err=%s", key, exc)

    def delete(self, *keys: str) -> None:
        if not keys:
            return
        try:
            self._client.delete(*keys)
        except Exception as exc:
            logger.warning("Redis delete failed err=%s", exc)

    def delete_prefix(self, prefix: str) -> None:
        try:
            keys = list(self._client.scan_iter(match=f"{prefix}*"))
            if keys:
                self._client.delete(*keys)
        except Exception as exc:
            logger.warning("Redis delete_prefix failed prefix=%s err=%s", prefix, exc)

    def revoke_jti(self, jti: str, ttl_seconds: int) -> None:
        try:
            self._client.setex(f"knn:revoked_jti:{jti}", max(ttl_seconds, 60), "1")
        except Exception as exc:
            logger.warning("Redis revoke_jti failed err=%s", exc)

    def is_jti_revoked(self, jti: str) -> bool:
        try:
            return bool(self._client.exists(f"knn:revoked_jti:{jti}"))
        except Exception as exc:
            logger.warning("Redis is_jti_revoked failed err=%s", exc)
            return False

    def set_oauth_state(self, state: str, ttl_seconds: int = 300) -> None:
        try:
            self._client.setex(f"knn:oauth_state:{state}", ttl_seconds, "1")
        except Exception as exc:
            logger.warning("Redis set_oauth_state failed err=%s", exc)

    def consume_oauth_state(self, state: str) -> bool:
        key = f"knn:oauth_state:{state}"
        try:
            deleted = self._client.delete(key)
            return bool(deleted)
        except Exception as exc:
            logger.warning("Redis consume_oauth_state failed err=%s", exc)
            return False

    def check_rate_limit_info(self, bucket: str, max_hits: int, window_seconds: int) -> tuple[bool, int, int]:
        """Return (allowed, remaining, retry_after_seconds) for a fixed-window bucket."""
        if max_hits <= 0:
            return False, 0, max(window_seconds, 1)
        key = f"knn:rl:{bucket}"
        try:
            current = int(self._client.incr(key))
            if current == 1:
                self._client.expire(key, window_seconds)
                ttl = window_seconds
            else:
                ttl = int(self._client.ttl(key))
                if ttl < 0:
                    self._client.expire(key, window_seconds)
                    ttl = window_seconds
            allowed = current <= max_hits
            remaining = max(0, max_hits - current)
            retry_after = max(1, ttl) if not allowed else 0
            return allowed, remaining, retry_after
        except Exception as exc:
            logger.warning("Redis rate limit fallback key=%s err=%s", key, exc)
            return True, max_hits, 0

    def check_rate_limit(self, bucket: str, max_hits: int, window_seconds: int) -> bool:
        """Return True if within limit, False if rate-limited."""
        allowed, _, _ = self.check_rate_limit_info(bucket, max_hits, window_seconds)
        return allowed

    # Convenience cache invalidation helpers for repo & community snapshots.
    def invalidate_repo(self, repo_id: str) -> None:
        self.delete(f"knn:snapshot:{repo_id}")
        self.delete_prefix("knn:community:")


cache = RedisCache(settings.redis_url)
