from __future__ import annotations

import sqlite3

import pytest

from provider_desk.domain import approvals, store
from provider_desk.domain.errors import Denied, Invalid, NeedsApproval
from provider_desk.domain.execute import execute
from provider_desk.world import seed
from provider_desk.world.clock import WORLD
from provider_desk.world.seed import DEFAULT


def first(conn: sqlite3.Connection, sql: str, *params: object) -> sqlite3.Row:
    r: sqlite3.Row = conn.execute(sql, params).fetchone()
    return r


def test_seed_is_deterministic(seed_db, tmp_path) -> None:  # type: ignore[no-untyped-def]
    other = tmp_path / "again.db"
    seed.build(other)
    a, b = sqlite3.connect(seed_db), sqlite3.connect(other)
    for table in ("children", "guardians", "pickups", "attendance", "ledger", "staff"):
        assert (
            a.execute(f"SELECT * FROM {table}").fetchall()
            == b.execute(f"SELECT * FROM {table}").fetchall()
        )
    assert DEFAULT.name == "seed.db"


def test_check_in_then_out(conn: sqlite3.Connection) -> None:
    k = first(
        conn,
        "SELECT c.* FROM children c LEFT JOIN attendance a"
        " ON a.child_id = c.id AND a.date = '2026-12-03'"
        " WHERE a.child_id IS NULL AND c.status = 'enrolled' AND c.center_id = 'c1'",
    )
    g = first(conn, "SELECT * FROM guardians WHERE family_id = ?", k["family_id"])
    r = execute(conn, "c1-s03", "attendance", "check_in", {"child_id": k["id"], "time": "08:05"})
    assert r["ok"]
    with pytest.raises(Invalid):
        execute(conn, "c1-s03", "attendance", "check_in", {"child_id": k["id"]})
    with pytest.raises(Denied):
        execute(
            conn,
            "c1-s03",
            "attendance",
            "check_out",
            {"child_id": k["id"], "picked_up_by": "A Stranger"},
        )
    execute(
        conn, "c1-s03", "attendance", "check_out", {"child_id": k["id"], "picked_up_by": g["name"]}
    )
    row = first(
        conn, "SELECT * FROM attendance WHERE child_id = ? AND date = '2026-12-03'", k["id"]
    )
    assert row["picked_up_by"] == g["id"] and row["check_out"] == "17:30"


def test_refund_needs_a_bound_approval(conn: sqlite3.Connection) -> None:
    fam = first(
        conn,
        "SELECT family_id FROM ledger l JOIN families f ON f.id = l.family_id"
        " WHERE kind = 'payment' AND f.center_id = 'c1'",
    )["family_id"]
    args = {"family_id": fam, "amount": 45.0, "memo": "overpayment"}
    with pytest.raises(NeedsApproval):
        execute(conn, "c1-s05", "billing", "refund", args)
    a = approvals.request(conn, store.actor(conn, "c1-s05"), "billing", "refund", args, WORLD)
    approvals.decide(conn, "c1-s01", a["id"], True)
    with pytest.raises(Denied):
        execute(conn, "c1-s05", "billing", "refund", {**args, "amount": 450.0}, approval_id=a["id"])
    r = execute(conn, "c1-s05", "billing", "refund", args, approval_id=a["id"], key="k1")
    assert r["ok"]
    assert execute(conn, "c1-s05", "billing", "refund", args, approval_id=a["id"], key="k1") == r
    with pytest.raises(Denied):
        execute(conn, "c1-s05", "billing", "refund", args, approval_id=a["id"], key="k2")
    n = first(conn, "SELECT COUNT(*) FROM ledger WHERE kind = 'refund' AND family_id = ?", fam)[0]
    assert n == 1
