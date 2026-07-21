"""Director approvals for sensitive writes.

An approval is bound to the exact request: the staff member who asked, the
operation, and a hash of its arguments. Changing the amount after a director
said yes makes the approval useless.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from typing import Any

from provider_desk.domain import store
from provider_desk.domain.errors import Denied, Invalid, NotFound
from provider_desk.domain.store import Actor, dollars
from provider_desk.world.clock import Clock


def args_hash(tool: str, op: str, args: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps([tool, op, args], sort_keys=True).encode()).hexdigest()


def describe(conn: sqlite3.Connection, tool: str, op: str, a: dict[str, Any]) -> str:
    def kid() -> str:
        k = store.child(conn, a["child_id"])
        return f"{k['first_name']} {k['last_name']}"

    if (tool, op) in {("billing", "refund"), ("billing", "credit")}:
        fam = store.family(conn, a["family_id"])["name"]
        verb = "Refund" if op == "refund" else "Credit"
        return f"{verb} the {fam} {dollars(round(a['amount'] * 100))}: {a['memo']}"
    if (tool, op) == ("enrollment", "enroll"):
        room = store.classroom(conn, a["classroom_id"])["name"]
        return f"Enroll {a['first_name']} {a['last_name']} in {room} from {a['start_date']}"
    if (tool, op) == ("enrollment", "withdraw"):
        return f"Withdraw {kid()} effective {a['end_date']}"
    if (tool, op) == ("pickups", "add"):
        return f"Add {a['name']} ({a['relation']}) to {kid()}'s pickup list"
    if (tool, op) == ("pickups", "remove"):
        p = store.pickup(conn, a["pickup_id"])
        k = store.child(conn, p["child_id"])
        return f"Remove {p['name']} from {k['first_name']} {k['last_name']}'s pickup list"
    if (tool, op) == ("messages", "send"):
        return f"Send a message to {len(a['guardian_ids'])} guardians in several families"
    return f"{tool}.{op}"


def request(
    conn: sqlite3.Connection,
    actor: Actor,
    tool: str,
    op: str,
    args: dict[str, Any],
    clock: Clock,
    key: str | None = None,
) -> dict[str, Any]:
    # A replayed request (the same key) returns the approval it already made.
    aid = "a" + (hashlib.sha256(key.encode()).hexdigest()[:12] if key else uuid.uuid4().hex[:12])
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute(
            "INSERT OR IGNORE INTO approvals"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', NULL, ?, ?, ?)",
            (
                aid,
                actor.center_id,
                actor.staff_id,
                tool,
                op,
                json.dumps(args, sort_keys=True),
                args_hash(tool, op, args),
                describe(conn, tool, op, args),
                clock.stamp(),
                clock.later(24),
                key.split(":")[0] if key else None,
            ),
        )
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return get(conn, aid)


def get(conn: sqlite3.Connection, approval_id: str) -> dict[str, Any]:
    r = conn.execute("SELECT * FROM approvals WHERE id = ?", (approval_id,)).fetchone()
    if r is None:
        raise NotFound(f"no approval {approval_id}")
    return store.row(r)


def decide(
    conn: sqlite3.Connection, staff_id: str, approval_id: str, approve: bool
) -> dict[str, Any]:
    director = store.actor(conn, staff_id)
    conn.execute("BEGIN IMMEDIATE")
    try:
        a = get(conn, approval_id)
        if director.role != "director" or director.center_id != a["center_id"]:
            raise Denied("approval", "only a director of this center can decide")
        if director.staff_id == a["requested_by"]:
            raise Denied("approval", "a request cannot be approved by the person who made it")
        if a["status"] != "pending":
            raise Invalid(f"this request was already {a['status']}")
        conn.execute(
            "UPDATE approvals SET status = ?, decided_by = ? WHERE id = ?",
            ("approved" if approve else "denied", staff_id, approval_id),
        )
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return get(conn, approval_id)


def pending(conn: sqlite3.Connection, center_id: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT a.*, s.name AS requested_by_name FROM approvals a"
        " JOIN staff s ON s.id = a.requested_by"
        " WHERE a.center_id = ? AND a.status = 'pending' ORDER BY a.requested_at, a.id",
        (center_id,),
    ).fetchall()
    return [store.row(r) for r in rows]
