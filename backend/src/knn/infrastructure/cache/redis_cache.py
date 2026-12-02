"""Redis cache, JWT revocation list, and lightweight rate-limit helper."""

from collections import deque
import json
import logging
import math
import threading
import time
from typing import Any

import redis

from knn.core.config import settings

logger = logging.getLogger(__name__)


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return round(float(sorted_vals[0]), 2)
    rank = (pct / 100.0) * (len(sorted_vals) - 1)
    lo = int(math.floor(rank))
    hi = int(math.ceil(rank))
    if lo == hi:
        return round(float(sorted_vals[lo]), 2)
    weight = rank - lo
    val = sorted_vals[lo] * (1.0 - weight) + sorted_vals[hi] * weight
    return round(float(val), 2)


class RedisCache:
    def __init__(self, url: str):
        self._client = redis.Redis.from_url(url, decode_responses=True, socket_connect_timeout=2, socket_timeout=2)
        self._lock = threading.Lock()
        self._presence_users: dict[str, float] = {}
        self._presence_guests: dict[str, float] = {}
        self._presence_redis_sent: dict[tuple[bool, str], float] = {}
        self._request_samples: deque[tuple[float, str, int, float]] = deque(maxlen=2000)
        self._view_dedup: dict[tuple[str, str], float] = {}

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

    # Real-time presence, traffic telemetry, Redis health, and view deduplication.
    def record_presence(self, member_id: str, *, is_authenticated: bool) -> None:
        member = (member_id or "").strip()
        if not member:
            return
        now = time.time()
        should_write_redis = False
        with self._lock:
            local_map = self._presence_users if is_authenticated else self._presence_guests
            local_map[member] = now
            if len(local_map) > 5000:
                cutoff = now - 300.0
                stale = [k for k, ts in local_map.items() if ts < cutoff]
                for k in stale:
                    local_map.pop(k, None)

            throttle_key = (is_authenticated, member)
            last_sent = self._presence_redis_sent.get(throttle_key, 0.0)
            if now - last_sent >= 15.0:
                self._presence_redis_sent[throttle_key] = now
                should_write_redis = True
                if len(self._presence_redis_sent) > 10000:
                    cutoff = now - 300.0
                    stale_keys = [k for k, ts in self._presence_redis_sent.items() if ts < cutoff]
                    for k in stale_keys:
                        self._presence_redis_sent.pop(k, None)

        if not should_write_redis:
            return

        zset_key = "knn:presence:users" if is_authenticated else "knn:presence:guests"
        try:
            pipe = self._client.pipeline(transaction=False)
            pipe.zadd(zset_key, {member: now})
            pipe.zremrangebyscore(zset_key, "-inf", now - 300.0)
            pipe.expire(zset_key, 600)
            pipe.execute()
        except Exception as exc:
            logger.debug("Redis record_presence fallback key=%s err=%s", zset_key, exc)

    def get_online_counts(self, window_seconds: int = 90) -> dict:
        window = max(1, int(window_seconds))
        now = time.time()
        cutoff = now - window
        try:
            pipe = self._client.pipeline(transaction=False)
            pipe.zcount("knn:presence:users", cutoff, "+inf")
            pipe.zcount("knn:presence:guests", cutoff, "+inf")
            users_count, guests_count = pipe.execute()
            online_users = int(users_count or 0)
            online_guests = int(guests_count or 0)
        except Exception as exc:
            logger.debug("Redis get_online_counts fallback err=%s", exc)
            with self._lock:
                online_users = sum(1 for ts in self._presence_users.values() if ts >= cutoff)
                online_guests = sum(1 for ts in self._presence_guests.values() if ts >= cutoff)
        return {
            "online_users": online_users,
            "online_guests": online_guests,
            "online_total": online_users + online_guests,
            "window_seconds": window,
        }

    def record_request_metric(self, route_group: str, status_code: int, latency_ms: float) -> None:
        now = time.time()
        group = (route_group or "general").strip() or "general"
        code = int(status_code)
        lat = max(0.0, float(latency_ms))
        with self._lock:
            self._request_samples.append((now, group, code, lat))

        epoch_min = int(now // 60)
        key = f"knn:metrics:min:{epoch_min}"
        try:
            pipe = self._client.pipeline(transaction=False)
            pipe.hincrby(key, "total", 1)
            if 400 <= code < 500:
                pipe.hincrby(key, "err_4xx", 1)
            elif code >= 500:
                pipe.hincrby(key, "err_5xx", 1)
            pipe.hincrby(key, f"g:{group}", 1)
            pipe.expire(key, 3600)
            pipe.execute()
        except Exception as exc:
            logger.debug("Redis record_request_metric fallback err=%s", exc)

    def get_live_traffic_metrics(self, minutes: int = 5) -> dict:
        window_minutes = max(1, min(int(minutes), 60))
        now = time.time()
        cutoff = now - (window_minutes * 60.0)

        with self._lock:
            samples = [s for s in self._request_samples if s[0] >= cutoff]

        latencies = sorted(s[3] for s in samples)
        local_total = len(samples)
        local_4xx = sum(1 for s in samples if 400 <= s[2] < 500)
        local_5xx = sum(1 for s in samples if s[2] >= 500)

        group_latencies: dict[str, list[float]] = {}
        for _, grp, _, lat in samples:
            group_latencies.setdefault(grp, []).append(lat)

        redis_total = 0
        redis_4xx = 0
        redis_5xx = 0
        redis_groups: dict[str, int] = {}
        try:
            cur_min = int(now // 60)
            pipe = self._client.pipeline(transaction=False)
            for offset in range(window_minutes):
                pipe.hgetall(f"knn:metrics:min:{cur_min - offset}")
            buckets = pipe.execute()
            for bucket in buckets:
                if not isinstance(bucket, dict):
                    continue
                redis_total += int(bucket.get("total", 0) or 0)
                redis_4xx += int(bucket.get("err_4xx", 0) or 0)
                redis_5xx += int(bucket.get("err_5xx", 0) or 0)
                for field, raw_val in bucket.items():
                    if field.startswith("g:"):
                        grp = field[2:]
                        redis_groups[grp] = redis_groups.get(grp, 0) + int(raw_val or 0)
        except Exception as exc:
            logger.debug("Redis get_live_traffic_metrics fallback err=%s", exc)

        total_requests = max(local_total, redis_total)
        error_4xx = max(local_4xx, redis_4xx)
        error_5xx = max(local_5xx, redis_5xx)

        all_groups = set(group_latencies) | set(redis_groups)
        by_group: dict[str, dict] = {}
        for grp in sorted(all_groups):
            g_lats = sorted(group_latencies.get(grp, []))
            by_group[grp] = {
                "count": max(len(g_lats), redis_groups.get(grp, 0)),
                "p95_ms": _percentile(g_lats, 95.0),
            }

        rpm = round(total_requests / window_minutes, 2)
        rps = round(total_requests / (window_minutes * 60.0), 3)
        error_5xx_pct = round((error_5xx / total_requests) * 100.0, 2) if total_requests > 0 else 0.0

        return {
            "window_minutes": window_minutes,
            "total_requests": total_requests,
            "rpm": rpm,
            "rps": rps,
            "error_4xx": error_4xx,
            "error_5xx": error_5xx,
            "error_5xx_pct": error_5xx_pct,
            "p50_ms": _percentile(latencies, 50.0),
            "p95_ms": _percentile(latencies, 95.0),
            "p99_ms": _percentile(latencies, 99.0),
            "by_group": by_group,
        }

    def get_redis_health_metrics(self) -> dict:
        try:
            mem = self._client.info("memory") or {}
            stats = self._client.info("stats") or {}
            clients = self._client.info("clients") or {}
            used_bytes = float(mem.get("used_memory", 0) or 0)
            max_bytes = float(mem.get("maxmemory", 0) or 0)
            evicted = int(stats.get("evicted_keys", 0) or 0)
            hits = int(stats.get("keyspace_hits", 0) or 0)
            misses = int(stats.get("keyspace_misses", 0) or 0)
            total_ops = hits + misses
            hit_ratio = round((hits / total_ops) * 100.0, 2) if total_ops > 0 else 100.0
            connected = int(clients.get("connected_clients", 0) or 0)
            return {
                "ok": True,
                "used_memory_mb": round(used_bytes / (1024 * 1024), 2),
                "maxmemory_mb": round(max_bytes / (1024 * 1024), 2),
                "evicted_keys": evicted,
                "keyspace_hits": hits,
                "keyspace_misses": misses,
                "hit_ratio_pct": hit_ratio,
                "connected_clients": connected,
            }
        except Exception as exc:
            logger.warning("Redis get_redis_health_metrics failed err=%s", exc)
            return {
                "ok": False,
                "used_memory_mb": 0.0,
                "maxmemory_mb": 0.0,
                "evicted_keys": 0,
                "keyspace_hits": 0,
                "keyspace_misses": 0,
                "hit_ratio_pct": 0.0,
                "connected_clients": 0,
            }

    def record_repo_view(self, repo_id: str, viewer_key: str, ttl_seconds: int = 600) -> bool:
        ttl = max(1, int(ttl_seconds))
        key = f"knn:view:{repo_id}:{viewer_key}"
        try:
            created = self._client.set(key, "1", nx=True, ex=ttl)
            return bool(created)
        except Exception as exc:
            logger.debug("Redis record_repo_view fallback key=%s err=%s", key, exc)
            now = time.time()
            dedup_key = (str(repo_id), str(viewer_key))
            with self._lock:
                if len(self._view_dedup) > 10000:
                    expired = [k for k, exp in self._view_dedup.items() if exp <= now]
                    for k in expired:
                        self._view_dedup.pop(k, None)
                exp_ts = self._view_dedup.get(dedup_key, 0.0)
                if exp_ts > now:
                    return False
                self._view_dedup[dedup_key] = now + ttl
                return True


cache = RedisCache(settings.redis_url)
