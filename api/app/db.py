from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import os
from queue import Empty, Full, LifoQueue
from threading import Semaphore

import psycopg
from psycopg.pq import TransactionStatus
from psycopg.rows import tuple_row
from yhelper_shared.db import connect as connect_with_timeouts

from app.config import DATABASE_URL

_POOL_MAX_SIZE = max(2, int(os.getenv("API_DB_POOL_MAX_SIZE", "16")))
_POOL_TIMEOUT_SEC = max(1.0, float(os.getenv("API_DB_POOL_TIMEOUT_SEC", "10")))

_pool: LifoQueue[psycopg.Connection] = LifoQueue(maxsize=_POOL_MAX_SIZE)
_slots = Semaphore(_POOL_MAX_SIZE)


def _open_connection() -> psycopg.Connection:
    return connect_with_timeouts(
        DATABASE_URL,
        statement_timeout_ms=15000,
        lock_timeout_ms=2000,
        idle_transaction_timeout_ms=90000,
    )


def _discard(conn: psycopg.Connection) -> None:
    try:
        conn.close()
    except Exception:
        pass


def _acquire() -> psycopg.Connection:
    while True:
        try:
            conn = _pool.get_nowait()
        except Empty:
            return _open_connection()
        if not conn.closed and not conn.broken and conn.info.transaction_status == TransactionStatus.IDLE:
            return conn
        _discard(conn)


@contextmanager
def connect(*, row_factory=tuple_row) -> Iterator[psycopg.Connection]:
    if not _slots.acquire(timeout=_POOL_TIMEOUT_SEC):
        raise TimeoutError(f"Timed out waiting for API database connection after {_POOL_TIMEOUT_SEC:.1f}s")
    conn: psycopg.Connection | None = None
    try:
        conn = _acquire()
        conn.row_factory = row_factory
        try:
            yield conn
            if not conn.closed and conn.info.transaction_status != TransactionStatus.IDLE:
                conn.commit()
        except BaseException:
            if not conn.closed:
                try:
                    conn.rollback()
                except Exception:
                    _discard(conn)
                    conn = None
            raise
    finally:
        if conn is not None:
            if not conn.closed and not conn.broken and conn.info.transaction_status == TransactionStatus.IDLE:
                conn.row_factory = tuple_row
                try:
                    _pool.put_nowait(conn)
                except Full:
                    _discard(conn)
            else:
                _discard(conn)
        _slots.release()
