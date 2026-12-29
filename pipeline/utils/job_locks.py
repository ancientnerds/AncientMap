# SPDX-License-Identifier: AGPL-3.0-only
"""Shared Postgres advisory locks for API jobs and standalone pipeline commands."""

from __future__ import annotations

import logging
import zlib
from collections.abc import Callable
from typing import Any

from sqlalchemy import text

from pipeline.database import engine

logger = logging.getLogger(__name__)

#: First key of every advisory lock this module takes ("AN" in ASCII), so these locks
#: never collide with a lock some other code takes with a single bigint key.
LOCK_NAMESPACE = 0x414E

REBUILD_STATIC_JOB = "rebuild-static"


class JobAlreadyRunning(Exception):
    """Another instance (or this one) holds the job's lock."""


def lock_id(name: str) -> int:
    """Second advisory-lock key for ``name``: a stable, positive int4.

    Positive so that pg_locks (which reports the keys as unsigned oids) can be compared
    with it directly.
    """
    return zlib.crc32(name.encode("utf-8")) & 0x7FFFFFFF


class InstanceLock:
    """A Postgres advisory lock that holds across threads and across API instances.

    ``connect`` returns a new SQLAlchemy Connection; tests inject a fake. The lock lives on
    that connection's database session, so it is held from ``try_acquire()`` until
    ``release()`` - or until the process dies and the connection with it.
    """

    def __init__(self, name: str, connect: Callable[[], Any] | None = None) -> None:
        self.name = name
        self.key = lock_id(name)
        self._connect = connect or (
            lambda: engine.connect().execution_options(isolation_level="AUTOCOMMIT")
        )
        self._conn: Any = None

    def _lock_query(self, conn: Any, statement: str) -> bool:
        try:
            return conn.execute(text(statement), {"ns": LOCK_NAMESPACE, "key": self.key}).scalar()
        except BaseException:
            # A lost reply can leave the physical session holding a lock. A
            # normal close would put that session back into SQLAlchemy's pool.
            if hasattr(conn, "invalidate"):
                conn.invalidate()
            raise

    def try_acquire(self) -> bool:
        if self._conn is not None:
            raise RuntimeError(f"lock {self.name!r} is already held by this object")
        conn = self._connect()
        try:
            if not self._lock_query(conn, "SELECT pg_try_advisory_lock(:ns, :key)"):
                return False
            self._conn = conn
            return True
        finally:
            if self._conn is not conn:
                conn.close()

    def release(self) -> None:
        if self._conn is None:
            raise RuntimeError(f"lock {self.name!r} is not held")
        conn, self._conn = self._conn, None
        try:
            released = self._lock_query(conn, "SELECT pg_advisory_unlock(:ns, :key)")
            if not released:
                # Postgres says this session did not hold it: the connection was replaced
                # underneath us. Loud, because the mutual exclusion was not what we thought.
                logger.error("[JOB] advisory lock %s was not held at release", self.name)
        finally:
            conn.close()
