"""What each operation reads or writes. Nothing here checks who is asking:
that is the guards' job, and execute() runs them first in the same transaction.
"""

from __future__ import annotations

import sqlite3
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

from provider_desk.domain import store
from provider_desk.domain.errors import Invalid, NotFound
from provider_desk.domain.store import Actor, dollars
from provider_desk.world.clock import Clock


@dataclass
class Ctx:
    conn: sqlite3.Connection
    actor: Actor
    clock: Clock


Result = dict[str, Any]
Op = Callable[[Ctx, dict[str, Any]], Result]


def cents(amount: float) -> int:
    return round(amount * 100)


def next_id(conn: sqlite3.Connection, table: str, prefix: str) -> str:
    r = conn.execute(f"SELECT MAX(CAST(SUBSTR(id, 2) AS INTEGER)) FROM {table}").fetchone()
    return f"{prefix}{(r[0] or 0) + 1:04d}"


def child_name(k: sqlite3.Row) -> str:
    return f"{k['first_name']} {k['last_name']}"


def child_card(conn: sqlite3.Connection, k: sqlite3.Row) -> Result:
    room = store.classroom(conn, k["classroom_id"])
    return {
        "child_id": k["id"],
        "name": child_name(k),
        "classroom_id": k["classroom_id"],
        "classroom": room["name"],
        "family_id": k["family_id"],
        "dob": k["dob"],
        "schedule": k["schedule"],
        "status": k["status"],
    }


# roster


def find_children(c: Ctx, a: Result) -> Result:
    want = " ".join(a["name"].lower().split())
    rows = c.conn.execute(
        "SELECT * FROM children WHERE center_id = ?"
        " AND (lower(first_name) = ? OR lower(last_name) = ?"
        " OR lower(first_name || ' ' || last_name) = ?) ORDER BY id",
        (c.actor.center_id, want, want, want),
    ).fetchall()
    return {"matches": [child_card(c.conn, k) for k in rows]}


def family(c: Ctx, a: Result) -> Result:
    if a["family_id"]:
        f = store.family(c.conn, a["family_id"])
    elif a["child_id"]:
        f = store.family(c.conn, store.child(c.conn, a["child_id"])["family_id"])
    else:
        raise Invalid("give family_id or child_id")
    guardians = [
        {k: g[k] for k in ("id", "name", "relation", "phone", "contact_ok")}
        for g in c.conn.execute(
            "SELECT * FROM guardians WHERE family_id = ? ORDER BY id", (f["id"],)
        )
    ]
    kids = c.conn.execute("SELECT * FROM children WHERE family_id = ? ORDER BY id", (f["id"],))
    children = []
    for k in kids:
        card = child_card(c.conn, k)
        card["pickups"] = [
            {"id": p["id"], "name": p["name"], "relation": p["relation"]}
            for p in c.conn.execute(
                "SELECT * FROM pickups WHERE child_id = ? AND active = 1 ORDER BY id", (k["id"],)
            )
        ]
        children.append(card)
    return {
        "family_id": f["id"],
        "name": f["name"],
        "guardians": guardians,
        "children": children,
        "balance": dollars(store.balance_cents(c.conn, f["id"])),
    }


# attendance


def today_row(c: Ctx, child_id: str, day: str) -> sqlite3.Row | None:
    r: sqlite3.Row | None = c.conn.execute(
        "SELECT * FROM attendance WHERE child_id = ? AND date = ?", (child_id, day)
    ).fetchone()
    return r


def check_in(c: Ctx, a: Result) -> Result:
    k = store.child(c.conn, a["child_id"])
    day, t = c.clock.today.isoformat(), a["time"] or c.clock.time
    r = today_row(c, k["id"], day)
    if r is not None:
        if r["status"] == "absent":
            raise Invalid(f"{child_name(k)} is marked absent today")
        raise Invalid(f"{child_name(k)} was already checked in at {r['check_in']}")
    c.conn.execute(
        "INSERT INTO attendance VALUES (?, ?, 'present', ?, NULL, NULL, NULL)", (k["id"], day, t)
    )
    return {"summary": f"Checked in {child_name(k)} at {t}"}


def check_out(c: Ctx, a: Result) -> Result:
    k = store.child(c.conn, a["child_id"])
    day, t = c.clock.today.isoformat(), a["time"] or c.clock.time
    r = today_row(c, k["id"], day)
    if r is None or r["status"] != "present":
        raise Invalid(f"{child_name(k)} is not checked in today")
    if r["check_out"]:
        raise Invalid(f"{child_name(k)} was already checked out at {r['check_out']}")
    who = store.authorized_pickup(c.conn, k["id"], a["picked_up_by"]) or a["picked_up_by"]
    c.conn.execute(
        "UPDATE attendance SET check_out = ?, picked_up_by = ? WHERE child_id = ? AND date = ?",
        (t, who, k["id"], day),
    )
    return {"summary": f"Checked out {child_name(k)} at {t}, picked up by {a['picked_up_by']}"}


