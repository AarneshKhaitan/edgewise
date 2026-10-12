"""Deterministic two-transaction interleavings against a real PostgreSQL.

A race test that merely starts two threads and hopes proves little. These helpers force each
admissible serialisation by holding one transaction open, starting the other, and waiting until
PostgreSQL itself reports it blocked on a lock before releasing the first.
"""

from __future__ import annotations

import threading
import time

import psycopg

from tests.support.db import connect


class Worker:
    """Runs one statement on its own connection in a thread; records the error, if any."""

    def __init__(self, url: str, sql: str, params=None, *, begin_first: bool = False):
        self.conn = connect(url)  # not autocommit: the caller controls commit and rollback
        self.conn.execute("SET lock_timeout = '15s'")
        self.pid = self.conn.info.backend_pid
        self.sql, self.params = sql, params
        self.error: Exception | None = None
        self.done = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        try:
            self.conn.execute(self.sql, self.params)
        except psycopg.Error as exc:
            self.error = exc
        finally:
            self.done.set()

    def start(self) -> Worker:
        self.thread.start()
        return self

    def run_now(self) -> Worker:
        """Execute synchronously (used for the transaction that goes first)."""
        self._run()
        return self

    def join(self, timeout: float = 20.0) -> None:
        self.thread.join(timeout)
        assert not self.thread.is_alive(), "worker did not finish: possible deadlock"

    def commit(self) -> None:
        self.conn.commit()

    def rollback(self) -> None:
        self.conn.rollback()

    def close(self) -> None:
        self.conn.close()


def wait_until_blocked(url: str, pid: int, timeout: float = 10.0) -> None:
    """Block until PostgreSQL reports `pid` waiting on a lock, so the interleaving is real."""
    deadline = time.monotonic() + timeout
    with connect(url, autocommit=True) as admin:
        while time.monotonic() < deadline:
            row = admin.execute(
                "SELECT wait_event_type FROM pg_stat_activity WHERE pid = %s", (pid,)
            ).fetchone()
            if row and row[0] == "Lock":
                return
            time.sleep(0.02)
    raise AssertionError(f"backend {pid} never blocked on a lock: the interleaving did not occur")
