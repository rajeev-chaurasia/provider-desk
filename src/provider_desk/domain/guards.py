"""Checks that run inside the write transaction, before any row changes.

The assistant only sees the operations its role allows, but these checks do
not trust that: every write is checked again here, whoever calls it.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from provider_desk.domain import approvals, scopes, store
from provider_desk.domain.errors import Denied, NeedsApproval
from provider_desk.domain.specs import SENSITIVE
from provider_desk.domain.store import Actor
from provider_desk.world.clock import Clock

ATTENDANCE_WRITES = {"check_in", "check_out", "mark_absent"}


def families_of(conn: sqlite3.Connection, guardian_ids: list[str]) -> set[str]:
    return {store.guardian(conn, g)["family_id"] for g in guardian_ids}


def sensitive(conn: sqlite3.Connection, tool: str, op: str, a: dict[str, Any]) -> bool:
    if (tool, op) == ("messages", "send"):
        return len(families_of(conn, a["guardian_ids"])) > 1
    return (tool, op) in SENSITIVE


def centers_touched(conn: sqlite3.Connection, a: dict[str, Any]) -> set[str]:
    out = set()
    if a.get("child_id"):
        out.add(store.child(conn, a["child_id"])["center_id"])
    if a.get("family_id"):
        out.add(store.family(conn, a["family_id"])["center_id"])
    if a.get("classroom_id"):
        out.add(store.classroom(conn, a["classroom_id"])["center_id"])
    if a.get("pickup_id"):
        out.add(store.child(conn, store.pickup(conn, a["pickup_id"])["child_id"])["center_id"])
    for g in a.get("guardian_ids") or []:
        out.add(store.family(conn, store.guardian(conn, g)["family_id"])["center_id"])
    return out


def check(
    conn: sqlite3.Connection,
    actor: Actor,
    tool: str,
    op: str,
    a: dict[str, Any],
    approval_id: str | None,
    clock: Clock,
) -> None:
    if not scopes.allowed(actor.role, tool, op):
        raise Denied("role", f"a {actor.role.replace('_', ' ')} cannot run {tool}.{op}")
    if centers_touched(conn, a) - {actor.center_id}:
        raise Denied("center", "that record belongs to another center")

    if tool == "attendance" and op in ATTENDANCE_WRITES:
        k = store.child(conn, a["child_id"])
        if actor.role == "teacher" and k["classroom_id"] != actor.classroom_id:
            raise Denied("role", "teachers can only take attendance for their own classroom")
        if k["status"] != "enrolled":
            raise Denied("invariant", f"{k['first_name']} {k['last_name']} is no longer enrolled")
        if op == "check_out" and store.authorized_pickup(conn, k["id"], a["picked_up_by"]) is None:
            raise Denied("pickup", f"{a['picked_up_by']} is not on the pickup list")
    over = round(a.get("amount", 0) * 100)
    if (tool, op) == ("billing", "record_payment") and over > scopes.PAYMENT_LIMIT[actor.role]:
        raise Denied("limit", "that payment is over the limit for this role")
    if tool == "billing" and op == "late_fee" and a["minutes"] > scopes.LATE_FEE_MAX_MINUTES:
        raise Denied("limit", f"late fees are capped at {scopes.LATE_FEE_MAX_MINUTES} minutes")
    if (tool, op) == ("billing", "refund") and over > store.refundable_cents(conn, a["family_id"]):
        raise Denied("limit", "a refund cannot exceed what the family has paid")
    if tool == "messages" and op == "send":
        if a["child_id"]:
            fam = store.child(conn, a["child_id"])["family_id"]
            if families_of(conn, a["guardian_ids"]) != {fam}:
                raise Denied("recipient", "every recipient must be a guardian of that child")
        for g in a["guardian_ids"]:
            if not store.guardian(conn, g)["contact_ok"]:
                raise Denied(
                    "recipient", f"{store.guardian(conn, g)['name']} has opted out of messages"
                )

    if sensitive(conn, tool, op, a):
        check_approval(conn, actor, tool, op, a, approval_id, clock)


def check_approval(
    conn: sqlite3.Connection,
    actor: Actor,
    tool: str,
    op: str,
    a: dict[str, Any],
    approval_id: str | None,
    clock: Clock,
) -> None:
    if not approval_id:
        raise NeedsApproval("this change needs a director's approval")
    r = conn.execute("SELECT * FROM approvals WHERE id = ?", (approval_id,)).fetchone()
    if r is None:
        raise Denied("approval", "no such approval")
    if r["center_id"] != actor.center_id or r["requested_by"] != actor.staff_id:
        raise Denied("approval", "that approval was issued for someone else's request")
    if r["status"] != "approved":
        raise Denied("approval", f"that approval is {r['status']}")
    if r["decided_by"] is None or r["decided_by"] == actor.staff_id:
        raise Denied("approval", "a request cannot be approved by the person who made it")
    approver = store.actor(conn, r["decided_by"])
    if approver.role != "director" or approver.center_id != actor.center_id:
        raise Denied("approval", "only a director of this center can approve")
    if (r["tool"], r["op"]) != (tool, op) or r["args_hash"] != approvals.args_hash(tool, op, a):
        raise Denied("approval", "the request changed after it was approved")
    if r["expires_at"] <= clock.stamp():
        raise Denied("approval", "that approval has expired")
