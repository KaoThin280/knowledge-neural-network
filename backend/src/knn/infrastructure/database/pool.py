"""PostgreSQL connection pool and transactional context helper."""

from contextlib import contextmanager
from typing import Iterator

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from knn.core.config import settings

_pool: ConnectionPool | None = None


def init_pool() -> ConnectionPool:
    global _pool
    if _pool is None:
        conninfo = (
            f"host={settings.pg_host} port={settings.pg_port} "
            f"dbname={settings.pg_database} user={settings.pg_user} "
            f"password={settings.pg_password} connect_timeout=5"
        )
        # Keep pool small to stay comfortably within PostgreSQL max_connections=40.
        _pool = ConnectionPool(
            conninfo=conninfo,
            min_size=1,
            max_size=10,
            kwargs={"row_factory": dict_row},
            open=True,
        )
    return _pool


def close_pool() -> None:
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


@contextmanager
def db_transaction() -> Iterator[psycopg.Connection]:
    pool = init_pool()
    with pool.connection() as conn:
        with conn.transaction():
            yield conn


def check_db_health() -> bool:
    try:
        with db_transaction() as conn:
            conn.execute("SELECT 1").fetchone()
        return True
    except Exception:
        return False


def get_pool_metrics() -> dict:
    """Return current psycopg_pool statistics safely."""
    if _pool is None:
        return {
            "initialized": False,
            "pool_size": 0,
            "pool_available": 0,
            "requests_waiting": 0,
            "requests_num": 0,
        }
    try:
        stats = _pool.get_stats() or {}
        return {
            "initialized": True,
            "pool_size": int(stats.get("pool_size", 0)),
            "pool_available": int(stats.get("pool_available", 0)),
            "requests_waiting": int(stats.get("requests_waiting", 0)),
            "requests_num": int(stats.get("requests_num", 0)),
        }
    except Exception:
        return {
            "initialized": True,
            "pool_size": 0,
            "pool_available": 0,
            "requests_waiting": 0,
            "requests_num": 0,
        }
