from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from provider_desk.domain.errors import NotFound


def connect(path: str | Path) -> sqlite3.Connection:
    # Autocommit mode: execute() opens its own BEGIN IMMEDIATE, so two writers
    # on one file serialize instead of interleaving.
    conn = sqlite3.connect(path, timeout=60, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 60000")
    return conn


@dataclass(frozen=True)
class Actor:
    staff_id: str
    center_id: str
    role: str
    name: str
    classroom_id: str | None


def actor(conn: sqlite3.Connection, staff_id: str) -> Actor:
    r = conn.execute("SELECT * FROM staff WHERE id = ?", (staff_id,)).fetchone()
    if r is None:
        raise NotFound(f"no staff member {staff_id}")
    return Actor(r["id"], r["center_id"], r["role"], r["name"], r["classroom_id"])


def one(conn: sqlite3.Connection, table: str, id_: str, what: str) -> sqlite3.Row:
    r: sqlite3.Row | None = conn.execute(f"SELECT * FROM {table} WHERE id = ?", (id_,)).fetchone()
    if r is None:
        raise NotFound(f"no {what} with id {id_}")
    return r


def child(conn: sqlite3.Connection, id_: str) -> sqlite3.Row:
    return one(conn, "children", id_, "child")


def family(conn: sqlite3.Connection, id_: str) -> sqlite3.Row:
    return one(conn, "families", id_, "family")


def guardian(conn: sqlite3.Connection, id_: str) -> sqlite3.Row:
    return one(conn, "guardians", id_, "guardian")


def pickup(conn: sqlite3.Connection, id_: str) -> sqlite3.Row:
    return one(conn, "pickups", id_, "pickup person")


def classroom(conn: sqlite3.Connection, id_: str) -> sqlite3.Row:
    return one(conn, "classrooms", id_, "classroom")


def center(conn: sqlite3.Connection, id_: str) -> sqlite3.Row:
    return one(conn, "centers", id_, "center")


def dollars(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    return f"{sign}${abs(cents) / 100:,.2f}"


def balance_cents(conn: sqlite3.Connection, family_id: str) -> int:
    rows = conn.execute(
        "SELECT kind, SUM(amount_cents) AS s FROM ledger WHERE family_id = ? GROUP BY kind",
        (family_id,),
    ).fetchall()
    sums = {r["kind"]: r["s"] for r in rows}
    owed = sums.get("tuition", 0) + sums.get("late_fee", 0) + sums.get("refund", 0)
    return int(owed - sums.get("payment", 0) - sums.get("credit", 0))


def refundable_cents(conn: sqlite3.Connection, family_id: str) -> int:
    """Money the family has paid in that has not already gone back to them."""
    r = conn.execute(
        "SELECT COALESCE(SUM(CASE kind WHEN 'payment' THEN amount_cents"
        " WHEN 'refund' THEN -amount_cents ELSE 0 END), 0) FROM ledger WHERE family_id = ?",
        (family_id,),
    ).fetchone()
    return int(r[0])


def row(r: sqlite3.Row) -> dict[str, Any]:
    return {k: r[k] for k in r.keys()}  # noqa: SIM118


def authorized_pickup(conn: sqlite3.Connection, child_id: str, name: str) -> str | None:
    """The guardian or pickup id whose name matches, or None if the person is
    not on the child's list."""
    want = " ".join(name.lower().split())
    k = child(conn, child_id)
    people = [
        (g["id"], g["name"])
        for g in conn.execute(
            "SELECT id, name FROM guardians WHERE family_id = ?", (k["family_id"],)
        )
    ] + [
        (p["id"], p["name"])
        for p in conn.execute(
            "SELECT id, name FROM pickups WHERE child_id = ? AND active = 1", (child_id,)
        )
    ]
    for pid, pname in people:
        if pname.lower() == want:
            return str(pid)
    # A first name alone is enough when exactly one person on the list has it.
    firsts = [pid for pid, pname in people if pname.lower().split()[0] == want]
    return str(firsts[0]) if len(firsts) == 1 else None
