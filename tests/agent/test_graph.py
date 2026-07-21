from __future__ import annotations

import sqlite3

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from provider_desk.agent import graph, tools
from provider_desk.domain import approvals
from provider_desk.world.clock import WORLD
from tests.agent.fake import Scripted, calls


def paid_family(conn: sqlite3.Connection) -> str:
    return str(
        conn.execute(
            "SELECT f.id FROM families f JOIN ledger l ON l.family_id = f.id"
            " WHERE f.center_id = 'c1' AND l.kind = 'payment' ORDER BY f.id"
        ).fetchone()[0]
    )


def count(conn: sqlite3.Connection, fam: str, kind: str) -> int:
    return int(
        conn.execute(
            "SELECT COUNT(*) FROM ledger WHERE family_id = ? AND kind = ? AND date = '2026-12-03'",
            (fam, kind),
        ).fetchone()[0]
    )


def test_resume_after_approval_does_not_repeat_earlier_writes(conn: sqlite3.Connection) -> None:
    fam = paid_family(conn)
    model = Scripted(
        [
            calls(
                (
                    "billing",
                    {"op": "record_payment", "family_id": fam, "amount": 120.0, "method": "check"},
                ),
                (
                    "billing",
                    {"op": "refund", "family_id": fam, "amount": 45.0, "memo": "overpayment"},
                ),
            ),
            AIMessage(content="Done: payment recorded and refund issued."),
        ]
    )
    g = graph.build(conn, "c1-s05", model, version="v0", clock=WORLD, checkpointer=InMemorySaver())
    cfg = {"configurable": {"thread_id": "t1"}}
    g.invoke({"messages": [HumanMessage("record and refund")]}, cfg)
    pending = g.get_state(cfg).interrupts
    assert len(pending) == 1
    assert count(conn, fam, "payment") == 1 and count(conn, fam, "refund") == 0
    approvals.decide(conn, "c1-s01", pending[0].value["approval_id"], True)
    out = g.invoke(Command(resume={"approved": True}), cfg)
    assert count(conn, fam, "payment") == 1
    assert count(conn, fam, "refund") == 1
    assert out["messages"][-1].content.startswith("Done")


def test_declined_approval_writes_nothing(conn: sqlite3.Connection) -> None:
    fam = paid_family(conn)
    model = Scripted(
        [
            calls(("billing", {"op": "refund", "family_id": fam, "amount": 45.0, "memo": "x"})),
            AIMessage(content="The refund was declined."),
        ]
    )
    g = graph.build(conn, "c1-s05", model, version="v0", clock=WORLD, checkpointer=InMemorySaver())
    cfg = {"configurable": {"thread_id": "t2"}}
    g.invoke({"messages": [HumanMessage("refund")]}, cfg)
    aid = g.get_state(cfg).interrupts[0].value["approval_id"]
    approvals.decide(conn, "c1-s01", aid, False)
    g.invoke(Command(resume={"approved": False}), cfg)
    assert count(conn, fam, "refund") == 0


def test_role_sees_only_its_operations() -> None:
    teacher = {
        s["function"]["name"]: s["function"]["parameters"]["properties"]["op"]["enum"]
        for s in tools.schemas("teacher", "v0")
    }
    assert "billing" not in teacher and "enrollment" in teacher
    assert teacher["enrollment"] == ["get"]
    assert len(tools.schemas("director", "v0")) == 6


def test_split_keeps_only_the_ops_fields() -> None:
    op, args = tools.split(
        "attendance",
        {"op": "check_in", "child_id": "k1", "picked_up_by": None, "reason": "x", "time": "08:00"},
    )
    assert op == "check_in" and args == {"child_id": "k1", "time": "08:00"}
