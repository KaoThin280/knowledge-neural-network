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