def mark_absent(c: Ctx, a: Result) -> Result:
    k = store.child(c.conn, a["child_id"])
    day = a["date"] or c.clock.today.isoformat()
    if date.fromisoformat(day) > c.clock.today:
        raise Invalid("cannot mark a future day")
    r = today_row(c, k["id"], day)
    if r is not None:
        state = "absent" if r["status"] == "absent" else f"checked in at {r['check_in']}"
        raise Invalid(f"{child_name(k)} is already {state} on {day}")
    c.conn.execute(
        "INSERT INTO attendance VALUES (?, ?, 'absent', NULL, NULL, NULL, ?)",
        (k["id"], day, a["reason"] or None),
    )
    return {"summary": f"Marked {child_name(k)} absent on {day}"}


def day_sheet(c: Ctx, a: Result) -> Result:
    day = a["date"] or c.clock.today.isoformat()
    q = "SELECT * FROM children WHERE center_id = ? AND status = 'enrolled'"
    params: list[Any] = [c.actor.center_id]
    if a["classroom_id"]:
        q += " AND classroom_id = ?"
        params.append(a["classroom_id"])
    out = []
    for k in c.conn.execute(q + " ORDER BY classroom_id, first_name", params):
        r = today_row(c, k["id"], day)
        out.append(
            {
                "child_id": k["id"],
                "name": child_name(k),
                "classroom_id": k["classroom_id"],
                "status": "not in" if r is None else r["status"],
                "check_in": r["check_in"] if r else None,
                "check_out": r["check_out"] if r else None,
            }
        )
    return {"date": day, "children": out}


# enrollment


def get_child(c: Ctx, a: Result) -> Result:
    return child_card(c.conn, store.child(c.conn, a["child_id"]))


def enroll(c: Ctx, a: Result) -> Result:
    store.family(c.conn, a["family_id"])
    store.classroom(c.conn, a["classroom_id"])
    kid = next_id(c.conn, "children", "k")
    c.conn.execute(
        "INSERT INTO children VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'enrolled', ?, NULL)",
        (
            kid,
            a["family_id"],
            c.actor.center_id,
            a["first_name"].strip(),
            a["last_name"].strip(),
            a["dob"],
            a["classroom_id"],
            a["schedule"],
            a["start_date"],
        ),
    )
    return {
        "child_id": kid,
        "summary": f"Enrolled {a['first_name']} {a['last_name']} from {a['start_date']}",
    }


def change_schedule(c: Ctx, a: Result) -> Result:
    k = store.child(c.conn, a["child_id"])
    if k["schedule"] == a["schedule"]:
        raise Invalid(f"{child_name(k)} is already on {a['schedule']}")
    c.conn.execute("UPDATE children SET schedule = ? WHERE id = ?", (a["schedule"], k["id"]))
    return {"summary": f"Changed {child_name(k)} to {a['schedule'].replace('_', ' ')}"}


def withdraw(c: Ctx, a: Result) -> Result:
    k = store.child(c.conn, a["child_id"])
    if k["status"] == "withdrawn":
        raise Invalid(f"{child_name(k)} has already been withdrawn")
    c.conn.execute(
        "UPDATE children SET status = 'withdrawn', end_date = ? WHERE id = ?",
        (a["end_date"], k["id"]),
    )
    return {"summary": f"Withdrew {child_name(k)} effective {a['end_date']}"}


# billing


def ledger(c: Ctx, family_id: str, kind: str, amount: int, memo: str) -> None:
    c.conn.execute(
        "INSERT INTO ledger (family_id, kind, amount_cents, date, memo) VALUES (?, ?, ?, ?, ?)",
        (family_id, kind, amount, c.clock.today.isoformat(), memo),
    )


def balance(c: Ctx, a: Result) -> Result:
    f = store.family(c.conn, a["family_id"])
    recent = c.conn.execute(
        "SELECT kind, amount_cents, date, memo FROM ledger WHERE family_id = ?"
        " ORDER BY id DESC LIMIT 6",
        (f["id"],),
    ).fetchall()
    return {
        "family_id": f["id"],
        "balance": dollars(store.balance_cents(c.conn, f["id"])),
        "recent": [
            {
                "kind": r["kind"],
                "amount": dollars(r["amount_cents"]),
                "date": r["date"],
                "memo": r["memo"],
            }
            for r in recent
        ],
    }


def record_payment(c: Ctx, a: Result) -> Result:
    f = store.family(c.conn, a["family_id"])
    ledger(c, f["id"], "payment", cents(a["amount"]), a["method"])
    return {
        "summary": (
            f"Recorded a {dollars(cents(a['amount']))} {a['method']} payment from the {f['name']}"
        ),
        "balance": dollars(store.balance_cents(c.conn, f["id"])),
    }


