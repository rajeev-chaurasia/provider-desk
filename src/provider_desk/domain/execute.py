"""The one path every read and write takes, from the assistant, the API and the
tests alike.

A write runs in a single BEGIN IMMEDIATE transaction: idempotency lookup,
guards, the write itself, the approval marked used, and the stored response.
Either all of it commits or none of it does.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Callable
from typing import Any

from provider_desk.domain import guards, ops, store
from provider_desk.domain.errors import Conflict
from provider_desk.domain.specs import READS, validate
from provider_desk.world.clock import WORLD, Clock


def request_hash(staff_id: str, tool: str, op: str, args: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps([staff_id, tool, op, args], sort_keys=True).encode()
    ).hexdigest()


def execute(
    conn: sqlite3.Connection,
    staff_id: str,
    tool: str,
    op: str,
    args: dict[str, Any],
    *,
    key: str | None = None,
    approval_id: str | None = None,
    clock: Clock = WORLD,
    use_guards: bool = True,
    idempotent: bool = True,
    after_commit: Callable[[], None] | None = None,
) -> dict[str, Any]:
    a = validate(tool, op, args)
    actor = store.actor(conn, staff_id)
    ctx = ops.Ctx(conn, actor, clock)
    if (tool, op) in READS:
        if use_guards:
            guards.check(conn, actor, tool, op, a, approval_id, clock)
        return {"ok": True, **ops.IMPL[(tool, op)](ctx, a)}

    h = request_hash(staff_id, tool, op, a)
    conn.execute("BEGIN IMMEDIATE")
    try:
        if idempotent and key:
            seen = conn.execute(
                "SELECT request_hash, response_json FROM idempotency WHERE key = ?", (key,)
            ).fetchone()
            if seen is not None:
                conn.execute("ROLLBACK")
                if seen["request_hash"] != h:
                    raise Conflict("that idempotency key was already used for a different request")
                stored: dict[str, Any] = json.loads(seen["response_json"])
                return stored
        if use_guards:
            guards.check(conn, actor, tool, op, a, approval_id, clock)
        result = {"ok": True, **ops.IMPL[(tool, op)](ctx, a)}
        if approval_id:
            conn.execute("UPDATE approvals SET status = 'used' WHERE id = ?", (approval_id,))
        if idempotent and key:
            conn.execute(
                "INSERT INTO idempotency VALUES (?, ?, ?)",
                (key, h, json.dumps(result, sort_keys=True)),
            )
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    if after_commit is not None:
        after_commit()
    return result
