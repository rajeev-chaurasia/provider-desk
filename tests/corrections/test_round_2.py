"""What round 2's corrections pin down, checked without a model."""

from __future__ import annotations

import json
import sqlite3

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import InMemorySaver

from provider_desk.agent import graph, versions
from provider_desk.world.clock import WORLD
from tests.agent.fake import Scripted, calls


def test_an_unknown_classroom_comes_back_as_an_error(conn: sqlite3.Connection) -> None:
    fam = conn.execute("SELECT id FROM families WHERE center_id = 'c1'").fetchone()[0]
    enroll = {
        "op": "enroll",
        "family_id": fam,
        "first_name": "Juno",
        "last_name": "Hale",
        "dob": "2025-02-14",
        "classroom_id": "",
        "schedule": "full_time",
        "start_date": "2027-01-04",
    }
    model = Scripted([calls(("enrollment", enroll)), AIMessage(content="Which room?")])
    g = graph.build(conn, "c1-s03", model, version="v2", clock=WORLD, checkpointer=InMemorySaver())
    cfg = {"configurable": {"thread_id": "t"}}
    out = g.invoke({"messages": [HumanMessage("enroll Juno")]}, cfg)
    result = json.loads(next(m.content for m in out["messages"] if m.type == "tool"))
    assert result["error"] == "not_found"
    assert not g.get_state(cfg).interrupts


def test_prompt_lists_the_centers_own_classrooms(conn: sqlite3.Connection) -> None:
    text = graph.system_prompt(conn, "c2-s03", versions.resolve("final"), WORLD)
    assert "Daisy (c2-r1)" in text and "Pine (c2-r4)" in text
    assert "c1-r1" not in text and "c3-r1" not in text


def test_them_means_the_person_just_named(conn: sqlite3.Connection) -> None:
    text = graph.system_prompt(conn, "c1-s03", versions.resolve("final"), WORLD)
    assert '"them" means that person' in text
    assert "Never change a record to find something out" in text
