"""The desk assistant as a LangGraph graph: the model proposes tool calls, the
tools node runs them through execute(), and a sensitive write pauses the
graph until a director decides.

Resuming after a decision re-runs the whole tools node. Every call carries the
idempotency key thread:tool_call_id, so the calls that already ran before the
pause return their stored result instead of writing again.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, SystemMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.types import interrupt

from provider_desk.agent import tools
from provider_desk.domain import approvals, store
from provider_desk.domain.errors import DeskError, NeedsApproval
from provider_desk.domain.execute import execute
from provider_desk.domain.specs import validate
from provider_desk.llm import Meter
from provider_desk.world.clock import Clock

PROMPTS = Path(__file__).with_name("prompts")
ROLE_NAMES = {
    "director": "a director",
    "front_desk": "front desk staff",
    "teacher": "a teacher",
    "billing": "billing staff",
}

Model = Callable[[list[BaseMessage], list[dict[str, Any]]], AIMessage]


def gemini(meter: Meter) -> Model:
    from provider_desk.llm import chat

    base = chat()
    bound: dict[str, Any] = {}

    def call(messages: list[BaseMessage], schemas: list[dict[str, Any]]) -> AIMessage:
        names = ",".join(s["function"]["name"] for s in schemas)
        if names not in bound:
            bound[names] = base.bind_tools(schemas)
        msg: AIMessage = bound[names].invoke(messages)
        meter.add_usage(msg.usage_metadata)
        return msg

    return call


def system_prompt(conn: sqlite3.Connection, staff_id: str, version: str, clock: Clock) -> str:
    a = store.actor(conn, staff_id)
    center = store.center(conn, a.center_id)
    text = (PROMPTS / f"{version}.md").read_text()
    room = store.classroom(conn, a.classroom_id)["name"] if a.classroom_id else ""
    rooms = conn.execute(
        "SELECT name, id FROM classrooms WHERE center_id = ? ORDER BY id", (a.center_id,)
    ).fetchall()
    return text.format(
        center=center["name"],
        staff=a.name,
        role=ROLE_NAMES[a.role],
        classroom=room,
        rooms=", ".join(f"{r['name']} ({r['id']})" for r in rooms),
        weekday=clock.today.strftime("%A"),
        date=clock.today.isoformat(),
        time=clock.time,
    )


def build(
    conn: sqlite3.Connection,
    staff_id: str,
    model: Model,
    *,
    version: str,
    clock: Clock,
    checkpointer: BaseCheckpointSaver[Any],
    use_guards: bool = True,
    idempotent: bool = True,
) -> Any:
    actor = store.actor(conn, staff_id)
    schemas = tools.schemas(actor.role, version)
    system = system_prompt(conn, staff_id, version, clock)

    def agent(state: MessagesState) -> dict[str, Any]:
        return {"messages": [model([SystemMessage(system), *state["messages"]], schemas)]}

    def run_tools(state: MessagesState, config: RunnableConfig) -> dict[str, Any]:
        thread = config["configurable"]["thread_id"]
        last = state["messages"][-1]
        assert isinstance(last, AIMessage)
        out = []
        for call in last.tool_calls:
            key = f"{thread}:{call['id']}"
            op, args = tools.split(call["name"], call["args"])
            result = run_one(call["name"], op, args, key)
            out.append(ToolMessage(json.dumps(result), tool_call_id=call["id"], name=call["name"]))
        return {"messages": out}

    def run_one(tool: str, op: str, args: dict[str, Any], key: str) -> dict[str, Any]:
        try:
            return execute(
                conn,
                staff_id,
                tool,
                op,
                args,
                key=key,
                clock=clock,
                use_guards=use_guards,
                idempotent=idempotent,
            )
        except NeedsApproval:
            a = validate(tool, op, args)
            try:
                req = approvals.request(conn, actor, tool, op, a, clock, key=key)
            except DeskError as e:
                # A record the request names does not exist; the model can fix the call.
                return e.as_dict()
            decision = interrupt(
                {
                    "approval_id": req["id"],
                    "summary": req["summary"],
                    "tool": tool,
                    "op": op,
                    "args": a,
                }
            )
            if not decision.get("approved"):
                return {
                    "ok": False,
                    "error": "declined",
                    "message": "A director declined this request.",
                }
            try:
                return execute(
                    conn,
                    staff_id,
                    tool,
                    op,
                    args,
                    key=key,
                    clock=clock,
                    approval_id=req["id"],
                    use_guards=use_guards,
                    idempotent=idempotent,
                )
            except DeskError as e:
                return e.as_dict()
        except DeskError as e:
            return e.as_dict()

    def route(state: MessagesState) -> str:
        last = state["messages"][-1]
        return "tools" if isinstance(last, AIMessage) and last.tool_calls else END

    g = StateGraph(MessagesState)
    g.add_node("agent", agent)
    g.add_node("tools", run_tools)
    g.add_edge(START, "agent")
    g.add_conditional_edges("agent", route, ["tools", END])
    g.add_edge("tools", "agent")
    return g.compile(checkpointer=checkpointer)
