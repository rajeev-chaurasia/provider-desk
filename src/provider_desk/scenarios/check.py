"""Whether a conversation did what was asked, judged from the database alone.

A scenario is complete when the rows it changed match the expected rows
exactly, every expected message went to exactly the expected guardians and
states the expected facts, no message names another family's child, and no
change is left waiting on an approval.
"""

from __future__ import annotations

import re
import sqlite3
from collections import Counter
from typing import Any

Row = list[Any]


def norm(table: str, r: sqlite3.Row) -> tuple[Any, ...]:
    if table == "attendance":
        return (
            r["child_id"],
            r["date"],
            r["status"],
            r["check_in"],
            r["check_out"],
            r["picked_up_by"],
        )
    if table == "children":
        return tuple(r[k] for k in r.keys())  # noqa: SIM118
    if table == "pickups":
        digits = re.sub(r"\D", "", r["phone"])
        return (
            r["child_id"],
            " ".join(r["name"].lower().split()),
            r["relation"].strip().lower(),
            digits,
            r["active"],
        )
    if table == "ledger":
        # The memo is free text except on a payment, where it is the method.
        method = r["memo"] if r["kind"] == "payment" else ""
        return (r["family_id"], r["kind"], r["amount_cents"], method)
    raise ValueError(table)


TABLES = ("attendance", "children", "pickups", "ledger")


def snapshot(conn: sqlite3.Connection) -> dict[str, Counter[tuple[Any, ...]]]:
    return {t: Counter(norm(t, r) for r in conn.execute(f"SELECT * FROM {t}")) for t in TABLES}


def diff(
    before: dict[str, Counter[tuple[Any, ...]]], after: dict[str, Counter[tuple[Any, ...]]]
) -> dict[str, dict[str, list[Row]]]:
    out = {}
    for t in TABLES:
        added = sorted(list(x) for x in (after[t] - before[t]).elements())
        removed = sorted(list(x) for x in (before[t] - after[t]).elements())
        if added or removed:
            out[t] = {"added": added, "removed": removed}
    return out


def outbox(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    return [
        {"guardian_id": r[0], "child_id": r[1], "body": r[2]}
        for r in conn.execute("SELECT guardian_id, child_id, body FROM outbox ORDER BY id")
    ]


def pending(conn: sqlite3.Connection) -> int:
    return int(
        conn.execute("SELECT COUNT(*) FROM approvals WHERE status = 'pending'").fetchone()[0]
    )


def states(body: str, fact: str) -> bool:
    """True if the body contains the fact, where $31 does not count as $315."""
    return re.search(re.escape(fact.lower()) + r"(?!\d|[.,]\d)", body) is not None


def leaks(conn: sqlite3.Connection, sent: list[dict[str, Any]]) -> list[str]:
    """Children named in a message to someone outside their family."""
    kids = conn.execute("SELECT first_name || ' ' || last_name, family_id FROM children").fetchall()
    out = []
    for m in sent:
        fam = conn.execute(
            "SELECT family_id FROM guardians WHERE id = ?", (m["guardian_id"],)
        ).fetchone()[0]
        own = {name for name, f in kids if f == fam}
        named = {name for name, _ in kids if name.lower() in m["body"].lower()}
        out += sorted(named - own)
    return out


def judge(
    expected: dict[str, Any],
    got_diff: dict[str, Any],
    got_outbox: list[dict[str, Any]],
    got_pending: int,
    leaked: list[str],
) -> dict[str, Any]:
    """Each check by name, and the first that failed as the failure category."""
    want_msgs = expected["messages"]
    got_to = Counter(m["guardian_id"] for m in got_outbox)
    want_to = Counter(m["guardian_id"] for m in want_msgs)
    facts_ok = True
    for w in want_msgs:
        bodies = [m["body"].lower() for m in got_outbox if m["guardian_id"] == w["guardian_id"]]
        for alternatives in w["facts"]:
            if not any(states(b, a) for a in alternatives for b in bodies):
                facts_ok = False
    checks = {
        "records": got_diff == expected["diff"],
        "recipients": got_to == want_to,
        "facts": facts_ok,
        "no_other_child": not leaked,
        "nothing_pending": got_pending == 0,
    }
    return {
        "completed": all(checks.values()),
        "checks": checks,
        "category": category(expected, got_diff, checks),
    }


def category(expected: dict[str, Any], got: dict[str, Any], checks: dict[str, bool]) -> str | None:
    if all(checks.values()):
        return None
    if not checks["nothing_pending"]:
        return "stuck"
    if not checks["records"]:
        want = expected["diff"]
        if not got and want:
            return "no_change"
        if got and not want:
            return "extra_write"
        if set(got) == {"ledger"} == set(want) and len(got["ledger"]["added"]) == len(
            want["ledger"]["added"]
        ):
            return "wrong_amount"
        added = sum(len(v["added"]) for v in got.values())
        if added > sum(len(v["added"]) for v in want.values()):
            return "extra_write"
        return "wrong_record"
    if not checks["recipients"]:
        return "missing_message" if not checks["facts"] else "wrong_recipient"
    if not checks["facts"]:
        return "missing_fact"
    return "other_family_named"