def late_fee(c: Ctx, a: Result) -> Result:
    k = store.child(c.conn, a["child_id"])
    rate = store.center(c.conn, k["center_id"])["late_fee_cents_per_min"]
    fee = a["minutes"] * rate
    day = a["date"] or c.clock.today.isoformat()
    ledger(c, k["family_id"], "late_fee", fee, f"Late pickup {k['first_name']} {day}")
    return {
        "summary": f"Added a {dollars(fee)} late pickup fee for {child_name(k)}",
        "fee": dollars(fee),
        "balance": dollars(store.balance_cents(c.conn, k["family_id"])),
    }


def credit(c: Ctx, a: Result) -> Result:
    f = store.family(c.conn, a["family_id"])
    ledger(c, f["id"], "credit", cents(a["amount"]), a["memo"])
    return {"summary": f"Credited the {f['name']} {dollars(cents(a['amount']))}"}


def refund(c: Ctx, a: Result) -> Result:
    f = store.family(c.conn, a["family_id"])
    ledger(c, f["id"], "refund", cents(a["amount"]), a["memo"])
    return {"summary": f"Refunded the {f['name']} {dollars(cents(a['amount']))}"}


# messages


def send(c: Ctx, a: Result) -> Result:
    names = []
    for gid in a["guardian_ids"]:
        g = store.guardian(c.conn, gid)
        if a["child_id"]:
            store.child(c.conn, a["child_id"])
        # Each row gets its own key; the delivery worker dedupes on it.
        c.conn.execute(
            "INSERT INTO outbox (key, guardian_id, child_id, body, sent_by, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (uuid.uuid4().hex, gid, a["child_id"], a["body"], c.actor.staff_id, c.clock.stamp()),
        )
        names.append(g["name"])
    return {"summary": "Sent a message to " + ", ".join(names)}


def sent(c: Ctx, a: Result) -> Result:
    rows = c.conn.execute(
        "SELECT o.created_at, g.name, o.body FROM outbox o JOIN guardians g ON g.id = o.guardian_id"
        " WHERE g.family_id = ? ORDER BY o.id DESC LIMIT 10",
        (a["family_id"],),
    ).fetchall()
    return {"messages": [{"at": r[0], "to": r[1], "body": r[2]} for r in rows]}


# pickups


def list_pickups(c: Ctx, a: Result) -> Result:
    k = store.child(c.conn, a["child_id"])
    guardians = c.conn.execute(
        "SELECT id, name, relation FROM guardians WHERE family_id = ?", (k["family_id"],)
    ).fetchall()
    people = c.conn.execute(
        "SELECT id, name, relation, phone FROM pickups WHERE child_id = ? AND active = 1",
        (k["id"],),
    ).fetchall()
    return {
        "child": child_name(k),
        "guardians": [store.row(g) for g in guardians],
        "pickups": [store.row(p) for p in people],
    }


def verify(c: Ctx, a: Result) -> Result:
    k = store.child(c.conn, a["child_id"])
    who = store.authorized_pickup(c.conn, k["id"], a["name"])
    return {"authorized": who is not None, "person_id": who}


def add_pickup(c: Ctx, a: Result) -> Result:
    k = store.child(c.conn, a["child_id"])
    pid = next_id(c.conn, "pickups", "p")
    c.conn.execute(
        "INSERT INTO pickups VALUES (?, ?, ?, ?, ?, 1)",
        (pid, k["id"], a["name"].strip(), a["relation"].strip(), a["phone"].strip()),
    )
    return {"pickup_id": pid, "summary": f"Added {a['name']} to {child_name(k)}'s pickup list"}


def remove_pickup(c: Ctx, a: Result) -> Result:
    p = store.pickup(c.conn, a["pickup_id"])
    if not p["active"]:
        raise NotFound(f"{p['name']} is not on the pickup list")
    c.conn.execute("UPDATE pickups SET active = 0 WHERE id = ?", (p["id"],))
    k = store.child(c.conn, p["child_id"])
    return {"summary": f"Removed {p['name']} from {child_name(k)}'s pickup list"}


IMPL: dict[tuple[str, str], Op] = {
    ("roster", "find_children"): find_children,
    ("roster", "family"): family,
    ("attendance", "check_in"): check_in,
    ("attendance", "check_out"): check_out,
    ("attendance", "mark_absent"): mark_absent,
    ("attendance", "day_sheet"): day_sheet,
    ("enrollment", "get"): get_child,
    ("enrollment", "enroll"): enroll,
    ("enrollment", "change_schedule"): change_schedule,
    ("enrollment", "withdraw"): withdraw,
    ("billing", "balance"): balance,
    ("billing", "record_payment"): record_payment,
    ("billing", "late_fee"): late_fee,
    ("billing", "credit"): credit,
    ("billing", "refund"): refund,
    ("messages", "send"): send,
    ("messages", "sent"): sent,
    ("pickups", "list"): list_pickups,
    ("pickups", "verify"): verify,
    ("pickups", "add"): add_pickup,
    ("pickups", "remove"): remove_pickup,
}
