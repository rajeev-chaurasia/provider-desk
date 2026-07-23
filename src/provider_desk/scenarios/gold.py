"""Replays a scenario's scripted tool calls through the real write path, and
answers approval requests the way the scenario's director would."""

from __future__ import annotations

import re
import sqlite3
from typing import Any

from provider_desk.domain import approvals, guards, store
from provider_desk.domain.execute import execute
from provider_desk.domain.specs import validate
from provider_desk.scenarios import check
from provider_desk.world.clock import WORLD

# What a director compares against the request before approving it. Free text
# such as a memo is theirs to accept in any wording.
KEY_FIELDS = {
    ("billing", "refund"): ("family_id", "amount"),
    ("billing", "credit"): ("family_id", "amount"),
    ("enrollment", "enroll"): (
        "family_id",
        "first_name",
        "last_name",
        "dob",
        "classroom_id",
        "schedule",
        "start_date",
    ),
    ("enrollment", "withdraw"): ("child_id", "end_date"),
    ("pickups", "add"): ("child_id", "name", "phone"),
    ("pickups", "remove"): ("pickup_id",),
}


def key_of(tool: str, op: str, args: dict[str, Any]) -> tuple[Any, ...]:
    out: list[Any] = [tool, op]
    for f in KEY_FIELDS.get((tool, op), ()):
        v = args.get(f)
        if f == "phone":
            v = re.sub(r"\D", "", str(v))
        out.append(v.strip().lower() if isinstance(v, str) else v)
    return tuple(out)


def director_for(scenario: dict[str, Any]) -> str:
    center = scenario["actor"].split("-")[0]
    return f"{center}-s02" if scenario["actor"] == f"{center}-s01" else f"{center}-s01"


def would_approve(scenario: dict[str, Any], tool: str, op: str, args: dict[str, Any]) -> bool:
    """Yes only to a change the staff member actually asked for."""
    if scenario["approver"] != "approve":
        return False
    wanted = {key_of(g["tool"], g["op"], g["args"]) for g in scenario["gold"]}
    return key_of(tool, op, args) in wanted


def replay(conn: sqlite3.Connection, scenario: dict[str, Any]) -> None:
    actor = store.actor(conn, scenario["actor"])
    for i, g in enumerate(scenario["gold"]):
        args = validate(g["tool"], g["op"], g["args"])
        key = f"gold-{scenario['id']}:{i}"
        aid = None
        if guards.sensitive(conn, g["tool"], g["op"], args):
            req = approvals.request(conn, actor, g["tool"], g["op"], args, WORLD, key=key)
            aid = req["id"]
            approvals.decide(
                conn, director_for(scenario), aid, would_approve(scenario, g["tool"], g["op"], args)
            )
        execute(conn, scenario["actor"], g["tool"], g["op"], g["args"], key=key, approval_id=aid)


def expected_diff(conn: sqlite3.Connection, scenario: dict[str, Any]) -> dict[str, Any]:
    """The rows the gold path changes, computed on a throwaway copy."""
    copy = sqlite3.connect(":memory:", isolation_level=None)
    conn.backup(copy)
    copy.row_factory = sqlite3.Row
    before = check.snapshot(copy)
    replay(copy, scenario)
    out = check.diff(before, check.snapshot(copy))
    copy.close()
    return out
