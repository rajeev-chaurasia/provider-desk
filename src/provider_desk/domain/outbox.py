"""Hands outbox rows to the sender. A row is delivered at most once, keyed by
its outbox key, however many times the worker is run or retried."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable

from provider_desk.world.clock import WORLD, Clock

Sender = Callable[[str, str, str], None]


def deliver(conn: sqlite3.Connection, send: Sender, clock: Clock = WORLD) -> int:
    rows = conn.execute(
        "SELECT o.key, o.guardian_id, o.body FROM outbox o"
        " LEFT JOIN deliveries d ON d.outbox_key = o.key WHERE d.outbox_key IS NULL ORDER BY o.id"
    ).fetchall()
    n = 0
    for key, guardian_id, body in rows:
        conn.execute("BEGIN IMMEDIATE")
        try:
            claimed = conn.execute(
                "INSERT OR IGNORE INTO deliveries VALUES (?, ?)", (key, clock.stamp())
            ).rowcount
            if claimed:
                # The sender gets the outbox key as its own idempotency key, so a
                # crash after sending but before this commit is not a second text.
                send(key, guardian_id, body)
                n += 1
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
    return n
